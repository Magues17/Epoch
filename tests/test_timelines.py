import json
import tempfile
import unittest
from pathlib import Path

from epoch.riot_client import RiotError
from epoch.timelines import METRICS, average_curve, cs_by_minute, curves_for, fetch_timelines, gap_sentence, stat_by_minute


def frame(ts, per_pid):
    """per_pid: {participant id: (lane minions, jungle monsters)}"""
    return {"timestamp": ts, "participantFrames": {
        str(pid): {"participantId": pid, "minionsKilled": m, "jungleMinionsKilled": j} for pid, (m, j) in per_pid.items()}}


def fake_timeline(mid="NA1_1"):
    # Two players; "me" is participant 2. Frames every minute (a few ms late, as Riot sends them),
    # then the end-of-game frame 34 seconds into minute 3.
    return {
        "metadata": {"matchId": mid, "participants": ["other", "me"]},
        "info": {"participants": [{"participantId": 1, "puuid": "other"}, {"participantId": 2, "puuid": "me"}],
                 "frames": [
                     frame(0, {1: (0, 0), 2: (0, 0)}),
                     frame(60_021, {1: (0, 0), 2: (0, 0)}),
                     frame(120_040, {1: (4, 0), 2: (6, 1)}),
                     frame(180_052, {1: (10, 4), 2: (14, 3)}),
                     frame(214_000, {1: (12, 4), 2: (17, 3)}),
                 ]},
    }


class CsByMinuteTest(unittest.TestCase):
    def test_minions_plus_jungle_each_minute(self):
        self.assertEqual(cs_by_minute(fake_timeline(), "me"), [0, 0, 7, 17])
        self.assertEqual(cs_by_minute(fake_timeline(), "other"), [0, 0, 4, 14])

    def test_end_of_game_frame_left_out(self):
        self.assertEqual(len(cs_by_minute(fake_timeline(), "me")), 4)  # minutes 0..3, not the 3:34 frame

    def test_end_frame_on_a_whole_minute_is_kept(self):
        tl = fake_timeline()
        tl["info"]["frames"][-1]["timestamp"] = 239_000  # a second short of minute 4: counts as minute 4
        self.assertEqual(cs_by_minute(tl, "me"), [0, 0, 7, 17, 20])

    def test_puuid_from_metadata_when_info_has_none(self):
        tl = fake_timeline()
        del tl["info"]["participants"]
        self.assertEqual(cs_by_minute(tl, "me"), [0, 0, 7, 17])

    def test_player_not_in_game(self):
        self.assertEqual(cs_by_minute(fake_timeline(), "nobody"), [])


def rich_timeline():
    """fake_timeline with gold, XP and ward events for "me" (participant 2)."""
    tl = fake_timeline()
    gold = [500, 700, 1100, 1500, 1700]
    xp = [0, 120, 400, 800, 950]
    for f, g, x in zip(tl["info"]["frames"], gold, xp):
        f["participantFrames"]["2"].update(totalGold=g, xp=x)
        f["participantFrames"]["1"].update(totalGold=g - 100, xp=x // 2)
    events = [
        {"type": "WARD_PLACED", "creatorId": 2, "timestamp": 45_000, "wardType": "YELLOW_TRINKET"},
        {"type": "WARD_PLACED", "creatorId": 2, "timestamp": 50_000, "wardType": "UNDEFINED"},  # a trap: not a ward
        {"type": "WARD_PLACED", "creatorId": 1, "timestamp": 70_000, "wardType": "SIGHT_WARD"},  # someone else's
        {"type": "WARD_KILL", "killerId": 2, "timestamp": 100_000, "wardType": "SIGHT_WARD"},
        {"type": "WARD_PLACED", "creatorId": 2, "timestamp": 150_000, "wardType": "CONTROL_WARD"},
        {"type": "WARD_PLACED", "creatorId": 2, "timestamp": 200_000, "wardType": "SIGHT_WARD"},  # after minute 3
    ]
    frames = tl["info"]["frames"]
    for e in events:  # each event in the frame after it, as Riot sends them
        frames[min(e["timestamp"] // 60_000 + 1, len(frames) - 1)].setdefault("events", []).append(e)
    return tl


class OtherMetricsTest(unittest.TestCase):
    def test_gold_and_xp_each_minute(self):
        self.assertEqual(stat_by_minute(rich_timeline(), "me", "gold"), [500, 700, 1100, 1500])
        self.assertEqual(stat_by_minute(rich_timeline(), "me", "xp"), [0, 120, 400, 800])
        self.assertEqual(stat_by_minute(rich_timeline(), "other", "xp"), [0, 60, 200, 400])

    def test_vision_counts_wards_placed_and_cleared_so_far(self):
        # minute 1: the trinket (the trap is left out); minute 2: + the ward cleared; minute 3: + the control ward
        self.assertEqual(stat_by_minute(rich_timeline(), "me", "vision"), [0, 1, 2, 3])
        self.assertEqual(stat_by_minute(rich_timeline(), "other", "vision"), [0, 0, 1, 1])

    def test_cs_unchanged(self):
        self.assertEqual(stat_by_minute(rich_timeline(), "me"), cs_by_minute(rich_timeline(), "me"))

    def test_unknown_metric(self):
        with self.assertRaises(ValueError):
            stat_by_minute(rich_timeline(), "me", "damage")

    def test_curves_for_a_metric(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "NA1_1.json").write_text(json.dumps(rich_timeline()), encoding="utf-8")
            rows = [{"match_id": "NA1_1", "puuid": "me"}]
            self.assertEqual(curves_for(rows, d, "gold"), [[500, 700, 1100, 1500]])
            self.assertEqual(curves_for(rows, d, "vision"), [[0, 1, 2, 3]])

    def test_selector_views(self):
        self.assertEqual([m["name"] for m in METRICS.values()], ["CS", "Gold", "XP", "Vision"])

    def test_sentence_in_the_metric_unit(self):
        high = [m * 100.0 for m in range(31)]
        mine = [m * 50.0 for m in range(31)]  # gap = 50 * m gold
        self.assertEqual(gap_sentence(mine, high, metric="gold"),
                         "You first fall more than 500 gold behind at minute 11; you are 500 behind at 10, "
                         "750 behind at 15 and 1000 behind at 20 minutes.")
        self.assertTrue(gap_sentence(mine, high, metric="xp").startswith("You first fall more than 500 XP behind"))
        self.assertTrue(gap_sentence([0] * 31, [m / 2 for m in range(31)], metric="vision")
                        .startswith("You first fall more than 3 wards behind at minute 7"))


class CurveTest(unittest.TestCase):
    def test_average_only_over_games_that_lasted(self):
        self.assertEqual(average_curve([[0, 10, 20], [0, 6]], last=3), [0, 8, 20, None])

    def test_curves_for_saved_timelines(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "NA1_1.json").write_text(json.dumps(fake_timeline()), encoding="utf-8")
            rows = [{"match_id": "NA1_1", "puuid": "me"}, {"match_id": "NA1_2", "puuid": "me"}]  # NA1_2 not saved
            self.assertEqual(curves_for(rows, d), [[0, 0, 7, 17]])

    def test_sentence(self):
        high = [m * 8.0 for m in range(31)]
        mine = [m * 7.0 for m in range(31)]  # gap = m CS
        self.assertEqual(gap_sentence(mine, high),
                         "You first fall more than 10 CS behind at minute 11; you are 10 behind at 10, "
                         "15 behind at 15 and 20 behind at 20 minutes.")
        self.assertEqual(gap_sentence(high, mine),
                         "You never fall more than 10 CS behind through minute 30; you are 10 ahead at 10, "
                         "15 ahead at 15 and 20 ahead at 20 minutes.")
        short = mine[:16] + [None] * 15
        self.assertIn("no data at 20", gap_sentence(short, high))


class FetchTest(unittest.TestCase):
    def test_skips_saved_and_missing(self):
        class Client:
            asked = []
            def timeline(self, mid):
                self.asked.append(mid)
                if mid == "NA1_404":
                    raise RiotError(f"Not found: /lol/match/v5/matches/{mid}/timeline")
                return fake_timeline(mid)
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "NA1_1.json").write_text("{}", encoding="utf-8")
            c = Client()
            n = fetch_timelines(["NA1_1", "NA1_2", "NA1_2", "NA1_404"], d, c, log=lambda m: None)
            self.assertEqual((n, c.asked), (1, ["NA1_2", "NA1_404"]))
            self.assertTrue((Path(d) / "NA1_2.json").exists())
            self.assertFalse((Path(d) / "NA1_404.json").exists())


if __name__ == "__main__":
    unittest.main()
