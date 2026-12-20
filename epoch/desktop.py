"""You vs high rank, as a desktop window (PySide6, like ARC). Run: pythonw -m epoch.desktop

Same features as the page (epoch/app.py): Riot ID box and Load, Player and Champion picks, the summary
line, the stat table with a bar for "You as % of high rank", Biggest gaps, the Master+ fetch button when
there is no baseline yet, and the minute-by-minute chart (CS, Gold, XP or Vision, picked above it). Slow Riot calls run off the window's thread.
When the window opens, and on Load, only the games newer than the newest saved one are pulled, with their
timelines, on a thread; the view is drawn again when there are new games and a small line says how many.
A second tab, Matches, lists the player's recent games; picking one shows that game next to the high-rank baseline
for its champion and role. A third tab, Trend, draws the rolling average of the player's saved games per stat
with the high-rank average as a flat line, for all games or one champion and role. A fourth tab, Deaths, plots
where on a plain outline of Summoner's Rift the player died, and his deaths a game by minute bucket against high rank.
A fifth tab, Goals, keeps up to 3 targets per champion and role (data/goals.json), counts how many of the last 10
games on it hit each one, and suggests a starting target from the biggest current gap. A sixth tab, Build, shows for
one champion and role the player's most common first three completed items, when he finished each, and his usual skill
max order, against high rank (item names from Riot's Data Dragon, fetched once into data/ddragon/).
Above the tabs, the after-game card (epoch/postgame.py): the newest game's result, its two stats furthest below high
rank, the one furthest above, and one thing to try next game, from rules on the numbers.
"""
import argparse
import sys
import threading
from pathlib import Path

from epoch.baseline import collect, load_baseline
from epoch.compare import (average, biggest_gaps, compare, gap_sentence, low_confidence, main_role, sample_line,
                           stat_set_line)
from epoch.matches import game_lines, game_sample_line, game_title, match_list
from epoch.players import file_log, list_players, load_player, pulled_line
from epoch.riot_client import RiotClient, RiotError
from epoch.summary import load_saved, summarize
from epoch import builds, deaths, goals, postgame, timelines, trend

REPO = Path(__file__).resolve().parent.parent
DATA_DIR = REPO / "data"
ICON = REPO / "assets" / "epoch.ico"
FMT = {"kda": "{:.2f}", "deaths": "{:.1f}", "cs_min": "{:.1f}", "gold_min": "{:.0f}", "vision_min": "{:.2f}",
       "dmg_share": "{:.0%}", "kp": "{:.0%}", "win_rate": "{:.0%}", "assists": "{:.1f}", "xp_min": "{:.0f}",
       "wards_placed_10": "{:.1f}", "wards_killed_10": "{:.1f}"}
BAR_MAX = 200  # the bar is full at 200% of high rank, as on the page


def load(player_dir, base_dir):
    """account, game rows, champions (most played first), champion -> main role, baseline rows per champion."""
    account, matches = load_saved(player_dir)
    rows, avgs = summarize(matches, account["puuid"])  # remakes already left out
    targets = {c["champion"]: main_role(rows, c["champion"]) for c in avgs}
    return account, rows, [c["champion"] for c in avgs], targets, load_baseline(base_dir, targets)


def table_rows(lines):
    """(Stat, You, High rank, percent of high rank) per stat line, formatted as on the page."""
    return [(l["label"], FMT[l["key"]].format(l["you"]), FMT[l["key"]].format(l["high_rank"]),
             round(max(0.0, 1 + l["gap"]) * 100)) for l in lines]


def make_window(data_dir=DATA_DIR, pull_on_open=False, client=None):
    """The Epoch window (not yet shown). Needs a QApplication. pull_on_open: ask Riot for the shown player's new
    games as the window opens (the app does; a test window only when it asks). client: a stand-in for RiotClient
    in the pull."""
    from PySide6.QtCharts import QBarCategoryAxis, QBarSeries, QBarSet, QChart, QChartView, QLineSeries, QValueAxis
    from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
    from PySide6.QtGui import QColor, QIcon, QPainter, QPen
    from PySide6.QtWidgets import (QApplication, QComboBox, QDoubleSpinBox, QFrame, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
                                   QLineEdit, QMainWindow, QPushButton, QScrollArea, QStyledItemDelegate,
                                   QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
                                   QAbstractItemView)
    if ICON.exists():
        QApplication.instance().setWindowIcon(QIcon(str(ICON)))

    data_dir = Path(data_dir)
    base_dir = data_dir / "baseline"
    tl_dir = timelines.timelines_dir(data_dir)

    class Relay(QObject):
        done = Signal(object, object)  # callback, result
        failed = Signal(str)

    class BarDelegate(QStyledItemDelegate):
        """'You as % of high rank': a bar out of 200% with the percent written on it."""
        def paint(self, painter, option, index):
            pct = index.data(Qt.UserRole) or 0
            r = option.rect.adjusted(6, 7, -6, -7)
            painter.save()
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#e6e9ef"))
            painter.drawRoundedRect(QRectF(r), 3, 3)
            w = r.width() * min(pct, BAR_MAX) / BAR_MAX
            painter.setBrush(QColor("#1f5fbf") if pct >= 100 else QColor("#e8731a"))
            painter.drawRoundedRect(QRectF(r.x(), r.y(), w, r.height()), 3, 3)
            painter.setPen(QColor("#111"))
            painter.drawText(option.rect.adjusted(10, 0, -10, 0), Qt.AlignVCenter | Qt.AlignRight, f"{pct}%")
            painter.restore()

    class DeathMap(QWidget):
        """A plain drawn outline of Summoner's Rift (border, bases, lanes, river; no Riot art) with one dot per death,
        colored by its minute bucket."""
        def __init__(self):
            super().__init__()
            self.points = []
            self.setMinimumSize(440, 440)

        def set_points(self, points):
            self.points = points
            self.update()

        def place(self, x, y, side, left, top):
            return QPointF(left + x / deaths.MAP_MAX * side, top + side - y / deaths.MAP_MAX * side)  # y up on the map

        def paintEvent(self, _):
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            side = min(self.width(), self.height()) - 20
            left, top = (self.width() - side) / 2, (self.height() - side) / 2
            dark = self.palette().window().color().lightness() < 128
            p.fillRect(QRectF(left, top, side, side), QColor("#1f2a24" if dark else "#eef3ec"))
            pens = {"border": ("#888888", 2, Qt.SolidLine), "base": ("#888888", 2, Qt.SolidLine),
                    "lane": ("#b5a27a", 6, Qt.SolidLine), "river": ("#5b8fc7", 2, Qt.DashLine)}
            for kind, line in deaths.outline():
                color, width, style = pens[kind]
                pen = QPen(QColor(color), width, style)
                pen.setCapStyle(Qt.RoundCap)
                p.setPen(pen)
                pts = [self.place(x, y, side, left, top) for x, y in line]
                for a, b in zip(pts, pts[1:]):
                    p.drawLine(a, b)
            p.setPen(QPen(QColor("#222222"), 1))
            for d in self.points:
                p.setBrush(QColor(deaths.COLORS[d["bucket"]]))
                p.drawEllipse(self.place(d["x"], d["y"], side, left, top), 5, 5)
            p.end()

    class Window(QMainWindow):
        def __init__(self):
            super().__init__()
            self.setWindowTitle("Epoch: you vs high rank")
            if ICON.exists():
                self.setWindowIcon(QIcon(str(ICON)))
            screen = QApplication.primaryScreen().availableGeometry()
            self.resize(min(900, screen.width() - 40), min(980, screen.height() - 60))
            self.cache = {}
            self.busy = False
            self.relay = Relay()
            self.relay.done.connect(lambda cb, res: (self._idle(), cb(res)))
            self.relay.failed.connect(self._failed)

            body = QWidget()
            v = QVBoxLayout(body)
            v.setContentsMargins(18, 14, 18, 14)
            title = QLabel("Epoch: you vs high rank")
            title.setStyleSheet("font-size: 22px; font-weight: 600;")
            v.addWidget(title)

            box = QGroupBox()
            bv = QVBoxLayout(box)
            bv.addWidget(QLabel("Riot ID (NA)"))
            row = QHBoxLayout()
            self.riot_id = QLineEdit("KONNOR#1983")
            self.riot_id.setToolTip("Anyone's Name#TAG on NA; no key needed from them")
            self.load_btn = QPushButton("Load games")
            self.load_btn.setToolTip("A new player: the last 20 games. A saved player: only the games since the newest saved one.")
            self.load_btn.clicked.connect(self.load_player)
            self.riot_id.returnPressed.connect(self.load_player)
            row.addWidget(self.riot_id, 3)
            row.addWidget(self.load_btn, 1)
            bv.addLayout(row)
            bv.addWidget(QLabel("Player"))
            self.player = QComboBox()
            self.player.currentIndexChanged.connect(self.player_changed)
            bv.addWidget(self.player)
            self.pulled = QLabel()  # the result of the last pull: "KONNOR#1983: 2 new games pulled"
            self.pulled.setStyleSheet("color: gray; font-size: 11px;")
            self.pulled.hide()
            bv.addWidget(self.pulled)
            v.addWidget(box)

            v.addWidget(QLabel("Champion"))
            self.champ = QComboBox()
            self.champ.currentIndexChanged.connect(self.show_champ)
            v.addWidget(self.champ)

            self.status = QLabel()
            self.status.setWordWrap(True)
            v.addWidget(self.status)
            self.summary = QLabel()
            self.summary.setWordWrap(True)
            self.summary.setStyleSheet("color: gray;")
            v.addWidget(self.summary)
            self.fetch_btn = QPushButton()
            self.fetch_btn.clicked.connect(self.fetch_baseline)
            v.addWidget(self.fetch_btn, 0, Qt.AlignLeft)

            self.table = self._stat_table()
            v.addWidget(self.table)
            self.sample = QLabel()
            self.sample.setWordWrap(True)
            v.addWidget(self.sample)

            self.gaps_head = self._heading("Biggest gaps")
            v.addWidget(self.gaps_head)
            self.gaps = QLabel()
            self.gaps.setWordWrap(True)
            self.gaps.setTextFormat(Qt.RichText)
            v.addWidget(self.gaps)
            self.gaps_sample = QLabel()
            self.gaps_sample.setWordWrap(True)
            v.addWidget(self.gaps_sample)

            self.cs_head = self._heading("CS minute by minute")
            v.addWidget(self.cs_head)
            self.view_pick = QComboBox()  # which minute-by-minute view the one chart shows
            for key, m in timelines.METRICS.items():
                self.view_pick.addItem(m["name"], key)
            self.view_pick.setSizeAdjustPolicy(QComboBox.AdjustToContents)
            self.view_pick.currentIndexChanged.connect(
                lambda _: self.champ.currentData() is not None and self.cs_head.isVisible()
                and self.show_cs(self.champ.currentData()))
            v.addWidget(self.view_pick)
            self.chart = QChartView()
            self.chart.setRenderHint(QPainter.Antialiasing)
            self.chart.setMinimumHeight(320)
            v.addWidget(self.chart)
            self.cs_line = QLabel()
            self.cs_line.setWordWrap(True)
            v.addWidget(self.cs_line)
            self.cs_sample = QLabel()
            self.cs_sample.setWordWrap(True)
            v.addWidget(self.cs_sample)
            v.addStretch(1)

            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.NoFrame)
            scroll.setWidget(body)
            self.tabs = QTabWidget()
            self.tabs.setDocumentMode(True)
            self.tabs.addTab(scroll, "You vs high rank")
            self.tabs.addTab(self._matches_tab(), "Matches")
            self.tabs.addTab(self._trend_tab(), "Trend")
            self.tabs.addTab(self._deaths_tab(), "Deaths")
            self.tabs.addTab(self._goals_tab(), "Goals")
            self.tabs.addTab(self._build_tab(), "Build")
            self.deaths_drawn = None  # the pick the Deaths tab shows; drawn when the tab is open (timelines are slow to read)
            self.builds_drawn = None  # the same for the Build tab
            self.tabs.currentChanged.connect(lambda _: (self.show_deaths(), self.show_builds()))
            self.card = QLabel()  # the after-game card: the newest game, at the top above every tab
            self.card.setObjectName("postgame_card")
            self.card.setWordWrap(True)
            self.card.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.card.setStyleSheet("QLabel#postgame_card { border: 1px solid #1f5fbf; border-radius: 6px; "
                                    "padding: 8px 12px; margin: 8px 12px 2px 12px; }")
            self.card.hide()
            central = QWidget()
            cv = QVBoxLayout(central)
            cv.setContentsMargins(0, 0, 0, 0)
            cv.setSpacing(0)
            cv.addWidget(self.card)
            cv.addWidget(self.tabs, 1)
            self.setCentralWidget(central)
            self.game_base = {}  # (champion, role) -> high-rank rows, for games off the champion's main role
            self.opening = True  # the first draw starts no fetch of its own: the pull goes first and draws again
            self.refresh_players(select_typed=True)
            self.opening = False
            if pull_on_open and self.player.currentData() is not None:
                self.pull(self.player.currentText(), switch=False)
            elif self.chart_waits():
                self.show_cs(self.champ.currentData())

        def _stat_table(self):
            """Stat, You, High rank, and the 'You as % of high rank' bar."""
            t = QTableWidget(0, 4)
            t.setHorizontalHeaderLabels(["Stat", "You", "High rank", "You as % of high rank"])
            t.horizontalHeaderItem(3).setToolTip("100% = high-rank level; for deaths, fewer is better")
            t.verticalHeader().hide()
            t.setEditTriggers(QAbstractItemView.NoEditTriggers)
            t.setSelectionMode(QAbstractItemView.NoSelection)
            t.setItemDelegateForColumn(3, BarDelegate(t))
            hh = t.horizontalHeader()
            for c, width in ((0, 230), (1, 100), (2, 100)):
                hh.setSectionResizeMode(c, QHeaderView.Fixed)
                t.setColumnWidth(c, width)
            hh.setSectionResizeMode(3, QHeaderView.Stretch)
            t.verticalHeader().setDefaultSectionSize(32)
            t.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            return t

        def _fill_stat_table(self, table, lines):
            table.setRowCount(len(lines))
            for i, (stat, you, hr, pct) in enumerate(table_rows(lines)):
                for j, text in enumerate((stat, you, hr)):
                    it = QTableWidgetItem(text)
                    if j:
                        it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    table.setItem(i, j, it)
                bar = QTableWidgetItem()
                bar.setData(Qt.UserRole, pct)
                table.setItem(i, 3, bar)
            table.setFixedHeight(table.horizontalHeader().height() + 32 * len(lines) + 4)
            table.show()

        def _matches_tab(self):
            """The Matches tab: the list of recent games, and below it the picked game against high rank."""
            body = QWidget()
            v = QVBoxLayout(body)
            v.setContentsMargins(18, 14, 18, 14)
            self.matches_head = QLabel()
            self.matches_head.setWordWrap(True)
            self.matches_head.setStyleSheet("color: gray;")
            v.addWidget(self.matches_head)
            self.match_cols = ["Date", "Champion", "Role", "Result", "KDA", "CS/min", "Length"]
            self.match_table = QTableWidget(0, len(self.match_cols))
            self.match_table.setHorizontalHeaderLabels(self.match_cols)
            self.match_table.verticalHeader().hide()
            self.match_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
            self.match_table.setSelectionBehavior(QAbstractItemView.SelectRows)
            self.match_table.setSelectionMode(QAbstractItemView.SingleSelection)
            self.match_table.verticalHeader().setDefaultSectionSize(26)
            mh = self.match_table.horizontalHeader()
            mh.setSectionResizeMode(QHeaderView.ResizeToContents)
            mh.setSectionResizeMode(1, QHeaderView.Stretch)
            self.match_table.setMinimumHeight(300)
            self.match_table.itemSelectionChanged.connect(self.show_game)
            v.addWidget(self.match_table, 1)
            self.game_head = self._heading("")
            v.addWidget(self.game_head)
            self.game_status = QLabel()
            self.game_status.setWordWrap(True)
            v.addWidget(self.game_status)
            self.game_table = self._stat_table()
            v.addWidget(self.game_table)
            self.game_sample = QLabel()
            self.game_sample.setWordWrap(True)
            v.addWidget(self.game_sample)
            self.game_gaps_head = self._heading("Biggest gaps in this game")
            v.addWidget(self.game_gaps_head)
            self.game_gaps = QLabel()
            self.game_gaps.setWordWrap(True)
            self.game_gaps.setTextFormat(Qt.RichText)
            v.addWidget(self.game_gaps)
            v.addStretch(0)
            self.clear_game()
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.NoFrame)
            scroll.setWidget(body)
            return scroll

        def _trend_tab(self):
            """The Trend tab: Champion and Role picks, then one chart per stat (rolling average vs the flat
            high-rank line) with a sentence under it."""
            body = QWidget()
            v = QVBoxLayout(body)
            v.setContentsMargins(18, 14, 18, 14)
            picks = QHBoxLayout()
            self.trend_champ, self.trend_role = QComboBox(), QComboBox()
            for text, combo in (("Champion", self.trend_champ), ("Role", self.trend_role)):
                picks.addWidget(QLabel(text))
                combo.setSizeAdjustPolicy(QComboBox.AdjustToContents)
                combo.currentIndexChanged.connect(lambda _: self.show_trend())
                picks.addWidget(combo)
                picks.addSpacing(14)
            picks.addStretch(1)
            v.addLayout(picks)
            self.trend_head = QLabel()
            self.trend_head.setWordWrap(True)
            self.trend_head.setStyleSheet("color: gray;")
            v.addWidget(self.trend_head)
            self.trend_sample = QLabel()
            self.trend_sample.setWordWrap(True)
            v.addWidget(self.trend_sample)
            self.trend_note = QLabel()
            self.trend_note.setWordWrap(True)
            self.trend_note.setStyleSheet("color: #8a5a00;")
            v.addWidget(self.trend_note)
            self.trend_charts, self.trend_lines, self.trend_heads = {}, {}, {}
            for key, label, _ in trend.STATS:
                self.trend_heads[key] = self._heading(label)
                v.addWidget(self.trend_heads[key])
                view = QChartView()
                view.setRenderHint(QPainter.Antialiasing)
                view.setMinimumHeight(240)
                self.trend_charts[key] = view
                v.addWidget(view)
                line = QLabel()
                line.setWordWrap(True)
                self.trend_lines[key] = line
                v.addWidget(line)
            v.addStretch(1)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.NoFrame)
            scroll.setWidget(body)
            return scroll

        def _deaths_tab(self):
            """The Deaths tab: Champion and Role picks, the map with a dot per death, then deaths a game by minute
            bucket, you vs high rank, with a sentence under it."""
            body = QWidget()
            v = QVBoxLayout(body)
            v.setContentsMargins(18, 14, 18, 14)
            picks = QHBoxLayout()
            self.deaths_champ, self.deaths_role = QComboBox(), QComboBox()
            for text, combo in (("Champion", self.deaths_champ), ("Role", self.deaths_role)):
                picks.addWidget(QLabel(text))
                combo.setSizeAdjustPolicy(QComboBox.AdjustToContents)
                combo.currentIndexChanged.connect(lambda _: self.show_deaths())
                picks.addWidget(combo)
                picks.addSpacing(14)
            picks.addStretch(1)
            v.addLayout(picks)
            self.deaths_head = QLabel()
            self.deaths_head.setWordWrap(True)
            self.deaths_head.setStyleSheet("color: gray;")
            v.addWidget(self.deaths_head)
            self.deaths_sample = QLabel()
            self.deaths_sample.setWordWrap(True)
            v.addWidget(self.deaths_sample)
            self.deaths_note = QLabel()
            self.deaths_note.setWordWrap(True)
            self.deaths_note.setStyleSheet("color: #8a5a00;")
            v.addWidget(self.deaths_note)
            self.deaths_map_head = self._heading("Where you died")
            v.addWidget(self.deaths_map_head)
            self.deaths_map = DeathMap()
            v.addWidget(self.deaths_map)
            self.deaths_legend = QLabel("Minutes: " + "&nbsp;&nbsp;".join(
                f"<span style='color:{c}'>&#9679;</span> {label}" for c, label in zip(deaths.COLORS, deaths.LABELS)))
            v.addWidget(self.deaths_legend)
            self.deaths_bar_head = self._heading("Deaths by minute")
            v.addWidget(self.deaths_bar_head)
            self.deaths_chart = QChartView()
            self.deaths_chart.setRenderHint(QPainter.Antialiasing)
            self.deaths_chart.setMinimumHeight(260)
            v.addWidget(self.deaths_chart)
            self.deaths_counts = QLabel()
            self.deaths_counts.setWordWrap(True)
            v.addWidget(self.deaths_counts)
            self.deaths_line = QLabel()
            self.deaths_line.setWordWrap(True)
            v.addWidget(self.deaths_line)
            v.addStretch(1)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.NoFrame)
            scroll.setWidget(body)
            self.deaths_page = scroll
            return scroll

        def _goals_tab(self):
            """The Goals tab: a champion and role pick, the goals with how many of the last 10 games hit each, a row
            to add or change a goal, and the suggested starting goal from the biggest gap."""
            body = QWidget()
            v = QVBoxLayout(body)
            v.setContentsMargins(18, 14, 18, 14)
            picks = QHBoxLayout()
            picks.addWidget(QLabel("Champion and role"))
            self.goals_pick = QComboBox()
            self.goals_pick.setSizeAdjustPolicy(QComboBox.AdjustToContents)
            self.goals_pick.currentIndexChanged.connect(lambda _: self.show_goals())
            picks.addWidget(self.goals_pick)
            picks.addStretch(1)
            v.addLayout(picks)
            self.goals_head = QLabel()
            self.goals_head.setWordWrap(True)
            self.goals_head.setStyleSheet("color: gray;")
            v.addWidget(self.goals_head)
            v.addWidget(self._heading("Your goals"))
            self.goals_table = QTableWidget(0, 4)
            self.goals_table.setHorizontalHeaderLabels(["Goal", "Hit", "Last games (newest first)", "Your average"])
            self.goals_table.verticalHeader().hide()
            self.goals_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
            self.goals_table.setSelectionBehavior(QAbstractItemView.SelectRows)
            self.goals_table.setSelectionMode(QAbstractItemView.SingleSelection)
            hh = self.goals_table.horizontalHeader()
            for c, width in ((0, 250), (1, 90), (3, 110)):
                hh.setSectionResizeMode(c, QHeaderView.Fixed)
                self.goals_table.setColumnWidth(c, width)
            hh.setSectionResizeMode(2, QHeaderView.Stretch)
            self.goals_table.verticalHeader().setDefaultSectionSize(32)
            self.goals_table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            v.addWidget(self.goals_table)
            self.goals_none = QLabel("No goals yet for this champion and role. Add one below, or use the suggested one.")
            self.goals_none.setStyleSheet("color: gray;")
            v.addWidget(self.goals_none)
            self.goals_lines = QLabel()
            self.goals_lines.setWordWrap(True)
            v.addWidget(self.goals_lines)
            self.goals_remove = QPushButton("Remove the picked goal")
            self.goals_remove.clicked.connect(self.remove_goal)
            v.addWidget(self.goals_remove, 0, Qt.AlignLeft)
            add = QHBoxLayout()
            add.addWidget(QLabel("Goal"))
            self.goals_stat = QComboBox()
            self.goals_stat.setSizeAdjustPolicy(QComboBox.AdjustToContents)
            self.goals_stat.currentIndexChanged.connect(lambda _: self._goal_stat_changed())
            add.addWidget(self.goals_stat)
            self.goals_op = QLabel(">=")
            add.addWidget(self.goals_op)
            self.goals_target = QDoubleSpinBox()
            self.goals_target.setRange(0, 10000)
            add.addWidget(self.goals_target)
            self.goals_add = QPushButton("Add goal")
            self.goals_add.clicked.connect(self.add_goal)
            add.addWidget(self.goals_add)
            add.addStretch(1)
            v.addLayout(add)
            self.goals_msg = QLabel()
            self.goals_msg.setWordWrap(True)
            self.goals_msg.hide()
            v.addWidget(self.goals_msg)
            v.addWidget(self._heading("Suggested goal"))
            self.goals_suggest = QLabel()
            self.goals_suggest.setWordWrap(True)
            v.addWidget(self.goals_suggest)
            self.goals_use = QPushButton("Add the suggested goal")
            self.goals_use.clicked.connect(self.use_suggestion)
            v.addWidget(self.goals_use, 0, Qt.AlignLeft)
            v.addStretch(1)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.NoFrame)
            scroll.setWidget(body)
            return scroll

        def _build_tab(self):
            """The Build tab: a champion and role pick, then the first three completed items with the minute each was
            finished and the skill max order, you next to high rank, with sentences under the table."""
            body = QWidget()
            v = QVBoxLayout(body)
            v.setContentsMargins(18, 14, 18, 14)
            picks = QHBoxLayout()
            picks.addWidget(QLabel("Champion and role"))
            self.build_pick = QComboBox()
            self.build_pick.setSizeAdjustPolicy(QComboBox.AdjustToContents)
            self.build_pick.currentIndexChanged.connect(lambda _: self.show_builds())
            picks.addWidget(self.build_pick)
            picks.addStretch(1)
            v.addLayout(picks)
            self.build_head = QLabel()
            self.build_head.setWordWrap(True)
            self.build_head.setStyleSheet("color: gray;")
            v.addWidget(self.build_head)
            self.build_sample = QLabel()
            self.build_sample.setWordWrap(True)
            v.addWidget(self.build_sample)
            self.build_fetch = QPushButton("Get item names from Riot Data Dragon (once)")
            self.build_fetch.clicked.connect(self.fetch_items)
            v.addWidget(self.build_fetch, 0, Qt.AlignLeft)
            self.build_table_head = self._heading("Items and skills")
            v.addWidget(self.build_table_head)
            self.build_table = QTableWidget(0, 3)
            self.build_table.setHorizontalHeaderLabels(["", "You", "High rank"])
            self.build_table.verticalHeader().hide()
            self.build_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
            self.build_table.setSelectionMode(QAbstractItemView.NoSelection)
            hh = self.build_table.horizontalHeader()
            hh.setSectionResizeMode(0, QHeaderView.Fixed)
            self.build_table.setColumnWidth(0, 130)
            hh.setSectionResizeMode(1, QHeaderView.Stretch)
            hh.setSectionResizeMode(2, QHeaderView.Stretch)
            self.build_table.verticalHeader().setDefaultSectionSize(32)
            self.build_table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.build_table.setFixedHeight(32 * 5 + 6)
            v.addWidget(self.build_table)
            self.build_lines = QLabel()
            self.build_lines.setWordWrap(True)
            v.addWidget(self.build_lines)
            v.addStretch(1)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.NoFrame)
            scroll.setWidget(body)
            self.build_page = scroll
            return scroll

        def set_sample(self, label, mine_n, high_n):
            """The sample-size line under a comparison: gray, or amber with the flag when it is low confidence."""
            label.setStyleSheet(f"color: {'#8a5a00' if low_confidence(mine_n, high_n) else 'gray'};")
            label.setText(sample_line(mine_n, high_n))
            label.show()

        def _heading(self, text):
            h = QLabel(text)
            h.setStyleSheet("font-size: 17px; font-weight: 600; margin-top: 10px;")
            return h

        # ---- background work -------------------------------------------------
        def run(self, message, work, then):
            """Run work() on a thread; then(result) back on the window's thread. One job at a time."""
            if self.busy:
                return
            self.busy = True
            self.load_btn.setEnabled(False)
            self.fetch_btn.setEnabled(False)
            self.set_status(message)

            def go():
                try:
                    self.relay.done.emit(then, work())
                except (RiotError, ValueError, OSError) as e:
                    self.relay.failed.emit(str(e))
            threading.Thread(target=go, daemon=True).start()

        def _idle(self):
            self.busy = False
            self.load_btn.setEnabled(True)
            self.fetch_btn.setEnabled(True)
            self.set_status("")

        def _failed(self, msg):
            self._idle()
            self.set_status(msg, error=True)

        def set_status(self, text, error=False, warn=False):
            color = "#b00020" if error else ("#8a5a00" if warn else "#1f5fbf")
            self.status.setStyleSheet(f"color: {color};")
            self.status.setText(text)
            self.status.setVisible(bool(text))

        # ---- player ----------------------------------------------------------
        def load_player(self):
            self.pull(self.riot_id.text(), switch=True)

        def pull(self, riot_id, switch):
            """Ask Riot, on a thread, for this player's games newer than the newest saved one (a player not saved
            yet: the last 20) and their timelines; draw again when something changed. switch: show that player."""
            def done(got):
                folder = str(got["folder"])
                if got["new"] or (switch and folder != self.player.currentData()):
                    self.cache.clear()
                    self.game_base.clear()
                    self.refresh_players(select=folder if switch else None)
                elif self.chart_waits():
                    self.show_cs(self.champ.currentData())
                self.pulled.setText(pulled_line(got["label"], got["new"]))
                self.pulled.show()
            self.run(f"Checking Riot for new games of {riot_id}",
                     lambda: load_player(riot_id, data_dir, client=client, log=file_log(data_dir / "pull.log")), done)

        def chart_waits(self):
            """The minute-by-minute chart was left undrawn because a fetch for it could not start then."""
            return self.champ.currentData() is not None and not self.cs_head.isHidden() and self.chart.isHidden()

        def refresh_players(self, select=None, select_typed=False):
            players = list_players(data_dir)
            dirs = [str(p["dir"]) for p in players]
            if select_typed:  # first open: the player in the box (KONNOR#1983), else the first
                typed = [str(p["dir"]) for p in players if p["label"].lower() == self.riot_id.text().strip().lower()]
                select = (typed or dirs or [None])[0]
            current = select or self.player.currentData()
            self.player.blockSignals(True)
            self.player.clear()
            for p in players:
                self.player.addItem(p["label"], str(p["dir"]))
            self.player.setCurrentIndex(dirs.index(current) if current in dirs else 0)
            self.player.blockSignals(False)
            if not players:
                self.champ.clear()
                self.clear_view()
                self.rows = []
                self.fill_matches()
                self.fill_trend()
                self.fill_deaths()
                self.fill_goals()
                self.fill_builds()
                self.show_card()
                self.set_status("No player loaded yet. Type a Riot ID and press Load.", warn=True)
                return
            self.player_changed()

        def player_changed(self):
            player_dir = self.player.currentData()
            if player_dir is None:
                return
            try:
                if player_dir not in self.cache:
                    self.cache[player_dir] = load(player_dir, base_dir)
            except FileNotFoundError:
                self.clear_view()
                self.rows = []
                self.fill_matches()
                self.fill_trend()
                self.fill_deaths()
                self.fill_goals()
                self.fill_builds()
                self.show_card()
                self.set_status(f"Nothing saved in {player_dir}. Load the player again.", error=True)
                return
            self.account, self.rows, champs, self.targets, self.base = self.cache[player_dir]
            self.show_card()
            self.fill_matches()
            self.fill_trend()
            self.fill_deaths()
            self.fill_goals()
            self.fill_builds()
            self.champ.blockSignals(True)
            self.champ.clear()
            for c in champs:
                n = sum(r["champion"] == c for r in self.rows)
                self.champ.addItem(f"{c} ({n} games)", c)
            self.champ.blockSignals(False)
            if not champs:
                self.clear_view()
                self.set_status("No games to compare for this player (remakes are left out).", warn=True)
                return
            self.show_champ()

        def show_card(self):
            """The after-game card for the newest game of the loaded player, as plain text; hidden when there is none."""
            c = postgame.card(self.rows, self.base_for)
            self.card.setText("\n".join(c["text"]) if c else "")
            self.card.setVisible(bool(c))

        # ---- champion view ---------------------------------------------------
        def clear_view(self):
            self.summary.setText("")
            self.fetch_btn.hide()
            self.table.setRowCount(0)
            self.table.hide()
            for w in (self.sample, self.gaps_head, self.gaps, self.gaps_sample, self.cs_head, self.view_pick, self.chart,
                      self.cs_line, self.cs_sample):
                w.hide()

        def show_champ(self):
            champ = self.champ.currentData()
            if champ is None:
                return
            self.clear_view()
            if not self.busy:
                self.set_status("")
            role = self.targets[champ]
            self.mine_rows = [r for r in self.rows if r["champion"] == champ and r["role"] == role]
            self.base_rows = self.base.get(champ, [])
            a = self.account
            self.summary.setText(f"{a.get('gameName')}#{a.get('tagLine')} on {champ} {role}: {len(self.mine_rows)} games "
                                 f"vs {len(self.base_rows)} NA Master+ ranked games. Remakes left out.")
            mine, high = average(self.mine_rows), average(self.base_rows)
            if not high:
                self.set_status(f"No high-rank games saved yet for {champ} {role}.", warn=True)
                self.fetch_btn.setText(f"Fetch NA Master+ games for {champ} {role} (up to 10 minutes)")
                self.fetch_btn.show()
                return

            lines = compare(mine, high, role)  # the stat set of this role: support, or laner and jungle
            self._fill_stat_table(self.table, lines)
            self.summary.setText(f"{self.summary.text()}\n{stat_set_line(role, high)}")
            self.set_sample(self.sample, len(self.mine_rows), len(self.base_rows))

            gaps = biggest_gaps(lines)
            text = ("You are at or above the high-rank average on every stat here." if not gaps else
                    "".join(f"<p style='margin:4px 0'>&bull; {gap_sentence(l, champ)}</p>" for l in gaps))
            self.gaps.setText(text)
            self.set_sample(self.gaps_sample, len(self.mine_rows), len(self.base_rows))
            for w in (self.gaps_head, self.gaps, self.cs_head, self.view_pick):
                w.show()
            self.show_cs(champ)

        def show_cs(self, champ):
            missing = [r["match_id"] for r in self.mine_rows + self.base_rows
                       if not (tl_dir / f"{r['match_id']}.json").exists()]
            if missing:
                if self.busy or self.opening:
                    return
                n = len(missing)
                self.run(f"Fetching minute-by-minute data for {n} games (about {n * 1.2:.0f} seconds)",
                         lambda: timelines.fetch_timelines(missing, tl_dir, RiotClient(), log=lambda m: None),
                         lambda _: (setattr(self, "deaths_drawn", None),  # new timelines: Deaths is drawn again
                                    setattr(self, "builds_drawn", None),  # and so is Build
                                    self.champ.currentData() == champ and self.show_cs(champ)))
                return
            metric = self.view_pick.currentData()
            info = timelines.METRICS[metric]
            self.cs_head.setText(f"{info['name']} minute by minute")
            mine_curves = timelines.curves_for(self.mine_rows, tl_dir, metric)
            high_curves = timelines.curves_for(self.base_rows, tl_dir, metric)
            mine, high = timelines.average_curve(mine_curves), timelines.average_curve(high_curves)
            a = self.account
            chart = QChart()
            if self.palette().window().color().lightness() < 128:  # Windows dark mode: dark chart too
                chart.setTheme(QChart.ChartThemeDark)
            top = 0
            for name, curve, color in ((f"{a.get('gameName')}#{a.get('tagLine')}", mine, "#e8731a"),
                                       ("High rank", high, "#1f5fbf")):
                s = QLineSeries()
                s.setName(name)
                for m, cs in enumerate(curve):
                    if cs is not None:
                        s.append(m, cs)
                        top = max(top, cs)
                pen = s.pen()
                pen.setColor(QColor(color))
                pen.setWidth(2)
                s.setPen(pen)
                chart.addSeries(s)
            x, y = QValueAxis(), QValueAxis()
            x.setTitleText("Minute")
            x.setRange(0, max(len(mine), len(high), 2) - 1)
            x.setLabelFormat("%d")
            y.setTitleText(info["axis"])
            y.setRange(0, max(top, 1) * 1.05)
            y.setLabelFormat("%d")
            y.applyNiceNumbers()
            chart.addAxis(x, Qt.AlignBottom)
            chart.addAxis(y, Qt.AlignLeft)
            for s in chart.series():
                s.attachAxis(x)
                s.attachAxis(y)
            chart.legend().setAlignment(Qt.AlignBottom)
            self.chart.setChart(chart)
            self.chart.show()
            self.cs_line.setText(timelines.gap_sentence(mine, high, metric=metric))
            self.cs_line.show()
            self.set_sample(self.cs_sample, len(mine_curves), len(high_curves))  # games with minute-by-minute data

        # ---- matches tab -----------------------------------------------------
        def fill_matches(self):
            """One row per recent game of the loaded player (newest first, remakes left out)."""
            self.match_table.blockSignals(True)
            self.match_table.clearSelection()
            lines = match_list(self.rows)
            self.match_table.setRowCount(len(lines))
            for i, line in enumerate(lines):
                for j, col in enumerate(self.match_cols):
                    it = QTableWidgetItem(line[col])
                    if col in ("KDA", "CS/min", "Length"):
                        it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    if col == "Result":
                        it.setForeground(QColor("#1f7a1f" if line[col] == "Win" else "#b00020"))
                    self.match_table.setItem(i, j, it)
            self.match_table.blockSignals(False)
            if self.rows:
                a = self.account
                self.matches_head.setText(f"{a.get('gameName')}#{a.get('tagLine')}: last {len(lines)} games, newest "
                                          f"first. Remakes left out. Pick a game to see it next to high rank.")
            else:
                self.matches_head.setText("No games loaded for this player.")
            self.clear_game()

        def clear_game(self):
            for w in (self.game_head, self.game_status, self.game_table, self.game_sample, self.game_gaps_head,
                      self.game_gaps):
                w.hide()

        def base_for(self, champ, role):
            """High-rank rows for this champion and role: the loaded ones on the main role, else read once."""
            if self.targets.get(champ) == role:
                return self.base.get(champ, [])
            if (champ, role) not in self.game_base:
                self.game_base[(champ, role)] = load_baseline(base_dir, {champ: role})[champ]
            return self.game_base[(champ, role)]

        def show_game(self):
            picked = self.match_table.selectionModel().selectedRows()
            self.clear_game()
            if not picked:
                return
            row = self.rows[picked[0].row()]
            champ, role = row["champion"], row["role"]
            self.game_head.setText(game_title(row))
            self.game_head.show()
            base_rows = self.base_for(champ, role)
            lines = game_lines(row, base_rows)
            if lines is None:
                self.game_status.setText(f"No high-rank games saved yet for {champ} {role}.")
                self.game_status.setStyleSheet("color: #8a5a00;")
                self.game_status.show()
                return
            self.game_status.setText(stat_set_line(role, average(base_rows)))  # which stat set this game is read with
            self.game_status.setStyleSheet("color: gray;")
            self.game_status.show()
            self._fill_stat_table(self.game_table, lines)
            self.game_sample.setStyleSheet(f"color: {'#8a5a00' if len(base_rows) < 10 else 'gray'};")
            self.game_sample.setText(game_sample_line(len(base_rows)))
            self.game_sample.show()
            gaps = biggest_gaps(lines)
            self.game_gaps.setText("At or above the high-rank average on every stat in this game." if not gaps else
                                   "".join(f"<p style='margin:4px 0'>&bull; {gap_sentence(l, champ)}</p>" for l in gaps))
            self.game_gaps_head.show()
            self.game_gaps.show()

        # ---- trend tab -------------------------------------------------------
        def fill_trend(self):
            """The Champion and Role picks for the loaded player (all first, then most played first)."""
            champs, roles = trend.options(self.rows)
            for combo, everything, found in ((self.trend_champ, "All champions", champs),
                                             (self.trend_role, "All roles", roles)):
                combo.blockSignals(True)
                combo.clear()
                combo.addItem(everything, None)
                for name, n in found:
                    combo.addItem(f"{name} ({n} game{'' if n == 1 else 's'})", name)
                combo.blockSignals(False)
            self.show_trend()

        def show_trend(self):
            t = trend.trend(self.rows, self.base_for, self.trend_champ.currentData(), self.trend_role.currentData())
            self.trend_view = t  # what is drawn now
            a = getattr(self, "account", None) or {}
            you = f"{a.get('gameName')}#{a.get('tagLine')}" if self.rows else "This player"
            self.trend_head.setText(trend.caption(you, t))
            if t["ref"]:
                self.set_sample(self.trend_sample, len(t["games"]), t["high_n"])
            else:
                self.trend_sample.hide()
            self.trend_note.setText(trend.missing_note(t))
            self.trend_note.setVisible(bool(t["missing"]))
            for key, _, _ in trend.STATS:
                for w in (self.trend_heads[key], self.trend_charts[key], self.trend_lines[key]):
                    w.setVisible(bool(t["games"]))
                if t["games"]:
                    self.trend_charts[key].setChart(self._trend_chart(key, you, t))
                    self.trend_lines[key].setText(t["sentences"][key])

        # ---- goals tab -------------------------------------------------------
        def you(self):
            a = getattr(self, "account", None) or {}
            return f"{a.get('gameName')}#{a.get('tagLine')}"

        def fill_goals(self):
            """The champion and role pick for the loaded player, most played first."""
            self.goals_pick.blockSignals(True)
            self.goals_pick.clear()
            for champ, role, n in goals.pairs(self.rows):
                self.goals_pick.addItem(f"{champ} {role} ({n} game{'' if n == 1 else 's'})", goals.pair_key(champ, role))
            self.goals_pick.blockSignals(False)
            self.show_goals()

        def _goal_stat_changed(self):
            stat = self.goals_stat.currentData()
            if stat:
                step = goals.STATS[stat]["step"]
                self.goals_op.setText(goals.op(stat))
                self.goals_target.setDecimals(0 if step >= 1 else len(str(step).split(".")[1]))
                self.goals_target.setSingleStep(step)

        def show_goals(self, message=None, error=False):
            key = self.goals_pick.currentData()
            body = [self.goals_table, self.goals_lines, self.goals_remove, self.goals_stat, self.goals_op,
                    self.goals_target, self.goals_add, self.goals_suggest, self.goals_use]
            self.goals_msg.setVisible(bool(message))
            self.goals_msg.setText(message or "")
            self.goals_msg.setStyleSheet(f"color: {'#b00020' if error else 'gray'};")
            if key is None:
                self.goals_view = None
                self.goals_head.setText(f"{self.you() if self.rows else 'This player'}: no saved games to set goals on.")
                for w in body + [self.goals_none]:
                    w.hide()
                return
            champ, role = key.split("|")
            data = goals.load_goals(goals.goals_path(data_dir))
            g = goals.view(self.rows, self.base_for(champ, role), data, self.you(), champ, role, tl_dir)
            self.goals_view = g  # what is shown now
            self.goals_head.setText(goals.caption(self.you(), g))
            for w in body:
                w.show()
            t = self.goals_table
            t.setRowCount(len(g["progress"]))
            for i, p in enumerate(g["progress"]):
                avg = "-" if p["average"] is None else goals.fmt_avg(p["goal"]["stat"], p["average"])
                for j, text in enumerate((p["text"], f"{p['hits']} of {p['counted']}", goals.marks_text(p["marks"]), avg)):
                    it = QTableWidgetItem(text)
                    if j in (1, 3):
                        it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    t.setItem(i, j, it)
            t.setFixedHeight(t.horizontalHeader().height() + 32 * len(g["progress"]) + 4)
            t.setVisible(bool(g["progress"]))
            self.goals_none.setVisible(not g["progress"])
            self.goals_lines.setText(" ".join(goals.progress_line(p) for p in g["progress"]))
            self.goals_lines.setVisible(bool(g["progress"]))
            self.goals_remove.setVisible(bool(g["progress"]))
            current = self.goals_stat.currentData()
            self.goals_stat.blockSignals(True)
            self.goals_stat.clear()
            for stat in goals.role_stats(role):
                self.goals_stat.addItem(goals.STATS[stat]["label"], stat)
            self.goals_stat.setCurrentIndex(max(0, self.goals_stat.findData(current)))
            self.goals_stat.blockSignals(False)
            self._goal_stat_changed()
            self.goals_add.setToolTip(f"At most {goals.MAX_GOALS} goals; a goal on a stat that has one replaces it.")
            self.goals_suggest.setText(g["suggestion_line"])
            self.goals_use.setVisible(g["suggestion"] is not None)
            self.goals_use.setEnabled(g["room"])
            self.goals_use.setToolTip("" if g["room"] else f"Already {goals.MAX_GOALS} goals: remove one first.")

        def _save_goal(self, change):
            champ, role = self.goals_pick.currentData().split("|")
            path = goals.goals_path(data_dir)
            data = goals.load_goals(path)
            try:
                change(data, champ, role)
            except ValueError as e:
                self.show_goals(str(e), error=True)
                return
            goals.save_goals(path, data)
            self.show_goals()

        def add_goal(self):
            stat, target = self.goals_stat.currentData(), self.goals_target.value()
            self._save_goal(lambda data, c, r: goals.add_goal(data, self.you(), c, r, stat, target))

        def use_suggestion(self):
            s = self.goals_view and self.goals_view["suggestion"]
            if s:
                self._save_goal(lambda data, c, r: goals.add_goal(data, self.you(), c, r, s["stat"], s["target"]))

        def remove_goal(self):
            picked = self.goals_table.selectionModel().selectedRows()
            if not picked or not self.goals_view:
                self.show_goals("Pick a goal in the table first.", error=True)
                return
            stat = self.goals_view["goals"][picked[0].row()]["stat"]
            self._save_goal(lambda data, c, r: goals.remove_goal(data, self.you(), c, r, stat))

        def _trend_chart(self, key, you, t):
            """One stat: the player's rolling average game by game, and the high-rank average as a flat line."""
            points, ref, n = t["series"][key], t["ref"] and t["ref"][key], len(t["games"])
            chart = QChart()
            if self.palette().window().color().lightness() < 128:  # Windows dark mode: dark chart too
                chart.setTheme(QChart.ChartThemeDark)
            mine = QLineSeries()
            mine.setName(f"{you}, last {t['window']} games")
            for x, value in zip(t["x"], points):
                mine.append(x, value)
            mine.setPointsVisible(True)  # one game is a point, not a line
            lines = [(mine, "#e8731a")]
            if ref is not None:
                high = QLineSeries()
                high.setName("High rank")
                high.append(1, ref)
                high.append(max(n, 2), ref)
                lines.append((high, "#1f5fbf"))
            for s, color in lines:
                pen = s.pen()
                pen.setColor(QColor(color))
                pen.setWidth(2)
                s.setPen(pen)
                chart.addSeries(s)
            values = points + ([ref] if ref is not None else [])
            low, top = min(values), max(values)
            pad = (top - low) * 0.15 or max(abs(top) * 0.1, 0.5)  # room above and below, so the gap fills the chart
            x, y = QValueAxis(), QValueAxis()
            x.setTitleText("Game (oldest to newest)")
            x.setRange(1, max(n, 2))
            x.setLabelFormat("%d")
            x.setTickType(QValueAxis.TicksDynamic)
            x.setTickAnchor(1)
            x.setTickInterval(max(1, -(-n // 12)))
            y.setRange(max(0.0, low - pad), top + pad)
            y.setLabelFormat("%.0f" if key == "gold_min" else "%.2f" if key in ("kda", "vision_min") else "%.1f")
            y.applyNiceNumbers()
            chart.addAxis(x, Qt.AlignBottom)
            chart.addAxis(y, Qt.AlignLeft)
            for s in chart.series():
                s.attachAxis(x)
                s.attachAxis(y)
            chart.legend().setAlignment(Qt.AlignBottom)
            return chart

        # ---- deaths tab ------------------------------------------------------
        def fill_deaths(self):
            """The Champion and Role picks for the loaded player (all first, then most played first)."""
            champs, roles = trend.options(self.rows)
            for combo, everything, found in ((self.deaths_champ, "All champions", champs),
                                             (self.deaths_role, "All roles", roles)):
                combo.blockSignals(True)
                combo.clear()
                combo.addItem(everything, None)
                for name, n in found:
                    combo.addItem(f"{name} ({n} game{'' if n == 1 else 's'})", name)
                combo.blockSignals(False)
            self.deaths_drawn = None
            self.show_deaths()

        def show_deaths(self):
            """Draw the Deaths tab for the current pick, only while the tab is open and only when the pick changed."""
            pick = (self.player.currentData(), self.deaths_champ.currentData(), self.deaths_role.currentData())
            if self.tabs.currentWidget() is not self.deaths_page or pick == self.deaths_drawn:
                return
            self.deaths_drawn = pick
            v = deaths.view(self.rows, self.base_for, tl_dir, pick[1], pick[2])
            self.deaths_view = v  # what is drawn now
            a = getattr(self, "account", None) or {}
            you = f"{a.get('gameName')}#{a.get('tagLine')}" if self.rows else "This player"
            self.deaths_head.setText(deaths.caption(you, v))
            if v["high_avg"]:
                self.set_sample(self.deaths_sample, v["mine_n"], v["high_n"])
            else:
                self.deaths_sample.hide()
            self.deaths_note.setText(deaths.missing_note(v))
            self.deaths_note.setVisible(bool(v["missing"]))
            shown = bool(v["mine_n"])
            for w in (self.deaths_map_head, self.deaths_map, self.deaths_legend, self.deaths_bar_head,
                      self.deaths_chart, self.deaths_counts, self.deaths_line):
                w.setVisible(shown)
            if not shown:
                return
            self.deaths_map.set_points(v["points"])
            self.deaths_chart.setChart(self._deaths_chart(you, v))
            self.deaths_counts.setText("Your deaths in all: " + ", ".join(
                f"{label} min {n}" for label, n, _, _ in deaths.table(v)) + ".")
            self.deaths_line.setText(v["sentence"])

        def _deaths_chart(self, you, v):
            """Deaths a game in each minute bucket: the player's bars next to high rank's."""
            chart = QChart()
            if self.palette().window().color().lightness() < 128:
                chart.setTheme(QChart.ChartThemeDark)
            bars = QBarSeries()
            sets = [(f"{you}, deaths a game", v["mine_avg"], "#e8731a")]
            if v["high_avg"]:
                sets.append(("High rank, deaths a game", v["high_avg"], "#1f5fbf"))
            for name, values, color in sets:
                s = QBarSet(name)
                s.setColor(QColor(color))
                for value in values:
                    s.append(value)
                bars.append(s)
            bars.setLabelsVisible(True)
            bars.setLabelsFormat("@value")
            bars.setLabelsPrecision(2)
            chart.addSeries(bars)
            x, y = QBarCategoryAxis(), QValueAxis()
            x.append(deaths.LABELS)
            x.setTitleText("Minutes")
            top = max(max(values) for _, values, _ in sets)
            y.setRange(0, max(top * 1.2, 0.5))
            y.setLabelFormat("%.1f")
            y.applyNiceNumbers()
            y.setTitleText("Deaths a game")
            chart.addAxis(x, Qt.AlignBottom)
            chart.addAxis(y, Qt.AlignLeft)
            bars.attachAxis(x)
            bars.attachAxis(y)
            chart.legend().setAlignment(Qt.AlignBottom)
            return chart

        # ---- build tab -------------------------------------------------------
        def fill_builds(self):
            """The champion and role pick for the loaded player, most played first."""
            self.build_pick.blockSignals(True)
            self.build_pick.clear()
            for champ, role, n in goals.pairs(self.rows):
                self.build_pick.addItem(f"{champ} {role} ({n} game{'' if n == 1 else 's'})", goals.pair_key(champ, role))
            self.build_pick.blockSignals(False)
            self.builds_drawn = None
            self.show_builds()

        def show_builds(self):
            """Draw the Build tab for the current pick, only while the tab is open and only when the pick changed."""
            pick = (self.player.currentData(), self.build_pick.currentData())
            if self.tabs.currentWidget() is not self.build_page or pick == self.builds_drawn:
                return
            self.builds_drawn = pick
            items = builds.load_items(data_dir)
            body = (self.build_sample, self.build_table_head, self.build_table, self.build_lines)
            self.build_fetch.setVisible(items is None)
            if pick[1] is None or items is None:
                self.build_view = None
                self.build_head.setText("No games to show for this player." if pick[1] is None else
                                        "Item names and which items count as completed come from Riot's Data Dragon. "
                                        "They are fetched once and kept in data/ddragon/.")
                for w in body:
                    w.hide()
                return
            champ, role = pick[1].split("|")
            v = builds.view(self.rows, self.base_for(champ, role), tl_dir, items, champ, role)
            self.build_view = v  # what is drawn now
            self.build_head.setText(builds.caption(self.you(), v))
            for w in body:
                w.setVisible(bool(v["mine_n"]))
            if not v["mine_n"]:
                return
            if v["high_n"]:
                self.set_sample(self.build_sample, v["mine_n"], v["high_n"])
            else:
                self.build_sample.hide()
            rows = builds.table(v, items)
            self.build_table.setRowCount(len(rows))
            for i, row in enumerate(rows):
                for c, text in enumerate(row):
                    self.build_table.setItem(i, c, QTableWidgetItem(text))
            self.build_lines.setText("\n".join(v["sentences"]))

        def fetch_items(self):
            def done(_):
                self.builds_drawn = None
                self.show_builds()
            self.run("Fetching item names from Riot Data Dragon", lambda: builds.fetch_items(data_dir), done)

        def fetch_baseline(self):
            champ = self.champ.currentData()
            role = self.targets[champ]

            def done(_):
                self.cache.pop(self.player.currentData(), None)
                self.game_base.clear()
                self.player_changed()
            self.run(f"Looking through NA Master+ games for {champ} {role}",
                     lambda: collect({champ: role}, base_dir, max_minutes=10, log=lambda m: None), done)

    return Window()


def main(argv=None):
    from PySide6.QtWidgets import QApplication

    ap = argparse.ArgumentParser(prog="epoch.desktop", description="Epoch: you vs high rank, desktop window.")
    ap.add_argument("--data-dir", type=Path, default=DATA_DIR)
    args, qt_args = ap.parse_known_args(argv)
    app = QApplication([sys.argv[0]] + qt_args)
    w = make_window(args.data_dir, pull_on_open=True)
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
