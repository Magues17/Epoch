"""Goals: up to 3 targets per champion and role, hits over the last 10 games, the suggested starting goal, the file,
the desktop window's tab and the page's section."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from epoch import goals

from test_sample_size import ME, timeline
from test_trend import trend_data

try:
    import PySide6  # noqa: F401
except ImportError:
    PySide6 = None
try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None


def row(i, champ="Malzahar", role="MIDDLE", d=3, cs_min=6.0, vision_min=0.8, remake=False):
    return {"match_id": f"NA1_g{i}", "puuid": ME, "created": i, "champion": champ, "role": role, "d": d, "kda": 3.0,
            "cs_min": cs_min, "gold_min": 400.0, "vision_min": vision_min, "wards_placed_10": 3.0, "kp": 0.5,
            "remake": remake}


class FileTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = goals.goals_path(tmp.name)

    def test_no_file_is_no_goals_and_a_saved_file_reads_back(self):
        self.assertEqual(self.path.name, "goals.json")
        self.assertEqual(goals.load_goals(self.path), {})
        data = goals.add_goal({}, "Me#NA1", "Malzahar", "MIDDLE", "cs10", 70)
        goals.add_goal(data, "Me#NA1", "Malzahar", "MIDDLE", "deaths", 4)
        goals.save_goals(self.path, data)
        back = goals.load_goals(self.path)
        self.assertEqual(goals.get_goals(back, "Me#NA1", "Malzahar", "MIDDLE"),
                         [{"stat": "cs10", "target": 70.0}, {"stat": "deaths", "target": 4.0}])
        self.assertEqual(goals.get_goals(back, "Me#NA1", "Malzahar", "TOP"), [])  # per champion and role
        self.assertEqual(goals.get_goals(back, "Other#NA1", "Malzahar", "MIDDLE"), [])  # per player

    def test_a_broken_file_reads_as_no_goals(self):
        self.path.write_text("{not json", encoding="utf-8")
        self.assertEqual(goals.load_goals(self.path), {})

    def test_data_folder_is_gitignored(self):
        ignore = (Path(__file__).resolve().parent.parent / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.assertIn("data/", ignore)


class GoalSetTest(unittest.TestCase):
    def test_at_most_three_and_a_goal_on_the_same_stat_replaces_it(self):
        data = {}
        for stat, target in (("cs10", 70), ("deaths", 4), ("vision_min", 1.0)):
            goals.add_goal(data, "Me#NA1", "Malzahar", "MIDDLE", stat, target)
        goals.add_goal(data, "Me#NA1", "Malzahar", "MIDDLE", "cs10", 75)  # replaces, still three
        self.assertEqual([(g["stat"], g["target"]) for g in goals.get_goals(data, "Me#NA1", "Malzahar", "MIDDLE")],
                         [("deaths", 4.0), ("vision_min", 1.0), ("cs10", 75.0)])
        with self.assertRaisesRegex(ValueError, "At most 3 goals for Malzahar MIDDLE"):
            goals.add_goal(data, "Me#NA1", "Malzahar", "MIDDLE", "kda", 3)
        goals.add_goal(data, "Me#NA1", "Ahri", "MIDDLE", "kda", 3)  # another champion has its own three

    def test_remove_and_the_last_one_leaves_nothing_behind(self):
        data = goals.add_goal({}, "Me#NA1", "Malzahar", "MIDDLE", "cs10", 70)
        goals.add_goal(data, "Me#NA1", "Malzahar", "MIDDLE", "deaths", 4)
        goals.remove_goal(data, "Me#NA1", "Malzahar", "MIDDLE", "cs10")
        self.assertEqual(goals.get_goals(data, "Me#NA1", "Malzahar", "MIDDLE"), [{"stat": "deaths", "target": 4.0}])
        goals.remove_goal(data, "Me#NA1", "Malzahar", "MIDDLE", "deaths")
        self.assertEqual(data, {})

    def test_a_support_has_no_cs_or_gold_goals(self):
        self.assertNotIn("cs10", goals.role_stats("UTILITY"))
        self.assertNotIn("gold_min", goals.role_stats("UTILITY"))
        self.assertIn("vision_min", goals.role_stats("UTILITY"))
        self.assertEqual(goals.role_stats("MIDDLE")[0], "cs10")
        with self.assertRaises(ValueError):
            goals.add_goal({}, "Me#NA1", "Nami", "UTILITY", "cs10", 20)

    def test_goal_text_reads_the_way_round_the_stat_goes(self):
        self.assertEqual(goals.goal_text({"stat": "cs10", "target": 70}), "CS at 10 min >= 70")
        self.assertEqual(goals.goal_text({"stat": "deaths", "target": 4}), "Deaths <= 4")
        self.assertEqual(goals.goal_text({"stat": "vision_min", "target": 1.0}), "Vision score per minute >= 1.00")


class ProgressTest(unittest.TestCase):
    def test_counts_the_newest_ten_games_on_the_champion_and_role(self):
        rows = [row(i, d=i % 6) for i in range(12)] + [row(20, champ="Ahri"), row(21, remake=True)]
        games = goals.last_games(rows, "Malzahar", "MIDDLE")
        self.assertEqual([r["created"] for r in games], list(range(11, 1, -1)))  # newest first, 10 at most
        p = goals.progress({"stat": "deaths", "target": 2}, games, "nowhere")
        # deaths of games 11..2: 5 4 3 2 1 0 5 4 3 2
        self.assertEqual(p["marks"], [False, False, False, True, True, True, False, False, False, True])
        self.assertEqual((p["hits"], p["counted"]), (4, 10))
        self.assertAlmostEqual(p["average"], 2.9)
        self.assertEqual(goals.progress_line(p), "Deaths <= 2: hit in 4 of the last 10 games.")
        self.assertEqual(goals.marks_text(p["marks"][:4]), "\u2717 \u2717 \u2717 \u2713")

    def test_cs_at_10_is_read_from_the_timeline_and_a_game_without_one_has_no_data(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        (folder / "NA1_g1.json").write_text(json.dumps(timeline(ME)), encoding="utf-8")  # 7 CS a minute: 70 at 10
        (folder / "NA1_g2.json").write_text(json.dumps(timeline(ME, minutes=8)), encoding="utf-8")  # ended before 10
        games = [row(3), row(2), row(1)]  # game 3 has no saved timeline
        self.assertEqual(goals.value(row(1), "cs10", folder), 70)
        p = goals.progress({"stat": "cs10", "target": 70}, games, folder)
        self.assertEqual(p["marks"], [None, None, True])
        self.assertEqual(goals.progress_line(p), "CS at 10 min >= 70: hit in 1 of the last 3 games (2 without the data).")
        self.assertEqual(goals.marks_text(p["marks"]), "- - \u2713")
        none = goals.progress({"stat": "cs10", "target": 70}, [row(3)], folder)
        self.assertEqual(goals.progress_line(none), "CS at 10 min >= 70: no game here has it yet.")


class SuggestTest(unittest.TestCase):
    def test_biggest_gap_and_halfway_rounded_toward_high_rank(self):
        mine = [row(i, cs_min=6.0, vision_min=0.5, d=6) for i in range(5)]
        high = [row(100 + i, cs_min=8.0, vision_min=1.0, d=4) for i in range(10)]
        # gaps: CS 25%, deaths 50% (6 against 4), vision 50%; on a tie the first in the set order is kept
        s = goals.suggest(mine, high, "MIDDLE", "nowhere")
        self.assertEqual((s["stat"], s["target"]), ("deaths", 5.0))
        s = goals.suggest(mine, high, "MIDDLE", "nowhere", skip={"deaths"})
        self.assertEqual((s["stat"], s["target"]), ("vision_min", 0.75))
        self.assertEqual(goals.suggest_line(s, "Malzahar", "MIDDLE"),
                         "Biggest gap: Vision score per minute. You average 0.50 over your last 5 games; high-rank "
                         "Malzahar MIDDLE players average 1.00 (10 games). Suggested starting goal, halfway there: "
                         "Vision score per minute >= 0.75.")

    def test_rounding_goes_toward_high_rank(self):
        self.assertEqual(goals.round_toward("cs_min", 4.5857, True), 4.6)
        self.assertEqual(goals.round_toward("cs10", 77.2, True), 78)
        self.assertEqual(goals.round_toward("deaths", 5.5, False), 5)
        self.assertEqual(goals.round_toward("vision_min", 0.71, True), 0.75)
        self.assertEqual(goals.round_toward("cs_min", 4.6, True), 4.6)  # already on a step: kept

    def test_nothing_behind_suggests_nothing(self):
        same = [row(i) for i in range(5)]
        self.assertIsNone(goals.suggest(same, same, "MIDDLE", "nowhere"))
        self.assertTrue(goals.suggest_line(None, "Malzahar", "MIDDLE").startswith("You are at or above high rank"))
        self.assertIsNone(goals.suggest(same, [], "MIDDLE", "nowhere"))  # no high-rank games

    def test_view_puts_it_together(self):
        mine = [row(i, cs_min=6.0) for i in range(5)]
        high = [row(100 + i, cs_min=8.0) for i in range(10)]
        data = goals.add_goal({}, "Me#NA1", "Malzahar", "MIDDLE", "cs_min", 7)
        v = goals.view(mine, high, data, "Me#NA1", "Malzahar", "MIDDLE", "nowhere")
        self.assertEqual(len(v["progress"]), 1)
        self.assertEqual((v["progress"][0]["hits"], v["progress"][0]["counted"]), (0, 5))
        self.assertTrue(v["room"])
        self.assertIsNone(v["suggestion"])  # the only gap already has a goal
        self.assertEqual(goals.caption("Me#NA1", v), "Me#NA1: your last 5 games on Malzahar MIDDLE, newest first "
                                                     "(at most 10). Remakes left out. Up to 3 goals per champion and role.")


@unittest.skipIf(PySide6 is None, "PySide6 not installed")
class WindowGoalsTest(unittest.TestCase):
    """trend_data: 7 Malzahar MIDDLE games (2 to 5 CS a minute, oldest first; 70 CS at 10) and 2 Zyra UTILITY games;
    12 high-rank Malzahar MIDDLE games at 5.33 CS a minute, the same deaths, KDA, gold and vision."""

    def window(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from epoch.desktop import make_window
        self.app = QApplication.instance() or QApplication([])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = trend_data(tmp.name)
        w = make_window(self.data)
        self.addCleanup(w.close)
        return w

    def add(self, w, stat, target):
        w.goals_stat.setCurrentIndex(w.goals_stat.findData(stat))
        w.goals_target.setValue(target)
        w.add_goal()

    def test_goals_tab_pick_and_suggestion(self):
        w = self.window()
        self.assertEqual([w.tabs.tabText(i) for i in range(w.tabs.count())],
                         ["You vs high rank", "Matches", "Trend", "Deaths", "Goals", "Build"])
        self.assertEqual([w.goals_pick.itemText(i) for i in range(w.goals_pick.count())],
                         ["Malzahar MIDDLE (7 games)", "Zyra UTILITY (2 games)"])
        self.assertTrue(w.goals_table.isHidden())
        self.assertFalse(w.goals_none.isHidden())
        self.assertEqual(w.goals_view["suggestion"]["stat"], "cs_min")  # 3.9 against 5.3: the only gap
        self.assertEqual(w.goals_view["suggestion"]["target"], 4.6)
        self.assertIn("Suggested starting goal, halfway there: CS per minute >= 4.6.", w.goals_suggest.text())
        self.assertEqual(w.goals_stat.itemData(0), "cs10")
        w.goals_pick.setCurrentIndex(1)  # Zyra UTILITY: a support, no CS goals, no high-rank games
        self.assertNotIn("cs10", [w.goals_stat.itemData(i) for i in range(w.goals_stat.count())])
        self.assertTrue(w.goals_use.isHidden())

    def test_add_use_and_remove_save_to_the_file(self):
        w = self.window()
        self.add(w, "cs10", 70)
        self.add(w, "deaths", 2)
        w.use_suggestion()
        saved = json.loads((self.data / "goals.json").read_text(encoding="utf-8"))
        self.assertEqual(saved, {"Me#NA1": {"Malzahar|MIDDLE": [{"stat": "cs10", "target": 70.0},
                                                                {"stat": "deaths", "target": 2.0},
                                                                {"stat": "cs_min", "target": 4.6}]}})
        t = w.goals_table
        self.assertEqual([[t.item(i, j).text() for j in range(4)] for i in range(t.rowCount())], [
            ["CS at 10 min >= 70", "7 of 7", " ".join(["\u2713"] * 7), "70.0"],
            ["Deaths <= 2", "0 of 7", " ".join(["\u2717"] * 7), "3.0"],
            ["CS per minute >= 4.6", "2 of 7", "\u2713 \u2713 \u2717 \u2717 \u2717 \u2717 \u2717", "3.9"],
        ])
        self.assertFalse(w.goals_use.isEnabled() and not w.goals_use.isHidden())  # three goals: no room
        self.add(w, "kda", 3)  # a fourth: refused, with the reason
        self.assertEqual(w.goals_msg.text(), "At most 3 goals for Malzahar MIDDLE: remove one first.")
        self.assertEqual(t.rowCount(), 3)
        t.selectRow(1)
        w.remove_goal()
        self.assertEqual([t.item(i, 0).text() for i in range(t.rowCount())], ["CS at 10 min >= 70", "CS per minute >= 4.6"])
        self.assertEqual(len(json.loads((self.data / "goals.json").read_text(encoding="utf-8"))["Me#NA1"]["Malzahar|MIDDLE"]), 2)

    def test_other_tabs_are_unchanged(self):
        w = self.window()
        self.assertEqual(w.match_table.rowCount(), 9)
        self.assertEqual(len(w.trend_view["games"]), 9)


@unittest.skipIf(AppTest is None, "streamlit not installed")
class PageGoalsTest(unittest.TestCase):
    def page(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = trend_data(tmp.name)
        self.argv = sys.argv
        sys.argv = ["app.py", "--data-dir", tmp.name]
        self.addCleanup(setattr, sys, "argv", self.argv)
        at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "epoch" / "app.py"), default_timeout=30)
        at.run()
        self.assertEqual([e.value for e in at.exception], [])
        return at

    def test_goals_section_suggests_adds_and_removes(self):
        at = self.page()
        self.assertEqual([h.value for h in at.subheader][-2:], ["Goals", "Build"])
        self.assertEqual(at.selectbox(key="goals_pick").options, ["Malzahar MIDDLE (7 games)", "Zyra UTILITY (2 games)"])
        self.assertIn("No goals yet for this champion and role. Add one below, or use the suggested one.",
                      [m.value for m in at.markdown])
        at.button(key="goals_use").click().run()
        at.selectbox(key="goals_stat").set_value("cs10").run()
        at.number_input(key="goals_target_cs10").set_value(70).run()
        at.button(key="goals_add").click().run()
        self.assertEqual([e.value for e in at.exception], [])
        saved = json.loads((self.data / "goals.json").read_text(encoding="utf-8"))
        self.assertEqual(saved, {"Me#NA1": {"Malzahar|MIDDLE": [{"stat": "cs_min", "target": 4.6},
                                                                {"stat": "cs10", "target": 70.0}]}})
        marks = [m.value for m in at.markdown]
        self.assertIn("CS per minute >= 4.6: hit in 2 of the last 7 games.", marks)
        self.assertIn("CS at 10 min >= 70: hit in 7 of the last 7 games.", marks)
        self.assertEqual(len(at.table), 1)
        at.button(key="goals_remove_cs_min").click().run()
        saved = json.loads((self.data / "goals.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["Me#NA1"]["Malzahar|MIDDLE"], [{"stat": "cs10", "target": 70.0}])


if __name__ == "__main__":
    unittest.main()
