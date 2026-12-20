"""The after-game card: the rules on the numbers, the desktop window and the page."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from epoch import postgame
from epoch.summary import game_row

from test_sample_size import ME, game, make_data, timeline
from test_summary import player

try:
    import PySide6  # noqa: F401
except ImportError:
    PySide6 = None
try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

NEWEST = 1_766_000_000_000  # gameCreation of the newest game, later than the fixture games (created 1)


def newest_game(mid="NA1_new"):
    """A 30-minute Malzahar MIDDLE loss, newer than the others: 6 deaths (high rank 3), KDA 2.00 (4.00), 100 CS
    (160), 7000 gold (9000), and vision 40 (20), the one stat above high rank."""
    return {"metadata": {"matchId": mid},
            "info": {"gameCreation": NEWEST, "gameDuration": 1800, "participants": [
                player(ME, 100, "Malzahar", 5, 6, 7, 20000, pos="MIDDLE", win=False, cs=90, gold=7000, vision=40),
                player("sup-" + mid, 100, "Nami", 1, 2, 12, 6000, pos="UTILITY", win=False),
                player("enemy-" + mid, 200, "Ahri", 4, 5, 3, 18000, pos="MIDDLE", win=True),
            ]}}


def add_newest(data):
    me = Path(data) / "players" / "me-na1"
    (me / "matches" / "NA1_new.json").write_text(json.dumps(newest_game()), encoding="utf-8")
    (Path(data) / "timelines" / "NA1_new.json").write_text(json.dumps(timeline(ME)), encoding="utf-8")


def high_rows(n=12):
    return [game_row(game(f"NA1_h{i}", f"h{i}"), f"h{i}") for i in range(n)]


class CardTest(unittest.TestCase):
    def card(self, rows, high=12):
        base = high_rows(high)
        return postgame.card(rows, lambda c, r: base if (c, r) == ("Malzahar", "MIDDLE") else [])

    def test_newest_game_two_worst_one_best_and_a_tip(self):
        older = game_row(game("NA1_m0", ME), ME)
        c = self.card([game_row(newest_game(), ME), older])
        self.assertEqual(c["row"]["match_id"], "NA1_new")
        self.assertTrue(c["result"].startswith("Loss on Malzahar MIDDLE, 5/6/7, 30:00 ("))
        self.assertEqual([l["key"] for l in c["below"]], ["deaths", "kda"])  # -100% and -50%: furthest below
        self.assertEqual(c["above"]["key"], "vision_min")
        self.assertEqual(c["tip"], "Next game: Die at most 4 times (this game: 6). Before you walk into fog, check "
                                   "where the enemy jungler was last seen; if you do not know, wait for a ward.")
        self.assertEqual(c["text"][1], "Furthest below high rank: Deaths per game 6 vs 3 high rank (100% below); "
                                       "KDA 2.0 vs 4.0 high rank (50% below).")
        self.assertEqual(c["text"][2], "Beat high rank: Vision score per minute 1.33 vs 0.67 high rank (100% above).")
        self.assertEqual(c["text"][4], "Compared with 12 high-rank games on the same champion and role.")
        self.assertTrue(all("\n" not in t and "<" not in t for t in c["text"]))  # plain text, one line each

    def test_no_stat_above_and_none_below(self):
        same = game_row(game("NA1_m0", ME), ME)  # the same numbers as every high-rank game
        c = self.card([same])
        self.assertEqual(c["below"], [])
        self.assertIsNone(c["above"])
        self.assertIn("Furthest below high rank: none, every stat was at or above high rank.", c["text"])
        self.assertIn("Beat high rank: no stat this game.", c["text"])
        self.assertEqual(c["tip"], "Next game: the same plan. Every stat was at or above high rank.")

    def test_low_confidence_and_no_baseline(self):
        row = game_row(newest_game(), ME)
        self.assertTrue(self.card([row], high=4)["text"][-1].endswith("Low confidence: fewer than 10."))
        c = postgame.card([row], lambda c, r: [])
        self.assertEqual(c["below"], [])
        self.assertEqual(c["text"][1], "No high-rank games saved yet for Malzahar MIDDLE, so nothing to compare.")
        self.assertIsNone(postgame.card([], lambda c, r: []))

    def test_tip_targets_are_halfway_rounded_toward_high_rank(self):
        line = lambda key, you, high: {"key": key, "label": key, "you": you, "high_rank": high, "gap": -0.3}
        self.assertEqual(postgame.tip(line("cs_min", 5.0, 7.45), 30),
                         "Next game: Farm 6.3 CS a minute: about 63 CS at 10 minutes. Last-hit every wave between "
                         "fights and take the side wave on your way back from a back.")
        self.assertIn("Place 6.5 wards every 10 minutes (20 over a game this long)",
                      postgame.tip(line("wards_placed_10", 3.0, 10.0), 30))
        self.assertIn("Die at most 5 times (this game: 8)", postgame.tip(line("deaths", 8, 3), 30))
        self.assertIn("Be in on 55% of your team's kills", postgame.tip(line("kp", 0.4, 0.69), 30))


@unittest.skipIf(PySide6 is None, "PySide6 not installed")
class WindowCardTest(unittest.TestCase):
    def window(self, newest=True):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from epoch.desktop import make_window
        self.app = QApplication.instance() or QApplication([])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        data = make_data(tmp.name, mine=3, high=12)
        if newest:
            add_newest(data)
        w = make_window(data)
        self.addCleanup(w.close)
        return w

    def test_card_sits_above_the_tabs_with_the_newest_game(self):
        w = self.window()
        self.assertFalse(w.card.isHidden())
        layout = w.centralWidget().layout()
        self.assertIs(layout.itemAt(0).widget(), w.card)
        self.assertIs(layout.itemAt(1).widget(), w.tabs)
        lines = w.card.text().split("\n")
        self.assertTrue(lines[0].startswith("Last game: Loss on Malzahar MIDDLE, 5/6/7"))
        self.assertTrue(lines[1].startswith("Furthest below high rank: Deaths per game 6 vs 3"))
        self.assertTrue(lines[3].startswith("Next game: Die at most 4 times"))

    def test_empty_data_dir_hides_the_card(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from epoch.desktop import make_window
        self.app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as d:
            w = make_window(d)
            self.assertTrue(w.card.isHidden())
            w.close()


@unittest.skipIf(AppTest is None, "streamlit not installed")
class PageCardTest(unittest.TestCase):
    def test_card_is_the_first_thing_under_the_title(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        add_newest(make_data(tmp.name, mine=3, high=12))
        argv = sys.argv
        sys.argv = ["app.py", "--data-dir", tmp.name]
        try:
            at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "epoch" / "app.py"), default_timeout=30)
            at.run()
        finally:
            sys.argv = argv
        self.assertEqual([e.value for e in at.exception], [])
        texts = [t.value for t in at.text]
        self.assertEqual(len(texts), 1)
        self.assertTrue(texts[0].startswith("Last game: Loss on Malzahar MIDDLE, 5/6/7"))
        self.assertIn("Next game: Die at most 4 times (this game: 6).", texts[0])
        self.assertEqual(at.main.children[1].children[0].children[0].value, texts[0])  # the slot right under the title


if __name__ == "__main__":
    unittest.main()
