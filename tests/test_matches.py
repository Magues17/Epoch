"""The Matches list and one game against high rank: the helpers, the desktop window's tab and the page's section."""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from epoch.matches import game_length, game_lines, game_sample_line, game_title, match_list
from epoch.summary import game_row

from test_sample_size import ME, make_data, timeline
from test_summary import player

try:
    import PySide6  # noqa: F401
except ImportError:
    PySide6 = None
try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

CREATED = 1_766_000_000_000  # gameCreation in ms


def one_game(mid="NA1_g1", pos="MIDDLE", k=5, d=3, a=7, win=True, duration=1830, created=CREATED):
    return {"metadata": {"matchId": mid},
            "info": {"gameCreation": created, "gameDuration": duration, "participants": [
                player(ME, 100, "Malzahar", k, d, a, 20000, pos=pos, win=win),
                player("mate", 100, "Nami", 1, 2, 12, 6000, pos="UTILITY", win=win),
                player("enemy", 200, "Ahri", 4, 5, 3, 18000, pos="MIDDLE", win=not win),
            ]}}


def add_off_role_game(data):
    """A Malzahar TOP game for the player: no high-rank Malzahar TOP games are saved."""
    me = Path(data) / "players" / "me-na1"
    (me / "matches" / "NA1_top.json").write_text(json.dumps(one_game("NA1_top", pos="TOP", created=CREATED)),
                                                 encoding="utf-8")
    (Path(data) / "timelines" / "NA1_top.json").write_text(json.dumps(timeline(ME)), encoding="utf-8")


class HelpersTest(unittest.TestCase):
    def test_game_length_is_minutes_and_seconds(self):
        self.assertEqual(game_length(1830), "30:30")
        self.assertEqual(game_length(65), "1:05")
        self.assertEqual(game_length(None), "0:00")

    def test_game_row_keeps_the_game_length(self):
        self.assertEqual(game_row(one_game(duration=1234), ME)["duration"], 1234)

    def test_one_line_per_game_with_every_column(self):
        rows = [game_row(one_game("NA1_a", k=5, d=3, a=7, win=True), ME),
                game_row(one_game("NA1_b", k=0, d=4, a=1, win=False, duration=600), ME)]
        lines = match_list(rows)
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0], {
            "Date": datetime.fromtimestamp(CREATED / 1000).strftime("%Y-%m-%d %H:%M"),
            "Champion": "Malzahar", "Role": "MIDDLE", "Result": "Win", "KDA": "5/3/7 (4.00)",
            "CS/min": "5.2",  # (150 + 10) CS over 30.5 minutes
            "Length": "30:30"})
        self.assertEqual((lines[1]["Result"], lines[1]["KDA"], lines[1]["Length"]), ("Loss", "0/4/1 (0.25)", "10:00"))

    def test_one_game_against_high_rank_uses_compare_without_win_rate(self):
        row = game_row(one_game(k=4, d=2, a=6), ME)
        high = [game_row(one_game(f"NA1_h{i}", k=6, d=2, a=6), ME) for i in range(3)]
        lines = {l["key"]: l for l in game_lines(row, high)}
        self.assertNotIn("win_rate", lines)  # one game is a win or a loss; that is in the list
        self.assertEqual((lines["kda"]["you"], lines["kda"]["high_rank"]), (5.0, 6.0))
        self.assertAlmostEqual(lines["kda"]["gap"], -1 / 6)
        self.assertEqual((lines["deaths"]["you"], lines["deaths"]["gap"]), (2, 0.0))
        self.assertIsNone(game_lines(row, []))  # no high-rank games for this champion and role

    def test_title_and_sample_line(self):
        row = game_row(one_game(k=5, d=3, a=7, win=False), ME)
        self.assertTrue(game_title(row).endswith(", Malzahar MIDDLE, Loss, 5/3/7"))
        self.assertEqual(game_sample_line(50), "this game vs 50 high-rank games")
        self.assertEqual(game_sample_line(1),
                         "this game vs 1 high-rank game. Low confidence: fewer than 10 games on the high-rank side.")


@unittest.skipIf(PySide6 is None, "PySide6 not installed")
class WindowMatchesTest(unittest.TestCase):
    def window(self, off_role=False, **kw):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from epoch.desktop import make_window
        self.app = QApplication.instance() or QApplication([])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        data = make_data(tmp.name, **kw)
        if off_role:
            add_off_role_game(data)
        w = make_window(data)
        self.addCleanup(w.close)
        return w

    def test_matches_tab_lists_every_game(self):
        w = self.window(mine=3, high=12)
        self.assertEqual([w.tabs.tabText(i) for i in range(w.tabs.count())], ["You vs high rank", "Matches", "Trend", "Deaths", "Goals", "Build"])
        t = w.match_table
        self.assertEqual([t.horizontalHeaderItem(c).text() for c in range(t.columnCount())],
                         ["Date", "Champion", "Role", "Result", "KDA", "CS/min", "Length"])
        self.assertEqual(t.rowCount(), 3)
        self.assertEqual([t.item(0, c).text() for c in range(1, 7)],
                         ["Malzahar", "MIDDLE", "Win", "5/3/7 (4.00)", "5.3", "30:00"])
        self.assertTrue(w.game_head.isHidden() and w.game_table.isHidden())  # nothing opened yet

    def test_picking_a_game_shows_it_against_high_rank(self):
        w = self.window(mine=3, high=12)
        w.match_table.selectRow(1)
        self.assertTrue(w.game_head.text().endswith("Malzahar MIDDLE, Win, 5/3/7"))
        self.assertEqual(w.game_table.rowCount(), 7)
        self.assertEqual(w.game_table.item(0, 0).text(), "CS per minute")  # the laner set: CS first
        self.assertFalse(w.game_table.isHidden())
        self.assertEqual(w.game_sample.text(), "this game vs 12 high-rank games")
        self.assertFalse(w.game_gaps.isHidden())
        w.match_table.clearSelection()
        self.assertTrue(w.game_table.isHidden())

    def test_game_off_the_main_role_reads_its_own_baseline(self):
        w = self.window(mine=3, high=12, off_role=True)
        i = next(i for i, r in enumerate(w.rows) if r["role"] == "TOP")
        w.match_table.selectRow(i)
        self.assertEqual(w.game_status.text(), "No high-rank games saved yet for Malzahar TOP.")
        self.assertTrue(w.game_table.isHidden())

    def test_first_tab_is_unchanged(self):
        w = self.window(mine=3, high=12)
        self.assertEqual(w.table.rowCount(), 8)  # the champion table still has win rate
        self.assertFalse(w.table.isHidden())


@unittest.skipIf(AppTest is None, "streamlit not installed")
class PageMatchesTest(unittest.TestCase):
    def run_page(self, pick=None, **kw):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        make_data(tmp.name, **kw)
        argv = sys.argv
        sys.argv = ["app.py", "--data-dir", tmp.name]
        try:
            at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "epoch" / "app.py"), default_timeout=30)
            if pick is not None:  # what a click on a row of the Matches list puts in the session
                at.session_state["matches"] = {"selection": {"rows": [pick], "columns": [], "cells": []}}
            at.run()
        finally:
            sys.argv = argv
        self.assertEqual([e.value for e in at.exception], [])
        return at

    def test_matches_section_lists_every_game(self):
        at = self.run_page(mine=3, high=12)
        self.assertIn("Matches", [h.value for h in at.subheader])
        frame = at.dataframe[-1].value
        self.assertEqual(list(frame.columns), ["Date", "Champion", "Role", "Result", "KDA", "CS/min", "Length"])
        self.assertEqual(len(frame), 3)
        self.assertEqual(len(at.dataframe), 2)  # the stat table and the list; no game opened yet

    def test_picked_game_shows_against_high_rank(self):
        at = self.run_page(pick=0, mine=3, high=12)
        game = at.dataframe[-1].value
        self.assertEqual(list(game["Stat"])[0], "CS per minute")  # the laner set: CS first
        self.assertNotIn("Win rate", list(game["Stat"]))
        self.assertIn("this game vs 12 high-rank games", [c.value for c in at.caption])


if __name__ == "__main__":
    unittest.main()
