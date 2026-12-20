import unittest

from epoch.compare import average, biggest_gaps, compare, gap_sentence, main_role
from epoch.summary import is_remake


def row(champion="Malzahar", role="MIDDLE", win=True, k=5, d=5, a=5, cs_min=7.0, gold_min=400.0,
        vision_min=1.0, dmg_share=0.25, kp=0.5, remake=False):
    return dict(champion=champion, role=role, win=win, k=k, d=d, a=a, cs_min=cs_min, gold_min=gold_min,
                vision_min=vision_min, dmg_share=dmg_share, kp=kp, remake=remake)


class AverageTest(unittest.TestCase):
    def test_average_and_remakes_left_out(self):
        rows = [row(k=10, d=2, a=6, win=True, cs_min=8), row(k=2, d=6, a=2, win=False, cs_min=6),
                row(k=0, d=9, a=0, win=False, cs_min=0, remake=True)]
        avg = average(rows)
        self.assertEqual(avg["games"], 2)
        self.assertAlmostEqual(avg["kda"], 20 / 8)   # (10+6+2+2)/(2+6), remake not counted
        self.assertAlmostEqual(avg["deaths"], 4.0)
        self.assertAlmostEqual(avg["cs_min"], 7.0)
        self.assertAlmostEqual(avg["win_rate"], 0.5)
        self.assertIsNone(average([row(remake=True)]))

    def test_main_role(self):
        rows = [row(role="MIDDLE"), row(role="MIDDLE"), row(role="UTILITY"), row(role="UTILITY", remake=True),
                row(role="UTILITY", remake=True)]
        self.assertEqual(main_role(rows, "Malzahar"), "MIDDLE")
        self.assertIsNone(main_role(rows, "Nami"))

    def test_is_remake(self):
        m = lambda secs, early=False: {"info": {"gameDuration": secs, "participants": [{"gameEndedInEarlySurrender": early}]}}
        self.assertTrue(is_remake(m(66)))
        self.assertTrue(is_remake(m(400, early=True)))
        self.assertFalse(is_remake(m(1800)))


class GapTest(unittest.TestCase):
    def setUp(self):
        base = dict(games=30, kda=3.0, deaths=4.0, cs_min=8.0, gold_min=420.0, vision_min=1.0, dmg_share=0.30,
                    kp=0.60, win_rate=0.5)
        mine = dict(base, kda=2.4, deaths=6.0, cs_min=6.0, gold_min=420.0, vision_min=1.5, dmg_share=0.27)
        self.lines = {l["key"]: l for l in compare(mine, base)}
        self.gaps = biggest_gaps(list(self.lines.values()))

    def test_gap_signs(self):
        self.assertAlmostEqual(self.lines["kda"]["gap"], -0.2)      # 2.4 vs 3.0
        self.assertAlmostEqual(self.lines["deaths"]["gap"], -0.5)   # 6 deaths vs 4: fewer is better
        self.assertAlmostEqual(self.lines["cs_min"]["gap"], -0.25)
        self.assertAlmostEqual(self.lines["vision_min"]["gap"], 0.5)  # above them
        self.assertAlmostEqual(self.lines["gold_min"]["gap"], 0.0)

    def test_biggest_three_below_only(self):
        # CS is a laner's key stat and counts double: -25% ties deaths -50% and is listed first; dmg_share -10% is 4th
        self.assertEqual([g["key"] for g in self.gaps], ["cs_min", "deaths", "kda"])

    def test_fewer_than_three_when_mostly_above(self):
        lines = compare(dict(kda=4, deaths=3, cs_min=9, gold_min=500, vision_min=2, dmg_share=0.3, kp=0.5, win_rate=0.6),
                        dict(kda=3, deaths=4, cs_min=8, gold_min=420, vision_min=1, dmg_share=0.3, kp=0.6, win_rate=0.5))
        self.assertEqual([g["key"] for g in biggest_gaps(lines)], ["kp"])

    def test_zero_baseline(self):
        lines = {l["key"]: l for l in compare(dict(kda=1, deaths=1, cs_min=0, gold_min=1, vision_min=1, dmg_share=0, kp=0, win_rate=0),
                                              dict(kda=1, deaths=0, cs_min=0, gold_min=1, vision_min=1, dmg_share=0, kp=0, win_rate=0))}
        self.assertEqual(lines["deaths"]["gap"], -1.0)
        self.assertEqual(lines["cs_min"]["gap"], 0.0)

    def test_sentence(self):
        s = gap_sentence(self.lines["deaths"], "Malzahar")
        self.assertEqual(s, "Deaths per game: You die 6.0 times a game; high-rank Malzahar players die 4.0 times. That is 50% worse.")


class BaselineRowsTest(unittest.TestCase):
    def test_only_target_champion_in_target_role(self):
        from epoch.baseline import baseline_rows

        def part(puuid, team, champ, pos):
            return {"puuid": puuid, "teamId": team, "championName": champ, "teamPosition": pos, "win": team == 100,
                    "kills": 2, "deaths": 2, "assists": 2, "totalDamageDealtToChampions": 100, "totalMinionsKilled": 100,
                    "neutralMinionsKilled": 0, "goldEarned": 9000, "visionScore": 30}
        match = {"metadata": {"matchId": "NA1_7"}, "info": {"gameDuration": 1800, "participants": [
            part("a", 100, "Malzahar", "MIDDLE"), part("b", 200, "Malzahar", "UTILITY"),
            part("c", 200, "Ahri", ""), part("d", 100, "Nami", "UTILITY")]}}
        rows = baseline_rows(match, {"Malzahar": "MIDDLE", "Nami": "UTILITY"})
        self.assertEqual([(r["champion"], r["role"]) for r in rows], [("Malzahar", "MIDDLE"), ("Nami", "UTILITY")])
        match["info"]["gameDuration"] = 120  # remake
        self.assertEqual(baseline_rows(match, {"Malzahar": "MIDDLE"}), [])


if __name__ == "__main__":
    unittest.main()
