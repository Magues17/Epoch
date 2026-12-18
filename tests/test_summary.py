import unittest

from epoch.summary import format_summary, summarize


def player(puuid, team, champ, k, d, a, dmg, pos="BOTTOM", win=True, cs=150, jungle=10, gold=9000, vision=20):
    return {"puuid": puuid, "teamId": team, "championName": champ, "teamPosition": pos, "win": win,
            "kills": k, "deaths": d, "assists": a, "totalDamageDealtToChampions": dmg,
            "totalMinionsKilled": cs, "neutralMinionsKilled": jungle, "goldEarned": gold, "visionScore": vision}


def match(mid, created, me, mate_dmg, enemy_dmg=99999):
    # 30-minute game; one teammate and one enemy beside "me"
    return {"metadata": {"matchId": mid},
            "info": {"gameCreation": created, "gameDuration": 1800, "participants": [
                me,
                player("mate", me["teamId"], "Thresh", 1, 2, 10, mate_dmg, pos="UTILITY"),
                player("enemy", 200 if me["teamId"] == 100 else 100, "Ezreal", 5, 5, 5, enemy_dmg),
            ]}}


FIXTURE = [
    match("NA1_1", 1, player("me", 100, "Kaisa", 10, 2, 6, 30000, cs=200, jungle=10, gold=13500, vision=24), mate_dmg=10000),
    match("NA1_2", 2, player("me", 200, "Kaisa", 2, 4, 3, 10000, win=False, cs=170, jungle=10, gold=9000, vision=18), mate_dmg=10000),
    match("NA1_3", 3, player("me", 100, "Jinx", 4, 0, 4, 20000, cs=240, jungle=0, gold=12000, vision=12), mate_dmg=20000),
    match("NA1_9", 9, player("someone-else", 100, "Lux", 0, 0, 0, 1), mate_dmg=1),
]


class SummaryTest(unittest.TestCase):
    def setUp(self):
        self.rows, self.avgs = summarize(FIXTURE, "me")

    def test_per_game(self):
        self.assertEqual([r["match_id"] for r in self.rows], ["NA1_3", "NA1_2", "NA1_1"])  # newest first, foreign game skipped
        g1 = self.rows[2]
        self.assertEqual((g1["champion"], g1["role"], g1["win"]), ("Kaisa", "BOTTOM", True))
        self.assertAlmostEqual(g1["kda"], 8.0)            # (10+6)/2
        self.assertAlmostEqual(g1["cs_min"], 7.0)         # 210 cs / 30 min
        self.assertAlmostEqual(g1["gold_min"], 450.0)     # 13500 / 30
        self.assertEqual(g1["vision"], 24)
        self.assertAlmostEqual(g1["dmg_share"], 0.75)     # 30000 / (30000+10000), enemy not counted
        self.assertAlmostEqual(self.rows[0]["kda"], 8.0)  # 0 deaths counts as 1

    def test_per_champion_averages(self):
        kaisa, jinx = self.avgs
        self.assertEqual((kaisa["champion"], kaisa["games"], kaisa["win_rate"]), ("Kaisa", 2, 0.5))
        self.assertAlmostEqual(kaisa["kda"], 21 / 6)        # (12+9)/(2+4)
        self.assertAlmostEqual(kaisa["cs_min"], 6.5)        # (7 + 6) / 2
        self.assertAlmostEqual(kaisa["gold_min"], 375.0)    # (450 + 300) / 2
        self.assertAlmostEqual(kaisa["vision"], 21.0)
        self.assertAlmostEqual(kaisa["dmg_share"], 0.625)   # (0.75 + 0.5) / 2
        self.assertEqual((jinx["champion"], jinx["games"]), ("Jinx", 1))

    def test_format(self):
        text = format_summary(self.rows, self.avgs)
        self.assertIn("NA1_1", text)
        self.assertIn("10/2/6", text)
        self.assertIn("Averages per champion", text)
        self.assertIn("75%", text)


if __name__ == "__main__":
    unittest.main()
