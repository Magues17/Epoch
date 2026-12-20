import json
import tempfile
import unittest
from pathlib import Path

from epoch import baseline
from epoch.baseline import cached_rows, collect, load_baseline
from epoch.riot_client import RiotError

from test_summary import player


def game(mid, mid_puuid, mid_champ="Malzahar"):
    return {"metadata": {"matchId": mid},
            "info": {"gameCreation": 1, "gameDuration": 1800, "participants": [
                player(mid_puuid, 100, mid_champ, 5, 3, 7, 20000, pos="MIDDLE"),
                player("sup-" + mid, 100, "Nami", 1, 2, 12, 6000, pos="UTILITY"),
                player("enemy-" + mid, 200, "Ahri", 4, 5, 3, 18000, pos="MIDDLE"),
            ]}}


class Platform:
    def __init__(self, puuids):
        self.puuids = puuids

    def get(self, path):
        entries = [{"puuid": p, "leaguePoints": 1000 - i} for i, p in enumerate(self.puuids)]
        return {"entries": entries if "challenger" in path else []}


class Regional:
    """history: {puuid: [match ids, newest first]}; games: {match id: match}."""
    def __init__(self, history, games):
        self.history, self.games, self.asked, self.id_calls = history, games, [], []

    def match_ids(self, puuid, count=20, start=0, queue=None):
        self.id_calls.append((puuid, count, queue))
        return self.history.get(puuid, [])[:count]

    def match(self, mid):
        self.asked.append(mid)
        if mid not in self.games:
            raise RiotError(f"Not found: {mid}")
        return self.games[mid]


TARGETS = {"Malzahar": "MIDDLE"}


class CollectTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def collect(self, regional, puuids=("main", "other"), targets=TARGETS, **kw):
        return collect(targets, self.dir, platform=Platform(list(puuids)), regional=regional, log=lambda m: None, **kw)

    def test_default_is_50_games_per_champion(self):
        self.assertEqual(baseline.PER_CHAMP, 50)
        self.assertEqual(collect.__defaults__[0], 50)

    def test_stops_at_the_count_asked_for_and_never_asks_twice(self):
        games = {f"NA1_{i}": game(f"NA1_{i}", f"p{i}") for i in range(8)}
        reg = Regional({"main": list(games)}, games)
        self.assertEqual(self.collect(reg, per_champ=3), {"Malzahar": 3})
        self.assertEqual(reg.asked, ["NA1_0", "NA1_1", "NA1_2"])
        self.assertEqual(len(load_baseline(self.dir, TARGETS)["Malzahar"]), 3)
        again = Regional({"main": list(games)}, games)
        self.assertEqual(self.collect(again, per_champ=5), {"Malzahar": 5})
        self.assertEqual(again.asked, ["NA1_3", "NA1_4"])  # the three already looked at are not asked for again

    def test_every_fetched_match_is_cached_so_a_later_champion_needs_no_request(self):
        games = {f"NA1_{i}": game(f"NA1_{i}", f"p{i}") for i in range(4)}
        self.collect(Regional({"main": list(games)}, games), per_champ=4)
        self.assertEqual(len(cached_rows(self.dir)), 12)  # 3 players x 4 matches
        later = Regional({}, {})
        self.assertEqual(self.collect(later, targets={"Ahri": "MIDDLE"}, per_champ=4), {"Ahri": 4})
        self.assertEqual((later.asked, later.id_calls), ([], []))
        rows = load_baseline(self.dir, {"Ahri": "MIDDLE", "Malzahar": "MIDDLE"})
        self.assertEqual((len(rows["Ahri"]), len(rows["Malzahar"])), (4, 4))  # raw file and cache: a game counts once

    def test_a_cut_cache_line_is_skipped(self):
        (self.dir / "rows.jsonl").write_text('{"match_id": "NA1_1", "rows": [{"champion": "Ahri"}]}\n{"match_id": "NA1_2", "ro', encoding="utf-8")
        self.assertEqual(cached_rows(self.dir), [{"champion": "Ahri"}])

    def test_follows_a_high_rank_player_seen_on_the_champion_but_caps_one_player(self):
        # "main" plays Malzahar every game; the walk looks at 2 games a player, the follow looks further back.
        games = {f"NA1_{i}": game(f"NA1_{i}", "main") for i in range(30)}
        reg = Regional({"main": list(games)}, games)
        counts = self.collect(reg, per_champ=50, games_per_player=2)
        self.assertEqual(counts, {"Malzahar": baseline.MAX_PER_PLAYER})  # 10 of the 30, not all of one player's games
        self.assertIn(("main", baseline.FOLLOW_GAMES, baseline.RANKED_SOLO), reg.id_calls)

    def test_one_player_counts_for_at_most_10_games_however_they_were_found(self):
        # "main" is in 14 games found on the walk (not by following): only the newest 10 count.
        games = {f"NA1_{i}": game(f"NA1_{i}", "main") for i in range(14)}
        for i, g in enumerate(games.values()):
            g["info"]["gameCreation"] = 100 - i
        reg = Regional({"other": list(games)}, games)
        self.assertEqual(self.collect(reg, puuids=("other",), per_champ=50), {"Malzahar": 10})
        self.assertEqual(len(reg.asked), 14)
        rows = load_baseline(self.dir, TARGETS)["Malzahar"]
        self.assertEqual(sorted(r["match_id"] for r in rows), sorted(f"NA1_{i}" for i in range(10)))
        (self.dir / "rows.jsonl").unlink()  # the same cap on the raw matches alone
        self.assertEqual(len(load_baseline(self.dir, TARGETS)["Malzahar"]), 10)

    def test_does_not_follow_a_player_who_is_not_on_the_ladder(self):
        games = {f"NA1_{i}": game(f"NA1_{i}", "visitor") for i in range(3)}
        reg = Regional({"main": ["NA1_0"], "visitor": list(games)}, games)
        self.assertEqual(self.collect(reg, puuids=("main",), per_champ=50), {"Malzahar": 1})
        self.assertEqual([c[0] for c in reg.id_calls], ["main"])

    def test_stops_following_after_a_run_of_games_without_the_champion(self):
        games = {"NA1_0": game("NA1_0", "main")}
        games.update({f"NA1_{i}": game(f"NA1_{i}", "main", mid_champ="Lux") for i in range(1, 40)})
        reg = Regional({"main": list(games)}, games)
        self.collect(reg, puuids=("main",), per_champ=50, games_per_player=1)
        self.assertEqual(len(reg.asked), 1 + baseline.MISS_STREAK)

    def test_time_limit(self):
        games = {f"NA1_{i}": game(f"NA1_{i}", f"p{i}") for i in range(8)}
        ticks = iter(range(0, 10_000, 30))  # every look at the clock is 30 seconds later
        reg = Regional({"main": list(games)}, games)
        self.collect(reg, per_champ=50, max_minutes=2, clock=lambda: next(ticks))
        self.assertLess(len(reg.asked), 8)


class CliTest(unittest.TestCase):
    def test_per_champ_defaults_to_50_and_can_be_set(self):
        import epoch.__main__ as cli
        seen = {}
        orig = cli.baseline
        cli.baseline = lambda args: seen.update(per_champ=args.per_champ, champion=args.champion) or 0
        try:
            cli.main(["baseline"])
            self.assertEqual(seen, {"per_champ": 50, "champion": None})
            cli.main(["baseline", "--per-champ", "80", "--champion", "Malzahar"])
            self.assertEqual(seen, {"per_champ": 80, "champion": "Malzahar"})
        finally:
            cli.baseline = orig


if __name__ == "__main__":
    unittest.main()
