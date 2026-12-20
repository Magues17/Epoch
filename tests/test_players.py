import json
import tempfile
import unittest
from pathlib import Path

from epoch.players import list_players, load_player, parse_riot_id, player_slug
from epoch.summary import load_saved, summarize
from test_summary import match, player


class ParseRiotIdTest(unittest.TestCase):
    def test_good(self):
        self.assertEqual(parse_riot_id("KONNOR#1983"), ("KONNOR", "1983"))
        self.assertEqual(parse_riot_id("  Big Son #NA1 "), ("Big Son", "NA1"))
        self.assertEqual(parse_riot_id("Zoë#EUW"), ("Zoë", "EUW"))

    def test_bad(self):
        for bad in ["KONNOR", "#1983", "KONNOR#", "ab#NA1", "x" * 17 + "#NA1", "KONNOR#19", "KONNOR#123456",
                    "KONNOR#1-83", "KON#NOR#NA1", "KONNOR#../..", "", None]:
            with self.assertRaises(ValueError, msg=bad):
                parse_riot_id(bad)

    def test_slug_is_a_safe_folder_name(self):
        self.assertEqual(player_slug("KONNOR", "1983"), "konnor-1983")
        self.assertEqual(player_slug("Big Son", "NA1"), "big_son-na1")
        self.assertNotIn("..", player_slug("..\\..", "NA1"))
        self.assertNotIn("/", player_slug("a/b", "NA1"))


class FakeClient:
    """Stands in for RiotClient: two players, the second has a remake among his games."""
    def __init__(self):
        son = [match(f"NA1_{i}", i, player("son", 100, "Lux", 3, 2, 8, 15000, pos="UTILITY"), mate_dmg=15000)
               for i in (11, 12)]
        remake = match("NA1_13", 13, player("son", 100, "Garen", 0, 0, 0, 10, pos="TOP"), mate_dmg=10)
        remake["info"]["gameDuration"] = 200
        self.accounts = {("Big Son", "NA1"): {"puuid": "son", "gameName": "Big Son", "tagLine": "NA1"},
                         ("KONNOR", "1983"): {"puuid": "me", "gameName": "Konnor", "tagLine": "1983"}}
        mine = [match("NA1_1", 1, player("me", 100, "Kaisa", 10, 2, 6, 30000), mate_dmg=10000)]
        self.games = {"son": son + [remake], "me": mine}
        self.calls = []

    def account_by_riot_id(self, name, tag):
        return self.accounts[(name, tag)]

    def match_ids(self, puuid, count=20, start=0, start_time=None):
        self.calls.append(("ids", puuid, count))
        return [m["metadata"]["matchId"] for m in self.games[puuid]][start:start + count]

    def timeline(self, mid):
        self.calls.append(("timeline", mid))
        return {"info": {"frames": []}}

    def match(self, mid):
        self.calls.append(("match", mid))
        return next(m for ms in self.games.values() for m in ms if m["metadata"]["matchId"] == mid)


class LoadPlayerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)
        self.client = FakeClient()

    def tearDown(self):
        self.tmp.cleanup()

    def test_saves_last_20_into_own_folder_and_skips_saved(self):
        folder = load_player("Big Son#NA1", self.data, client=self.client, log=lambda m: None)["folder"]
        self.assertEqual(folder, self.data / "players" / "big_son-na1")
        self.assertIn(("ids", "son", 20), self.client.calls)
        self.assertEqual(sorted(p.name for p in (folder / "matches").glob("*.json")),
                         ["NA1_11.json", "NA1_12.json", "NA1_13.json"])
        self.client.calls.clear()
        load_player("Big Son#NA1", self.data, client=self.client, log=lambda m: None)
        self.assertEqual([c for c in self.client.calls if c[0] == "match"], [])  # nothing fetched twice

    def test_remakes_left_out_for_the_loaded_player(self):
        folder = load_player("Big Son#NA1", self.data, client=self.client, log=lambda m: None)["folder"]
        account, matches = load_saved(folder)
        rows, avgs = summarize(matches, account["puuid"])
        self.assertEqual([r["match_id"] for r in rows], ["NA1_12", "NA1_11"])
        self.assertEqual([c["champion"] for c in avgs], ["Lux"])

    def test_list_players_switches_between_loaded_and_skips_duplicate_root(self):
        self.assertEqual(list_players(self.data), [])
        (self.data / "account.json").write_text(json.dumps(self.client.accounts[("KONNOR", "1983")]), encoding="utf-8")
        load_player("Big Son#NA1", self.data, client=self.client, log=lambda m: None)
        self.assertEqual([p["label"] for p in list_players(self.data)], ["Big Son#NA1", "Konnor#1983"])
        load_player("KONNOR#1983", self.data, client=self.client, log=lambda m: None)
        players = list_players(self.data)
        self.assertEqual([p["label"] for p in players], ["Big Son#NA1", "Konnor#1983"])
        self.assertEqual(players[1]["dir"], self.data / "players" / "konnor-1983")


if __name__ == "__main__":
    unittest.main()
