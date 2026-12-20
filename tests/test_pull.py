"""The incremental pull: only games newer than the newest saved one, their timelines once, in the pull itself,
in the desktop window (on a thread, when it opens and on Load) and behind the page's Load button."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from epoch import players
from epoch.players import file_log, load_player, pulled_line
from epoch.riot_client import RiotError

from test_sample_size import ME, game, make_data, timeline

try:
    import PySide6  # noqa: F401
except ImportError:
    PySide6 = None
try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

ACCOUNT = {"puuid": ME, "gameName": "Tester", "tagLine": "NA1"}
HOUR = 3_600_000
T0 = 1_766_000_000_000  # gameCreation of the first game, milliseconds


def played(mid, hours, remake=False):
    """A game of the player, `hours` after the first one."""
    g = game(mid, ME)
    g["info"]["gameCreation"] = T0 + hours * HOUR
    if remake:
        g["info"]["gameDuration"] = 200
    return g


class FakeRiot:
    """Stands in for RiotClient: one player's games, and every call it gets, in order."""
    def __init__(self, *games):
        self.games = list(games)  # any order; listed newest first, as Riot does
        self.calls = []
        self.fail = set()  # match ids that fail once
        self.hold = None  # a threading.Event: match() waits for it

    def account_by_riot_id(self, name, tag):
        self.calls.append(("account", name, tag))
        return ACCOUNT

    def match_ids(self, puuid, count=20, start=0, start_time=None):
        self.calls.append(("ids", count, start, start_time))
        listed = sorted((g for g in self.games if start_time is None or g["info"]["gameCreation"] // 1000 >= start_time),
                        key=lambda g: -g["info"]["gameCreation"])
        return [g["metadata"]["matchId"] for g in listed][start:start + count]

    def match(self, mid):
        self.calls.append(("match", mid))
        if self.hold:
            self.hold.wait(10)
        if mid in self.fail:
            self.fail.discard(mid)
            raise RiotError(f"Riot API HTTP 503 on {mid}")
        return next(g for g in self.games if g["metadata"]["matchId"] == mid)

    def timeline(self, mid):
        self.calls.append(("timeline", mid))
        return timeline(ME)


class IncrementalPullTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.riot = FakeRiot(played("NA1_1", 0), played("NA1_2", 1), played("NA1_3", 2, remake=True))
        self.log = []

    def pull(self):
        got = load_player("Tester#NA1", self.data, client=self.riot, log=self.log.append)
        calls, self.riot.calls = self.riot.calls, []
        return got, calls

    def saved(self, folder="players/tester-na1/matches"):
        return sorted(p.stem for p in (self.data / folder).glob("*.json"))

    def test_first_pull_saves_the_last_games_and_their_timelines(self):
        got, calls = self.pull()
        self.assertEqual((got["folder"], got["label"], got["new"]), (self.data / "players" / "tester-na1", "Tester#NA1", 3))
        self.assertEqual(calls[:2], [("account", "Tester", "NA1"), ("ids", 20, 0, None)])
        self.assertEqual(self.saved(), ["NA1_1", "NA1_2", "NA1_3"])
        self.assertEqual(self.saved("timelines"), ["NA1_1", "NA1_2"])  # no timeline asked for the remake
        self.assertNotIn(("timeline", "NA1_3"), calls)

    def test_nothing_new_is_one_request_and_no_repeat_calls(self):
        self.pull()
        got, calls = self.pull()
        self.assertEqual(got["new"], 0)
        # one request: the id list since the newest saved game. No account, match or timeline request.
        self.assertEqual(calls, [("ids", 100, 0, (T0 + 2 * HOUR) // 1000)])
        self.assertIn("Tester#NA1: no new games", self.log[-1])
        self.assertIn("0 match and 0 timeline requests", self.log[-1])

    def test_only_the_newer_game_and_its_timeline_are_fetched(self):
        self.pull()
        self.riot.games.append(played("NA1_4", 5))
        got, calls = self.pull()
        self.assertEqual(got["new"], 1)
        self.assertEqual(calls, [("ids", 100, 0, (T0 + 2 * HOUR) // 1000), ("match", "NA1_4"), ("timeline", "NA1_4")])
        self.assertEqual(self.saved(), ["NA1_1", "NA1_2", "NA1_3", "NA1_4"])
        self.assertIn("NA1_4", self.saved("timelines"))
        _, calls = self.pull()  # and the next pull starts from the new game
        self.assertEqual(calls, [("ids", 100, 0, (T0 + 5 * HOUR) // 1000)])

    def test_a_timeline_already_saved_is_not_asked_for_again(self):
        self.pull()
        self.riot.games.append(played("NA1_4", 5))
        (self.data / "timelines" / "NA1_4.json").write_text(json.dumps(timeline(ME)), encoding="utf-8")
        _, calls = self.pull()
        self.assertEqual(calls[1:], [("match", "NA1_4")])

    def test_a_pull_that_stops_half_way_is_continued_by_the_next(self):
        self.pull()
        self.riot.games += [played("NA1_4", 5), played("NA1_5", 6)]
        self.riot.fail.add("NA1_5")
        with self.assertRaises(RiotError):
            self.pull()
        self.assertEqual(self.saved()[-1], "NA1_4")  # oldest first: the older new game is saved, the newer is not
        self.riot.calls = []
        got, calls = self.pull()
        self.assertEqual(got["new"], 1)
        self.assertEqual(calls, [("ids", 100, 0, (T0 + 5 * HOUR) // 1000), ("match", "NA1_5"), ("timeline", "NA1_5")])

    def test_more_new_games_than_one_page(self):
        self.pull()
        self.riot.games += [played(f"NA1_{i}", i) for i in (4, 5, 6)]
        with mock.patch.object(players, "PAGE", 2):
            got, calls = self.pull()
        self.assertEqual(got["new"], 3)
        since = (T0 + 2 * HOUR) // 1000
        # 4 listed (the newest saved one is listed again): two full pages, so a third is asked for and is empty
        self.assertEqual([c for c in calls if c[0] == "ids"], [("ids", 2, 0, since), ("ids", 2, 2, since), ("ids", 2, 4, since)])
        self.assertEqual([c[1] for c in calls if c[0] == "match"], ["NA1_4", "NA1_5", "NA1_6"])  # oldest first

    def test_status_line_and_log_file(self):
        self.assertEqual(pulled_line("KONNOR#1983", 2), "KONNOR#1983: 2 new games pulled")
        self.assertEqual(pulled_line("KONNOR#1983", 1), "KONNOR#1983: 1 new game pulled")
        self.assertEqual(pulled_line("KONNOR#1983", 0), "KONNOR#1983: no new games")
        log = file_log(self.data / "pull.log")
        log("first")
        log("second")
        lines = (self.data / "pull.log").read_text(encoding="utf-8").splitlines()
        self.assertEqual([line[20:] for line in lines], ["first", "second"])  # after 'YYYY-MM-DD HH:MM:SS '


def tester_data(folder):
    """make_data, with the player saved as Tester#NA1 and his 3 games given real times."""
    data = make_data(folder, mine=3, high=12)
    me = data / "players" / "tester-na1"
    (data / "players" / "me-na1").rename(me)
    (me / "account.json").write_text(json.dumps(ACCOUNT), encoding="utf-8")
    for i in range(3):
        (me / "matches" / f"NA1_m{i}.json").write_text(json.dumps(played(f"NA1_m{i}", i)), encoding="utf-8")
    return data


@unittest.skipIf(PySide6 is None, "PySide6 not installed")
class WindowPullTest(unittest.TestCase):
    def setUp(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = tester_data(tmp.name)
        self.riot = FakeRiot(played("NA1_m2", 2), played("NA1_new", 9))

    def window(self, **kw):
        from epoch.desktop import make_window
        w = make_window(self.data, client=self.riot, **kw)
        self.addCleanup(w.close)
        return w

    def wait(self, w):
        end = time.monotonic() + 10
        while w.busy and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertFalse(w.busy)

    def test_opening_pulls_the_new_game_on_a_thread_and_draws_again(self):
        self.riot.hold = threading.Event()
        w = self.window(pull_on_open=True)
        # the window is there with what is saved while the pull is still waiting on Riot
        self.assertTrue(w.busy)
        self.assertEqual(w.status.text(), "Checking Riot for new games of Tester#NA1")
        self.assertEqual(w.champ.currentText(), "Malzahar (3 games)")
        self.assertFalse(w.chart.isHidden())
        self.assertTrue(w.pulled.isHidden())
        self.riot.hold.set()
        self.wait(w)
        self.assertEqual(w.pulled.text(), "Tester#NA1: 1 new game pulled")
        self.assertFalse(w.pulled.isHidden())
        self.assertEqual(w.champ.currentText(), "Malzahar (4 games)")
        self.assertEqual(w.match_table.rowCount(), 4)
        self.assertEqual(w.status.text(), "")
        self.assertEqual(self.riot.calls, [("ids", 100, 0, (T0 + 2 * HOUR) // 1000), ("match", "NA1_new"),
                                           ("timeline", "NA1_new")])
        self.assertTrue((self.data / "timelines" / "NA1_new.json").exists())
        log = (self.data / "pull.log").read_text(encoding="utf-8")
        self.assertIn("Tester#NA1: 1 new game pulled", log)

    def test_opening_with_nothing_new_is_one_request_and_says_so(self):
        self.riot.games.pop()
        w = self.window(pull_on_open=True)
        self.wait(w)
        self.assertEqual(w.pulled.text(), "Tester#NA1: no new games")
        self.assertEqual(w.champ.currentText(), "Malzahar (3 games)")
        self.assertEqual(self.riot.calls, [("ids", 100, 0, (T0 + 2 * HOUR) // 1000)])

    def test_load_button_pulls_only_new_games(self):
        w = self.window()  # a test window does not pull on its own
        self.assertEqual(self.riot.calls, [])
        self.assertFalse(w.busy)
        w.riot_id.setText("tester#na1")
        w.load_btn.click()
        self.wait(w)
        self.assertEqual(w.pulled.text(), "Tester#NA1: 1 new game pulled")
        self.assertEqual(w.champ.currentText(), "Malzahar (4 games)")
        self.assertEqual([c[0] for c in self.riot.calls], ["ids", "match", "timeline"])

    def test_a_failed_pull_leaves_the_saved_view_and_says_why(self):
        self.riot.fail.add("NA1_new")
        w = self.window(pull_on_open=True)
        self.wait(w)
        self.assertEqual(w.status.text(), "Riot API HTTP 503 on NA1_new")
        self.assertEqual(w.champ.currentText(), "Malzahar (3 games)")
        self.assertFalse(w.chart.isHidden())


@unittest.skipIf(AppTest is None, "streamlit not installed")
class PagePullTest(unittest.TestCase):
    def test_load_button_pulls_only_new_games(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        tester_data(tmp.name)
        riot = FakeRiot(played("NA1_m2", 2), played("NA1_new", 9))
        argv = sys.argv
        sys.argv = ["app.py", "--data-dir", tmp.name]
        try:
            with mock.patch.object(players, "RiotClient", lambda **kw: riot):
                at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "epoch" / "app.py"), default_timeout=30).run()
                self.assertEqual(riot.calls, [])  # the page asks Riot only on Load
                at.text_input[0].set_value("Tester#NA1")
                load = next(b for b in at.button if b.label == "Load games")
                load.click().run()
                self.assertEqual([e.value for e in at.exception], [])
                self.assertIn("Tester#NA1: 1 new game pulled", [c.value for c in at.caption])
                self.assertTrue(any(c.value.startswith("Tester#NA1: last 4 games") for c in at.caption))  # drawn again
                self.assertEqual(riot.calls, [("ids", 100, 0, (T0 + 2 * HOUR) // 1000), ("match", "NA1_new"),
                                              ("timeline", "NA1_new")])
                riot.calls.clear()
                next(b for b in at.button if b.label == "Load games").click().run()
                self.assertIn("Tester#NA1: no new games", [c.value for c in at.caption])
                self.assertEqual(riot.calls, [("ids", 100, 0, (T0 + 9 * HOUR) // 1000)])
        finally:
            sys.argv = argv


if __name__ == "__main__":
    unittest.main()
