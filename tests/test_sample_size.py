"""The sample-size line and the low-confidence flag: the text, the desktop window and the page."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from epoch.compare import low_confidence, sample_line

from test_summary import player

try:
    import PySide6  # noqa: F401
except ImportError:
    PySide6 = None
try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

ME = "me-puuid"
FLAG_MINE = "you: 3 games, high rank: 12 games. Low confidence: fewer than 10 games on your side."


def game(mid, puuid):
    return {"metadata": {"matchId": mid},
            "info": {"gameCreation": 1, "gameDuration": 1800, "participants": [
                player(puuid, 100, "Malzahar", 5, 3, 7, 20000, pos="MIDDLE"),
                player("sup-" + mid, 100, "Nami", 1, 2, 12, 6000, pos="UTILITY"),
                player("enemy-" + mid, 200, "Ahri", 4, 5, 3, 18000, pos="MIDDLE"),
            ]}}


def timeline(puuid, minutes=12):
    frames = [{"timestamp": m * 60_000, "participantFrames": {"1": {"minionsKilled": 7 * m, "jungleMinionsKilled": 0}}}
              for m in range(minutes + 1)]
    return {"metadata": {"participants": [puuid]}, "info": {"frames": frames}}


def make_data(folder, mine=3, high=12, high_timelines=None):
    """A data folder: one player with `mine` Malzahar games and `high` high-rank games. Every game has a saved
    timeline, so nothing is asked of Riot; only the first `high_timelines` high-rank ones (default: all) hold
    the player's CS."""
    data = Path(folder)
    me = data / "players" / "me-na1"
    for d in (me / "matches", data / "baseline" / "matches", data / "timelines"):
        d.mkdir(parents=True)
    (me / "account.json").write_text(json.dumps({"puuid": ME, "gameName": "Me", "tagLine": "NA1"}), encoding="utf-8")
    for i in range(mine):
        (me / "matches" / f"NA1_m{i}.json").write_text(json.dumps(game(f"NA1_m{i}", ME)), encoding="utf-8")
        (data / "timelines" / f"NA1_m{i}.json").write_text(json.dumps(timeline(ME)), encoding="utf-8")
    for i in range(high):
        (data / "baseline" / "matches" / f"NA1_h{i}.json").write_text(json.dumps(game(f"NA1_h{i}", f"h{i}")), encoding="utf-8")
        in_it = high_timelines is None or i < high_timelines  # else a saved timeline without the player: no CS data
        (data / "timelines" / f"NA1_h{i}.json").write_text(json.dumps(timeline(f"h{i}" if in_it else "nobody")), encoding="utf-8")
    return data


class SampleLineTest(unittest.TestCase):
    def test_both_sides_at_10_or_more_has_no_flag(self):
        self.assertEqual(sample_line(10, 50), "you: 10 games, high rank: 50 games")
        self.assertFalse(low_confidence(10, 10))

    def test_flag_names_the_short_side(self):
        self.assertEqual(sample_line(5, 50), "you: 5 games, high rank: 50 games. Low confidence: fewer than 10 games on your side.")
        self.assertEqual(sample_line(20, 9), "you: 20 games, high rank: 9 games. Low confidence: fewer than 10 games on the high-rank side.")
        self.assertEqual(sample_line(1, 0), "you: 1 game, high rank: 0 games. Low confidence: fewer than 10 games on both sides.")
        self.assertTrue(low_confidence(9, 50) and low_confidence(50, 9))


@unittest.skipIf(PySide6 is None, "PySide6 not installed")
class WindowSampleTest(unittest.TestCase):
    def window(self, **kw):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from epoch.desktop import make_window
        self.app = QApplication.instance() or QApplication([])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        w = make_window(make_data(tmp.name, **kw))
        self.addCleanup(w.close)
        return w

    def test_every_comparison_shows_its_sample_and_the_flag(self):
        w = self.window(mine=3, high=12, high_timelines=8)
        for label in (w.sample, w.gaps_sample):  # under the stat table and under Biggest gaps
            self.assertEqual(label.text(), FLAG_MINE)
            self.assertFalse(label.isHidden())
            self.assertIn("#8a5a00", label.styleSheet())
        # the CS chart counts the games that have minute-by-minute data: 8 of the 12 high-rank games here
        self.assertEqual(w.cs_sample.text(), "you: 3 games, high rank: 8 games. Low confidence: fewer than 10 games on both sides.")
        self.assertFalse(w.cs_sample.isHidden())

    def test_no_flag_with_10_games_on_both_sides(self):
        w = self.window(mine=10, high=12)
        for label in (w.sample, w.gaps_sample, w.cs_sample):
            self.assertEqual(label.text(), "you: 10 games, high rank: 12 games")
            self.assertIn("gray", label.styleSheet())


@unittest.skipIf(AppTest is None, "streamlit not installed")
class PageSampleTest(unittest.TestCase):
    def captions(self, **kw):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        make_data(tmp.name, **kw)
        argv = sys.argv
        sys.argv = ["app.py", "--data-dir", tmp.name]
        try:
            at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "epoch" / "app.py"), default_timeout=30).run()
        finally:
            sys.argv = argv
        self.assertEqual([e.value for e in at.exception], [])
        return [c.value for c in at.caption]

    def test_every_comparison_shows_its_sample_and_the_flag(self):
        caps = self.captions(mine=3, high=12)
        self.assertEqual(caps.count(f":orange[{FLAG_MINE}]"), 5)  # stat table, Biggest gaps, CS chart, Trend, Deaths

    def test_no_flag_with_10_games_on_both_sides(self):
        caps = self.captions(mine=10, high=12)
        self.assertEqual(caps.count("you: 10 games, high rank: 12 games"), 5)  # the Trend and Deaths sections show it too
        self.assertFalse(any("Low confidence" in c for c in caps))


if __name__ == "__main__":
    unittest.main()
