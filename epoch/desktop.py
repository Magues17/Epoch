"""You vs high rank, as a desktop window (PySide6, like ARC). Run: pythonw -m epoch.desktop

Same features as the page (epoch/app.py): Riot ID box and Load, Player and Champion picks, the summary
line, the stat table with a bar for "You as % of high rank", Biggest gaps, the Master+ fetch button when
there is no baseline yet, and the minute-by-minute chart (CS, Gold, XP or Vision, picked above it). Slow Riot calls run off the window's thread.
"""
import argparse
import sys
import threading
from pathlib import Path

from epoch.baseline import collect, load_baseline
from epoch.compare import average, biggest_gaps, compare, gap_sentence, low_confidence, main_role, sample_line
from epoch.players import list_players, load_player
from epoch.riot_client import RiotClient, RiotError
from epoch.summary import load_saved, summarize
from epoch import timelines

REPO = Path(__file__).resolve().parent.parent
DATA_DIR = REPO / "data"
ICON = REPO / "assets" / "epoch.ico"
FMT = {"kda": "{:.2f}", "deaths": "{:.1f}", "cs_min": "{:.1f}", "gold_min": "{:.0f}", "vision_min": "{:.2f}",
       "dmg_share": "{:.0%}", "kp": "{:.0%}", "win_rate": "{:.0%}"}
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


def make_window(data_dir=DATA_DIR):
    """The Epoch window (not yet shown). Needs a QApplication."""
    from PySide6.QtCharts import QChart, QChartView, QLineSeries, QValueAxis
    from PySide6.QtCore import QObject, QRectF, Qt, Signal
    from PySide6.QtGui import QColor, QIcon, QPainter
    from PySide6.QtWidgets import (QApplication, QComboBox, QFrame, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
                                   QLineEdit, QMainWindow, QPushButton, QScrollArea, QStyledItemDelegate,
                                   QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget, QAbstractItemView)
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
            self.load_btn = QPushButton("Load last 20 games")
            self.load_btn.clicked.connect(self.load_player)
            self.riot_id.returnPressed.connect(self.load_player)
            row.addWidget(self.riot_id, 3)
            row.addWidget(self.load_btn, 1)
            bv.addLayout(row)
            bv.addWidget(QLabel("Player"))
            self.player = QComboBox()
            self.player.currentIndexChanged.connect(self.player_changed)
            bv.addWidget(self.player)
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

            self.table = QTableWidget(0, 4)
            self.table.setHorizontalHeaderLabels(["Stat", "You", "High rank", "You as % of high rank"])
            self.table.horizontalHeaderItem(3).setToolTip("100% = high-rank level; for deaths, fewer is better")
            self.table.verticalHeader().hide()
            self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
            self.table.setSelectionMode(QAbstractItemView.NoSelection)
            self.table.setItemDelegateForColumn(3, BarDelegate(self.table))
            hh = self.table.horizontalHeader()
            for c, width in ((0, 230), (1, 100), (2, 100)):
                hh.setSectionResizeMode(c, QHeaderView.Fixed)
                self.table.setColumnWidth(c, width)
            hh.setSectionResizeMode(3, QHeaderView.Stretch)
            self.table.verticalHeader().setDefaultSectionSize(32)
            self.table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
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
            self.setCentralWidget(scroll)
            self.refresh_players(select_typed=True)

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
            riot_id = self.riot_id.text()

            def done(folder):
                self.cache.clear()
                self.refresh_players(select=str(folder))
            self.run(f"Loading {riot_id} (about 30 seconds)", lambda: load_player(riot_id, data_dir, log=lambda m: None), done)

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
                self.set_status(f"Nothing saved in {player_dir}. Load the player again.", error=True)
                return
            self.account, self.rows, champs, self.targets, self.base = self.cache[player_dir]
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

            lines = compare(mine, high)
            self.table.setRowCount(len(lines))
            for i, (stat, you, hr, pct) in enumerate(table_rows(lines)):
                for j, text in enumerate((stat, you, hr)):
                    it = QTableWidgetItem(text)
                    if j:
                        it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    self.table.setItem(i, j, it)
                bar = QTableWidgetItem()
                bar.setData(Qt.UserRole, pct)
                self.table.setItem(i, 3, bar)
            self.table.setFixedHeight(self.table.horizontalHeader().height() + 32 * len(lines) + 4)
            self.table.show()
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
                if self.busy:
                    return
                n = len(missing)
                self.run(f"Fetching minute-by-minute data for {n} games (about {n * 1.2:.0f} seconds)",
                         lambda: timelines.fetch_timelines(missing, tl_dir, RiotClient(), log=lambda m: None),
                         lambda _: self.champ.currentData() == champ and self.show_cs(champ))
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

        def fetch_baseline(self):
            champ = self.champ.currentData()
            role = self.targets[champ]

            def done(_):
                self.cache.pop(self.player.currentData(), None)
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
    w = make_window(args.data_dir)
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
