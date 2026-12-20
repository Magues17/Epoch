"""The Deaths view: deaths from CHAMPION_KILL events where the player is the victim, the minute buckets, the high-rank
average, the desktop window's tab and the page's section."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from epoch import deaths

from test_sample_size import ME, make_data
from test_trend import my_game, my_rows

try:
    import PySide6  # noqa: F401
except ImportError:
    PySide6 = None
try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

MIN = 60_000
MY_DEATHS = [3, 12, 22, 25]  # minutes; buckets 0-5, 10-15, 20+, 20+
SENTENCE = ("Most of your deaths come at 20+ minutes (12 of 24). The biggest gap to high rank is at 20+ minutes: "
            "2.0 deaths a game against 0.0.")


def kill(minute, killer, victim, x=7000, y=7000):
    return {"type": "CHAMPION_KILL", "timestamp": int(minute * MIN), "killerId": killer, "victimId": victim,
            "position": {"x": x, "y": y}}


def kill_timeline(puuid, death_minutes, kills=()):
    """A timeline with the player as participant 1: he dies at these minutes (at map points along the diagonal) and
    kills participant 2 at the `kills` minutes; participant 2 also kills 3 once, which is nobody's death here."""
    events = ([kill(m, 2, 1, x=1000 + 500 * i, y=1000 + 500 * i) for i, m in enumerate(death_minutes)]
              + [kill(m, 1, 2) for m in kills] + [kill(1, 2, 3)])
    frames = [{"timestamp": m * MIN, "participantFrames": {}, "events": [e for e in events if m * MIN <= e["timestamp"] < (m + 1) * MIN]}
              for m in range(31)]
    return {"metadata": {"participants": [puuid, "mate", "enemy"]}, "info": {"frames": frames}}


def deaths_data(folder):
    """A data folder: 6 Malzahar MIDDLE games where the player dies at 3, 12, 22 and 25 minutes, one more Malzahar
    MIDDLE game with no saved timeline, 2 Zyra UTILITY games where he dies at 7 minutes, and 12 high-rank Malzahar
    MIDDLE games where the high-rank player dies once, at 12 minutes. No high-rank Zyra games."""
    data = make_data(folder, mine=0, high=12)
    for i in range(12):
        (data / "timelines" / f"NA1_h{i}.json").write_text(json.dumps(kill_timeline(f"h{i}", [12])), encoding="utf-8")
    games = ([my_game(f"NA1_d{i}", i) for i in range(7)]
             + [my_game(f"NA1_z{i}", 10 + i, champ="Zyra", pos="UTILITY", cs=30) for i in range(2)])
    for g in games:
        mid = g["metadata"]["matchId"]
        (data / "players" / "me-na1" / "matches" / f"{mid}.json").write_text(json.dumps(g), encoding="utf-8")
        if mid == "NA1_d6":
            continue  # no timeline saved for this one
        tl = kill_timeline(ME, [7] if mid.startswith("NA1_z") else MY_DEATHS, kills=[9])
        (data / "timelines" / f"{mid}.json").write_text(json.dumps(tl), encoding="utf-8")
    return data


class BucketTest(unittest.TestCase):
    def test_bucket_edges(self):
        self.assertEqual(deaths.LABELS, ["0-5", "5-10", "10-15", "15-20", "20+"])
        for minute, want in [(0, 0), (4.999, 0), (5, 1), (9.99, 1), (10, 2), (15, 3), (19.99, 3), (20, 4), (45, 4)]:
            self.assertEqual(deaths.bucket_of(minute * MIN), want, minute)

    def test_only_deaths_where_he_is_the_victim(self):
        got = deaths.death_events(kill_timeline(ME, [3, 22], kills=[9]), ME)
        self.assertEqual([(e["t"], e["bucket"], e["x"], e["y"]) for e in got],
                         [(3 * MIN, 0, 1000, 1000), (22 * MIN, 4, 1500, 1500)])  # his kill at 9 and 2 killing 3 left out
        self.assertEqual(deaths.death_events(kill_timeline(ME, [3]), "someone else"), [])

    def test_outline_is_inside_the_map(self):
        shapes = deaths.outline()
        self.assertEqual([k for k, _ in shapes].count("lane"), 3)
        self.assertEqual({k for k, _ in shapes}, {"border", "base", "lane", "river"})
        for _, line in shapes:
            for x, y in line:
                self.assertTrue(0 <= x <= deaths.MAP_MAX and 0 <= y <= deaths.MAP_MAX, (x, y))


class ViewTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = deaths_data(tmp.name)
        self.tl = self.data / "timelines"
        from epoch.desktop import load
        _, self.rows, _, _, base = load(self.data / "players" / "me-na1", self.data / "baseline")
        self.base_for = lambda c, r: base.get(c, []) if (c, r) == ("Malzahar", "MIDDLE") else []

    def test_one_champion_counts_buckets_against_high_rank(self):
        v = deaths.view(self.rows, self.base_for, self.tl, "Malzahar", "MIDDLE")
        self.assertEqual((v["picked"], v["mine_n"], v["high_n"]), (7, 6, 12))  # one game has no timeline
        self.assertEqual(v["counts"], [6, 0, 6, 0, 12])
        self.assertEqual(v["mine_avg"], [1, 0, 1, 0, 2])
        self.assertEqual(v["high_avg"], [0, 0, 1, 0, 0])
        self.assertEqual(len(v["points"]), 24)
        self.assertEqual({(p["x"], p["y"]) for p in v["points"]}, {(1000, 1000), (1500, 1500), (2000, 2000), (2500, 2500)})
        self.assertEqual(v["sentence"], SENTENCE)
        self.assertEqual(deaths.table(v)[4], ("20+", 12, 2, 0))
        self.assertEqual(deaths.caption("Me#NA1", v),
                         "Me#NA1: 24 deaths in 6 games on Malzahar, MIDDLE, from saved minute-by-minute timelines. "
                         "Remakes left out. 1 game has no saved timeline and is left out. Blue base is bottom left, red "
                         "base top right; a dot is where you died, whichever side you were on.")
        self.assertEqual(deaths.missing_note(v), "")

    def test_a_mix_weighs_high_rank_and_names_pairs_without_it(self):
        v = deaths.view(self.rows, self.base_for, self.tl)
        self.assertEqual(v["counts"], [6, 2, 6, 0, 12])
        self.assertEqual(v["high_avg"], [0, 0, 1, 0, 0])  # Zyra has no high-rank games: only Malzahar is in it
        self.assertEqual(deaths.missing_note(v),
                         "No high-rank timelines saved yet for Zyra UTILITY: the high-rank average leaves them out.")
        z = deaths.view(self.rows, self.base_for, self.tl, role="UTILITY")
        self.assertEqual((z["counts"], z["high_avg"]), ([0, 2, 0, 0, 0], None))
        self.assertEqual(deaths.missing_note(z),
                         "No high-rank timelines saved yet for Zyra UTILITY: there is no high-rank average.")
        self.assertEqual(z["sentence"], "Most of your deaths come at 5-10 minutes (2 of 2). No high-rank timelines "
                                        "saved for these games, so there is nothing to compare with.")
        none = deaths.view(self.rows, self.base_for, self.tl, "Zyra", "MIDDLE")
        self.assertEqual(deaths.caption("Me#NA1", none), "Me#NA1: no saved games on Zyra, MIDDLE.")
        self.assertEqual(deaths.table(none), [])

    def test_sentences(self):
        self.assertEqual(deaths.sentence([0] * 5, None, None), "No saved timelines for these games yet.")
        self.assertEqual(deaths.sentence([0] * 5, [0] * 5, [1] * 5), "No deaths in these games.")
        self.assertTrue(deaths.sentence([1, 1, 0, 0, 0], [0.5, 0.5, 0, 0, 0], [0.4, 0.4, 0, 0, 0]).endswith(
            "In no minute bucket do you die clearly more than high rank (a quarter of a death a game or more)."))


@unittest.skipIf(PySide6 is None, "PySide6 not installed")
class WindowDeathsTest(unittest.TestCase):
    def window(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from epoch.desktop import make_window
        self.app = QApplication.instance() or QApplication([])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        w = make_window(deaths_data(tmp.name))
        self.addCleanup(w.close)
        return w

    def pick(self, combo, value):
        combo.setCurrentIndex(combo.findData(value))

    def test_deaths_tab_draws_when_opened(self):
        w = self.window()
        self.assertEqual(w.tabs.tabText(3), "Deaths")
        self.assertIsNone(w.deaths_drawn)  # timelines are not read until the tab is open
        w.tabs.setCurrentIndex(3)
        self.assertEqual([w.deaths_champ.itemText(i) for i in range(w.deaths_champ.count())],
                         ["All champions", "Malzahar (7 games)", "Zyra (2 games)"])
        self.assertEqual(len(w.deaths_map.points), 26)
        self.assertFalse(w.deaths_note.isHidden())
        self.pick(w.deaths_champ, "Malzahar")
        self.assertEqual(len(w.deaths_map.points), 24)
        bars = {s.label(): [s.at(i) for i in range(s.count())] for s in w.deaths_chart.chart().series()[0].barSets()}
        self.assertEqual(bars, {"Me#NA1, deaths a game": [1, 0, 1, 0, 2], "High rank, deaths a game": [0, 0, 1, 0, 0]})
        self.assertEqual(w.deaths_line.text(), SENTENCE)
        self.assertEqual(w.deaths_counts.text(), "Your deaths in all: 0-5 min 6, 5-10 min 0, 10-15 min 6, 15-20 min 0, 20+ min 12.")
        self.assertEqual(w.deaths_sample.text(), "you: 6 games, high rank: 12 games. Low confidence: fewer than 10 games on your side.")
        self.assertTrue(w.deaths_note.isHidden())
        w.deaths_map.grab()  # paints the outline and the dots without an error

    def test_a_pick_without_high_rank_games(self):
        w = self.window()
        w.tabs.setCurrentIndex(3)
        self.pick(w.deaths_role, "UTILITY")
        self.assertEqual([s.label() for s in w.deaths_chart.chart().series()[0].barSets()], ["Me#NA1, deaths a game"])
        self.assertTrue(w.deaths_sample.isHidden())
        self.assertEqual(w.deaths_note.text(), "No high-rank timelines saved yet for Zyra UTILITY: there is no high-rank average.")


@unittest.skipIf(AppTest is None, "streamlit not installed")
class PageDeathsTest(unittest.TestCase):
    def run_page(self, **picks):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        deaths_data(tmp.name)
        argv = sys.argv
        sys.argv = ["app.py", "--data-dir", tmp.name]
        try:
            at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "epoch" / "app.py"), default_timeout=30)
            at.run()
            for key, value in picks.items():
                at.selectbox(key=key).set_value(value)
            if picks:
                at.run()
        finally:
            sys.argv = argv
        self.assertEqual([e.value for e in at.exception], [])
        return at

    def test_deaths_section_with_all_games(self):
        at = self.run_page()
        self.assertEqual([h.value for h in at.subheader][-3:], ["Deaths", "Goals", "Build"])
        self.assertEqual(at.selectbox(key="deaths_champ").options, ["All champions", "Malzahar (7 games)", "Zyra (2 games)"])
        caps = [c.value for c in at.caption]
        self.assertTrue(any(c.startswith("Me#NA1: 26 deaths in 8 games on all champions, all roles") for c in caps))
        self.assertIn(":orange[No high-rank timelines saved yet for Zyra UTILITY: the high-rank average leaves them out.]", caps)
        marks = [m.value for m in at.markdown]
        self.assertIn("**Where you died**", marks)
        self.assertIn("**Deaths by minute**", marks)

    def test_champion_pick(self):
        at = self.run_page(deaths_champ="Malzahar", deaths_role="MIDDLE")
        marks = [m.value for m in at.markdown]
        self.assertIn(SENTENCE, marks)
        self.assertIn("Your deaths in all: 0-5 min 6, 5-10 min 0, 10-15 min 6, 15-20 min 0, 20+ min 12.", marks)
        self.assertIn("you: 6 games, high rank: 12 games. Low confidence: fewer than 10 games on your side.",
                      [c.value.strip(":orange[]") for c in at.caption])


if __name__ == "__main__":
    unittest.main()
