"""The stat set and Biggest gaps depend on the role: Support for UTILITY, Laner and jungle for every other role.
The helpers, the same-role baseline, the refresh of rows saved without ward counts, the window and the page."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from epoch.baseline import collect, load_baseline, stale_matches
from epoch.compare import ROLE_SETS, average, biggest_gaps, compare, gap_sentence, role_set, stat_set_line
from epoch.matches import game_lines
from epoch.riot_client import RiotError
from epoch.summary import game_row

from test_sample_size import timeline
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
SUPPORT_KEYS = ["vision_min", "wards_placed_10", "wards_killed_10", "kp", "assists", "deaths", "kda", "win_rate"]
LANER_KEYS = ["cs_min", "gold_min", "xp_min", "kda", "deaths", "vision_min", "dmg_share", "kp", "win_rate"]
SUPPORT_LINE = ("Stat set: Support (vision, wards placed and cleared, kill participation, assists and deaths first). "
                "Compared only with high-rank games in the same role (UTILITY).")
LANER_LINE = "Stat set: Laner and jungle (CS, gold and XP first). Compared only with high-rank games in the same role (MIDDLE)."
SUPPORT_LABELS = ["Vision score per minute", "Wards placed per 10 minutes", "Wards cleared per 10 minutes",
                  "Kill participation", "Assists per game", "Deaths per game", "KDA", "Win rate"]
LANER_LABELS = ["CS per minute", "Gold per minute", "XP per minute", "KDA", "Deaths per game",
                "Vision score per minute", "Damage share", "Kill participation", "Win rate"]


def full(p, xp=12000, placed=15, cleared=3):
    """A participant with the XP and ward counts Match-V5 gives."""
    return dict(p, champExperience=xp, wardsPlaced=placed, wardsKilled=cleared)


def game(mid, mid_puuid, sup_puuid, mid_pos="MIDDLE", sup_pos="UTILITY", sup=None, created=1):
    """30 minutes: a Malzahar, a Nami (15 wards placed, 3 cleared, vision 30 unless `sup` says otherwise) and an enemy."""
    sup = dict(dict(vision=30, placed=15, cleared=3), **(sup or {}))
    return {"metadata": {"matchId": mid},
            "info": {"gameCreation": created, "gameDuration": 1800, "participants": [
                full(player(mid_puuid, 100, "Malzahar", 5, 3, 7, 20000, pos=mid_pos)),
                full(player(sup_puuid, 100, "Nami", 1, 2, 12, 6000, pos=sup_pos, cs=20, jungle=0, gold=6000,
                            vision=sup["vision"]), xp=9000, placed=sup["placed"], cleared=sup["cleared"]),
                full(player("enemy-" + mid, 200, "Ahri", 4, 5, 3, 18000, pos="MIDDLE")),
            ]}}


HIGH_SUP = dict(vision=60, placed=30, cleared=9)  # high-rank Nami: twice the vision and wards placed, three times cleared


def make_role_data(folder, sup_games=3, mid_games=2, high=12):
    """One player with Nami UTILITY and Malzahar MIDDLE games, and `high` high-rank games that hold both. One more
    high-rank game has the two champions in each other's role with wild numbers: it must count for neither."""
    data = Path(folder)
    me = data / "players" / "me-na1"
    for d in (me / "matches", data / "baseline" / "matches", data / "timelines"):
        d.mkdir(parents=True)
    (me / "account.json").write_text(json.dumps({"puuid": ME, "gameName": "Me", "tagLine": "NA1"}), encoding="utf-8")
    mine = [game(f"NA1_s{i}", f"mid-s{i}", ME, created=100 + i) for i in range(sup_games)]
    mine += [game(f"NA1_m{i}", ME, f"sup-m{i}", created=50 + i) for i in range(mid_games)]
    highs = [game(f"NA1_h{i}", f"h{i}", f"hs{i}", sup=HIGH_SUP) for i in range(high)]
    highs.append(game("NA1_swapped", "swap-mid", "swap-sup", mid_pos="UTILITY", sup_pos="MIDDLE",
                      sup=dict(vision=900, placed=900, cleared=900)))
    for folder_, games in ((me / "matches", mine), (data / "baseline" / "matches", highs)):
        for g in games:
            mid = g["metadata"]["matchId"]
            (folder_ / f"{mid}.json").write_text(json.dumps(g), encoding="utf-8")
            (data / "timelines" / f"{mid}.json").write_text(json.dumps(timeline(ME)), encoding="utf-8")
    return data


class RoleSetTest(unittest.TestCase):
    def setUp(self):
        self.base = dict(games=30, kda=3.0, deaths=4.0, assists=10.0, cs_min=8.0, gold_min=420.0, xp_min=500.0,
                         vision_min=2.0, wards_placed_10=10.0, wards_killed_10=2.0, dmg_share=0.30, kp=0.60,
                         win_rate=0.5)

    def keys(self, mine, role):
        return [l["key"] for l in compare(mine, self.base, role)]

    def test_support_for_utility_and_laner_for_every_other_role(self):
        self.assertIs(role_set("UTILITY"), ROLE_SETS["support"])
        for role in ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", None):
            self.assertIs(role_set(role), ROLE_SETS["laner"])

    def test_support_table_has_no_cs_gold_or_xp_and_leads_with_vision_and_wards(self):
        self.assertEqual(self.keys(self.base, "UTILITY"), SUPPORT_KEYS)
        self.assertEqual([l["label"] for l in compare(self.base, self.base, "UTILITY")], SUPPORT_LABELS)

    def test_laner_table_keeps_cs_gold_and_xp_first_and_has_no_ward_rows(self):
        self.assertEqual(self.keys(self.base, "MIDDLE"), LANER_KEYS)
        self.assertEqual(self.keys(self.base, "JUNGLE"), LANER_KEYS)
        self.assertEqual([l["label"] for l in compare(self.base, self.base, "MIDDLE")], LANER_LABELS)

    def test_support_gaps_never_name_cs_or_gold_and_a_key_stat_counts_double(self):
        mine = dict(self.base, cs_min=0.5, gold_min=100.0, xp_min=100.0, dmg_share=0.05,  # far behind, and not a support's job
                    vision_min=1.6, wards_placed_10=5.0, kda=2.1, assists=9.0)
        gaps = biggest_gaps(compare(mine, self.base, "UTILITY"))
        # wards placed -50%, then vision -20% (counts as 40) ahead of KDA -30% (not a key stat); assists -10% is 4th
        self.assertEqual([g["key"] for g in gaps], ["wards_placed_10", "vision_min", "kda"])
        self.assertAlmostEqual(gaps[1]["gap"], -0.2)  # the line still carries the real gap

    def test_laner_gaps_never_name_wards_and_a_key_stat_counts_double(self):
        mine = dict(self.base, wards_placed_10=0.0, wards_killed_10=0.0, assists=0.0, cs_min=6.4, deaths=5.2, kp=0.3)
        gaps = biggest_gaps(compare(mine, self.base, "MIDDLE"))
        # kill participation -50% is more than twice the CS gap, so it stays first; CS -20% counts as 40, deaths -30%
        self.assertEqual([g["key"] for g in gaps], ["kp", "cs_min", "deaths"])

    def test_sentences_for_the_new_stats(self):
        mine = dict(self.base, wards_placed_10=5.0, wards_killed_10=1.0, assists=8.0, xp_min=400.0)
        sup = {l["key"]: l for l in compare(mine, self.base, "UTILITY")}
        self.assertEqual(gap_sentence(sup["wards_placed_10"], "Nami"), "Wards placed per 10 minutes: You place 5.0 wards "
                         "every 10 minutes; high-rank Nami players place 10.0. That is 50% worse.")
        self.assertEqual(gap_sentence(sup["wards_killed_10"], "Nami"), "Wards cleared per 10 minutes: You clear 1.0 enemy "
                         "wards every 10 minutes; high-rank Nami players clear 2.0. That is 50% worse.")
        self.assertEqual(gap_sentence(sup["assists"], "Nami"),
                         "Assists per game: You get 8.0 assists a game; high-rank Nami players get 10.0. That is 20% worse.")
        mid = {l["key"]: l for l in compare(mine, self.base, "MIDDLE")}
        self.assertEqual(gap_sentence(mid["xp_min"], "Malzahar"),
                         "XP per minute: You gain 400 XP a minute; high-rank Malzahar players gain 500. That is 20% worse.")

    def test_stat_set_line_names_the_set_and_the_role(self):
        self.assertEqual(stat_set_line("UTILITY"), SUPPORT_LINE)
        self.assertEqual(stat_set_line("MIDDLE"), LANER_LINE)
        self.assertIn("(JUNGLE)", stat_set_line("JUNGLE"))


class RowsTest(unittest.TestCase):
    def test_game_row_has_xp_wards_placed_and_cleared_per_10_minutes(self):
        r = game_row(game("NA1_1", "mid", ME), ME)  # 30 minutes: 9000 XP, 15 placed, 3 cleared
        self.assertAlmostEqual(r["xp_min"], 300.0)
        self.assertAlmostEqual(r["wards_placed_10"], 5.0)
        self.assertAlmostEqual(r["wards_killed_10"], 1.0)
        self.assertEqual(r["a"], 12)

    def test_old_rows_without_the_counts_do_not_read_as_zero(self):
        new = game_row(game("NA1_1", "mid", ME), ME)
        old = {k: v for k, v in new.items() if k not in ("xp_min", "wards_placed_10", "wards_killed_10")}
        avg = average([new, old, old])
        self.assertAlmostEqual(avg["wards_placed_10"], 5.0)  # from the one row that has it, not 5 / 3
        self.assertAlmostEqual(avg["assists"], 12.0)
        self.assertEqual(avg["partial"], {"xp_min": 1, "wards_placed_10": 1, "wards_killed_10": 1})
        self.assertEqual(average([new])["partial"], {})
        none = average([old, old])
        self.assertIsNone(none["wards_placed_10"])
        self.assertNotIn("wards_placed_10", [l["key"] for l in compare(average([new]), none, "UTILITY")])  # row left out
        self.assertEqual(stat_set_line("UTILITY", avg), SUPPORT_LINE + " Wards placed per 10 minutes is from 1 of the 3 "
                         "high-rank games. Wards cleared per 10 minutes is from 1 of the 3 high-rank games.")
        self.assertEqual(stat_set_line("MIDDLE", none), LANER_LINE + " XP per minute is left out: no saved high-rank game has it.")

    def test_one_game_is_read_with_the_set_of_its_own_role(self):
        sup = game_row(game("NA1_1", "mid", ME), ME)
        high = [game_row(game(f"NA1_h{i}", f"h{i}", f"hs{i}", sup=HIGH_SUP), f"hs{i}") for i in range(3)]
        self.assertEqual([l["key"] for l in game_lines(sup, high)], SUPPORT_KEYS[:-1])  # no win rate for one game
        mid = game_row(game("NA1_2", ME, "sup"), ME)
        self.assertEqual([l["key"] for l in game_lines(mid, [mid])], LANER_KEYS[:-1])


class SameRoleBaselineTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "matches").mkdir()

    def test_only_high_rank_games_in_the_same_role_count(self):
        raw = game("NA1_raw", "a", "b")                                                 # Nami UTILITY: counts
        swapped = game("NA1_swapped", "c", "d", mid_pos="UTILITY", sup_pos="MIDDLE")    # Nami MIDDLE: does not
        (self.dir / "matches" / "NA1_raw.json").write_text(json.dumps(raw), encoding="utf-8")
        (self.dir / "matches" / "NA1_swapped.json").write_text(json.dumps(swapped), encoding="utf-8")
        cached = [game_row(game("NA1_c1", "e", "f"), "f"),                               # Nami UTILITY: counts
                  game_row(game("NA1_c2", "g", "h", sup_pos="BOTTOM"), "h")]             # Nami BOTTOM: does not
        (self.dir / "rows.jsonl").write_text(json.dumps({"match_id": "x", "rows": cached}) + "\n", encoding="utf-8")
        rows = load_baseline(self.dir, {"Nami": "UTILITY"})["Nami"]
        self.assertEqual(sorted(r["match_id"] for r in rows), ["NA1_c1", "NA1_raw"])
        self.assertEqual({r["role"] for r in rows}, {"UTILITY"})
        self.assertEqual([r["match_id"] for r in load_baseline(self.dir, {"Nami": "MIDDLE"})["Nami"]], ["NA1_swapped"])

    def test_rows_saved_without_ward_counts_are_fetched_once_more_and_then_have_them(self):
        g = game("NA1_old", "a", "b", sup=HIGH_SUP)
        old = {k: v for k, v in game_row(g, "b").items() if k not in ("xp_min", "wards_placed_10", "wards_killed_10")}
        (self.dir / "rows.jsonl").write_text(json.dumps({"match_id": "NA1_old", "rows": [old]}) + "\n", encoding="utf-8")
        (self.dir / "seen.txt").write_text("NA1_old\n", encoding="utf-8")
        targets = {"Nami": "UTILITY"}
        self.assertEqual(stale_matches(self.dir, targets), ["NA1_old"])
        self.assertEqual(stale_matches(self.dir, {"Nami": "MIDDLE"}), [])  # another role: not ours to refresh
        self.assertIsNone(average(load_baseline(self.dir, targets)["Nami"])["wards_placed_10"])

        class Regional:
            asked = []

            def match(self, mid):
                self.asked.append(mid)
                if mid != "NA1_old":
                    raise RiotError("Not found")
                return g

        logs = []
        counts = collect(targets, self.dir, per_champ=1, platform=object(), regional=Regional(), log=logs.append)
        self.assertEqual((counts, Regional.asked), ({"Nami": 1}, ["NA1_old"]))  # the game is not counted twice
        self.assertIn("refreshed 1 of 1 saved games that had no XP or ward counts", logs)
        rows = load_baseline(self.dir, targets)["Nami"]
        self.assertEqual(len(rows), 1)
        self.assertAlmostEqual(rows[0]["wards_placed_10"], 10.0)
        self.assertEqual(stale_matches(self.dir, targets), [])
        collect(targets, self.dir, per_champ=1, platform=object(), regional=Regional(), log=logs.append)
        self.assertEqual(Regional.asked, ["NA1_old"])  # a second run asks for nothing


def table(t):
    return [[t.item(r, c).text() for c in range(3)] for r in range(t.rowCount())]


@unittest.skipIf(PySide6 is None, "PySide6 not installed")
class WindowRolesTest(unittest.TestCase):
    def setUp(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from epoch.desktop import make_window
        self.app = QApplication.instance() or QApplication([])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.w = make_window(make_role_data(tmp.name))
        self.addCleanup(self.w.close)

    def test_support_champion_shows_the_support_set_against_same_role_games(self):
        w = self.w
        self.assertEqual(w.champ.currentData(), "Nami")
        rows = table(w.table)
        self.assertEqual([r[0] for r in rows], SUPPORT_LABELS)
        self.assertEqual(rows[0], ["Vision score per minute", "1.00", "2.00"])
        self.assertEqual(rows[1], ["Wards placed per 10 minutes", "5.0", "10.0"])  # not the 900 of the Nami MIDDLE game
        self.assertEqual(rows[2], ["Wards cleared per 10 minutes", "1.0", "3.0"])
        self.assertEqual(rows[4], ["Assists per game", "12.0", "12.0"])
        self.assertEqual(w.summary.text(), "Me#NA1 on Nami UTILITY: 3 games vs 12 NA Master+ ranked games. "
                         "Remakes left out.\n" + SUPPORT_LINE)
        gaps = w.gaps.text()
        self.assertLess(gaps.index("Wards cleared per 10 minutes"), gaps.index("Wards placed per 10 minutes"))
        self.assertIn("Vision score per minute", gaps)
        for word in ("CS per minute", "Gold per minute", "XP per minute"):
            self.assertNotIn(word, gaps)

    def test_mid_champion_shows_the_laner_set(self):
        w = self.w
        w.champ.setCurrentIndex(w.champ.findData("Malzahar"))
        rows = table(w.table)
        self.assertEqual([r[0] for r in rows], LANER_LABELS)
        self.assertEqual(rows[2], ["XP per minute", "400", "400"])
        self.assertTrue(w.summary.text().endswith("\n" + LANER_LINE))

    def test_matches_tab_reads_each_game_with_the_set_of_its_role(self):
        w = self.w
        sup = next(i for i, r in enumerate(w.rows) if r["role"] == "UTILITY")
        w.match_table.selectRow(sup)
        self.assertEqual([r[0] for r in table(w.game_table)], SUPPORT_LABELS[:-1])
        self.assertEqual(w.game_status.text(), SUPPORT_LINE)
        self.assertFalse(w.game_status.isHidden())
        mid = next(i for i, r in enumerate(w.rows) if r["role"] == "MIDDLE")
        w.match_table.selectRow(mid)
        self.assertEqual([r[0] for r in table(w.game_table)], LANER_LABELS[:-1])
        self.assertEqual(w.game_status.text(), LANER_LINE)


@unittest.skipIf(AppTest is None, "streamlit not installed")
class PageRolesTest(unittest.TestCase):
    def run_page(self, champion=None, pick=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        make_role_data(tmp.name)
        argv = sys.argv
        sys.argv = ["app.py", "--data-dir", tmp.name]
        try:
            at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "epoch" / "app.py"), default_timeout=30)
            if pick is not None:  # what a click on a row of the Matches list puts in the session
                at.session_state["matches"] = {"selection": {"rows": [pick], "columns": [], "cells": []}}
            at.run()
            if champion:
                next(s for s in at.selectbox if s.label == "Champion").select(champion).run()  # the first: above the table
        finally:
            sys.argv = argv
        self.assertEqual([e.value for e in at.exception], [])
        return at

    def test_support_champion_shows_the_support_set(self):
        at = self.run_page()
        stats = at.dataframe[0].value
        self.assertEqual(list(stats["Stat"]), SUPPORT_LABELS)
        self.assertEqual(list(stats["High rank"])[1:3], ["10.0", "3.0"])  # same-role games only: not the 900s
        self.assertIn(SUPPORT_LINE, [c.value for c in at.caption])
        gaps = [m.value for m in at.markdown if m.value.startswith("- ")]  # the Biggest gaps list
        self.assertEqual([g[2:g.index(":")] for g in gaps],
                         ["Wards cleared per 10 minutes", "Vision score per minute", "Wards placed per 10 minutes"])

    def test_mid_champion_shows_the_laner_set(self):
        at = self.run_page(champion="Malzahar")
        self.assertEqual(list(at.dataframe[0].value["Stat"]), LANER_LABELS)
        self.assertIn(LANER_LINE, [c.value for c in at.caption])

    def test_picked_support_game_is_read_with_the_support_set(self):
        at = self.run_page(pick=0)  # the newest game is a Nami UTILITY game
        self.assertEqual(list(at.dataframe[-1].value["Stat"]), SUPPORT_LABELS[:-1])
        self.assertEqual([c.value for c in at.caption].count(SUPPORT_LINE), 2)  # the champion table and the game


if __name__ == "__main__":
    unittest.main()
