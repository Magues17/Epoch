"""The Trend view: the rolling average and the flat high-rank line, the desktop window's tab and the page's section."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from epoch import trend
from epoch.compare import average
from epoch.summary import game_row

from test_sample_size import ME, make_data, timeline
from test_summary import player

try:
    import PySide6  # noqa: F401
except ImportError:
    PySide6 = None
try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

DAY = 86_400_000
CS = [60, 90, 120, 120, 120, 150, 150]  # 30-minute games: 2, 3, 4, 4, 4, 5, 5 CS a minute, oldest first
CLOSING = ("CS per minute: 4.4 over your last 5 games; high rank 5.3. "
           "The gap was 1.9 after your first 5 games here and is 0.9 now: closing.")


def my_game(mid, day, champ="Malzahar", pos="MIDDLE", cs=150, k=5, d=3, a=7, duration=1800):
    return {"metadata": {"matchId": mid},
            "info": {"gameCreation": 1_766_000_000_000 + day * DAY, "gameDuration": duration, "participants": [
                player(ME, 100, champ, k, d, a, 20000, pos=pos, cs=cs, jungle=0),
                player("mate-" + mid, 100, "Thresh", 1, 2, 12, 6000, pos="BOTTOM"),
                player("enemy-" + mid, 200, "Ahri", 4, 5, 3, 18000, pos="TOP"),
            ]}}


def my_rows(games):
    """Game rows as summarize gives them: newest first."""
    return sorted((game_row(g, ME) for g in games), key=lambda r: r["created"], reverse=True)


def malzahar_games():
    return [my_game(f"NA1_t{i}", i, cs=cs) for i, cs in enumerate(CS)]


def trend_data(folder):
    """A data folder: 7 Malzahar MIDDLE games (CS rising) and 2 Zyra UTILITY games for the player, and 12
    high-rank Malzahar MIDDLE games (5.33 CS a minute); no high-rank Zyra games. Every game has a timeline."""
    data = make_data(folder, mine=0, high=12)
    games = malzahar_games() + [my_game(f"NA1_n{i}", 10 + i, champ="Zyra", pos="UTILITY", cs=30) for i in range(2)]
    for g in games:
        mid = g["metadata"]["matchId"]
        (data / "players" / "me-na1" / "matches" / f"{mid}.json").write_text(json.dumps(g), encoding="utf-8")
        (data / "timelines" / f"{mid}.json").write_text(json.dumps(timeline(ME)), encoding="utf-8")
    return data


class RollingTest(unittest.TestCase):
    def setUp(self):
        self.rows = my_rows(malzahar_games())

    def test_each_point_averages_that_game_and_up_to_four_before_it(self):
        games = trend.pick(self.rows)
        self.assertEqual([r["match_id"] for r in games], [f"NA1_t{i}" for i in range(7)])  # oldest first
        cs = trend.rolling(games)["cs_min"]
        for got, want in zip(cs, [2, 2.5, 3, 3.25, 3.4, 4.0, 4.4]):  # the first four average what there is so far
            self.assertAlmostEqual(got, want)
        self.assertEqual(len(cs), 7)
        self.assertAlmostEqual(trend.rolling(games, window=2)["cs_min"][-1], 5.0)

    def test_every_stat_is_the_compare_average_of_its_window(self):
        games = [my_game(f"NA1_k{i}", i, k=k, d=d, a=0) for i, (k, d) in enumerate([(2, 1), (4, 3), (6, 0), (0, 4), (8, 2), (10, 5)])]
        ordered = trend.pick(my_rows(games))
        series = trend.rolling(ordered)
        self.assertEqual(set(series), {"cs_min", "deaths", "kda", "vision_min", "gold_min"})
        self.assertAlmostEqual(series["deaths"][-1], (3 + 0 + 4 + 2 + 5) / 5)
        self.assertAlmostEqual(series["kda"][-1], (4 + 6 + 0 + 8 + 10) / 14)  # kills and assists over deaths, as compare
        last = average(ordered[-5:])
        for key, _, _ in trend.STATS:
            self.assertEqual(series[key][-1], last[key])

    def test_filter_by_champion_and_role_and_remakes_stay_out(self):
        games = malzahar_games() + [my_game("NA1_nami", 20, champ="Nami", pos="UTILITY"),
                                    my_game("NA1_top", 21, pos="TOP"),
                                    my_game("NA1_remake", 22, duration=120)]
        rows = my_rows(games)
        self.assertEqual(len(trend.pick(rows)), 9)  # the remake is left out
        self.assertEqual(len(trend.pick(rows, champion="Malzahar")), 8)
        self.assertEqual(len(trend.pick(rows, champion="Malzahar", role="MIDDLE")), 7)
        self.assertEqual([r["match_id"] for r in trend.pick(rows, role="UTILITY")], ["NA1_nami"])
        self.assertEqual(trend.pick(rows, champion="Nami", role="TOP"), [])
        self.assertEqual(trend.options(rows), ([("Malzahar", 8), ("Nami", 1)], [("MIDDLE", 7), ("TOP", 1), ("UTILITY", 1)]))


class ReferenceTest(unittest.TestCase):
    def setUp(self):
        self.high = {("Malzahar", "MIDDLE"): my_rows([my_game(f"NA1_h{i}", i, cs=240, d=2) for i in range(4)]),
                     ("Nami", "UTILITY"): my_rows([my_game(f"NA1_hn{i}", i, champ="Nami", pos="UTILITY", cs=30, d=6)
                                                   for i in range(6)])}
        self.base_for = lambda champ, role: self.high.get((champ, role), [])

    def test_one_champion_and_role_is_that_baselines_average(self):
        games = trend.pick(my_rows(malzahar_games()))
        ref, high_n, missing = trend.reference(games, self.base_for)
        want = average(self.high[("Malzahar", "MIDDLE")])
        for key, _, _ in trend.STATS:
            self.assertAlmostEqual(ref[key], want[key])
        self.assertEqual((high_n, missing), (4, []))

    def test_a_mix_weighs_each_baseline_by_your_games_on_it(self):
        games = trend.pick(my_rows(malzahar_games()[:3] + [my_game("NA1_nami", 20, champ="Nami", pos="UTILITY")]))
        ref, high_n, missing = trend.reference(games, self.base_for)
        self.assertAlmostEqual(ref["cs_min"], (3 * 8.0 + 1 * 1.0) / 4)  # 3 Malzahar games, 1 Nami game
        self.assertAlmostEqual(ref["deaths"], (3 * 2 + 1 * 6) / 4)
        self.assertEqual((high_n, missing), (10, []))

    def test_a_pair_without_high_rank_games_is_left_out_and_named(self):
        games = trend.pick(my_rows(malzahar_games()[:2] + [my_game("NA1_top", 20, pos="TOP")]))
        ref, high_n, missing = trend.reference(games, self.base_for)
        self.assertAlmostEqual(ref["cs_min"], 8.0)
        self.assertEqual((high_n, missing), (4, [("Malzahar", "TOP")]))
        self.assertEqual(trend.reference(games, lambda c, r: []), (None, 0, [("Malzahar", "MIDDLE"), ("Malzahar", "TOP")]))

    def test_trend_puts_it_together(self):
        t = trend.trend(my_rows(malzahar_games()), self.base_for, champion="Malzahar", role="MIDDLE")
        self.assertEqual(t["x"], [1, 2, 3, 4, 5, 6, 7])
        self.assertAlmostEqual(t["series"]["cs_min"][-1], 4.4)
        self.assertAlmostEqual(t["ref"]["cs_min"], 8.0)
        self.assertTrue(t["sentences"]["deaths"].endswith("is 1.0 now: about the same."))  # 3 deaths a game against 2
        self.assertFalse(t["mixed"])
        empty = trend.trend([], self.base_for)
        self.assertEqual((empty["games"], empty["ref"], empty["x"]), ([], None, []))
        self.assertEqual(trend.caption("Me#NA1", empty), "Me#NA1: no saved games on all champions, all roles.")


    def test_over_a_mix_the_gap_is_measured_on_each_ends_own_champions(self):
        # 5 Nami games at the high-rank Nami level (1 CS a minute), then 5 Malzahar games at 5 against 8
        games = ([my_game(f"NA1_n{i}", i, champ="Nami", pos="UTILITY", cs=30) for i in range(5)]
                 + [my_game(f"NA1_m{i}", 10 + i, cs=150) for i in range(5)])
        t = trend.trend(my_rows(games), self.base_for)
        self.assertTrue(t["mixed"])
        self.assertAlmostEqual(t["ref"]["cs_min"], 4.5)  # the flat line: half Nami (1.0), half Malzahar (8.0)
        self.assertAlmostEqual(t["series"]["cs_min"][-1], 5.0)  # above the flat line, yet 3 behind on Malzahar
        self.assertEqual(t["sentences"]["cs_min"],
                         "CS per minute: 5.0 over your last 5 games; high rank on the champions and roles of those "
                         "games 8.0. You were at or better than high rank after your first 5 games here and are "
                         "3.0 behind now: widening.")
        self.assertIn("not against the flat line", trend.caption("Me#NA1", t))
        one = trend.trend(my_rows(games), self.base_for, champion="Malzahar")
        self.assertNotIn("flat line.", trend.caption("Me#NA1", one).split("roles.", 1)[1])  # one champion and role: no caveat


class SentenceTest(unittest.TestCase):
    def test_closing_widening_and_about_the_same(self):
        self.assertEqual(trend.sentence("cs_min", [2, 2.5, 3, 3.25, 3.4, 4.0, 4.4], 16 / 3), CLOSING)
        self.assertTrue(trend.sentence("cs_min", [5, 5, 5, 5, 5, 4], 8.0).endswith(
            "The gap was 3.0 after your first 5 games here and is 4.0 now: widening."))
        self.assertTrue(trend.sentence("gold_min", [300] * 5 + [305], 400).endswith(
            "The gap was 100 after your first 5 games here and is 95 now: about the same."))

    def test_deaths_count_the_other_way(self):
        s = trend.sentence("deaths", [7, 7, 7, 7, 7, 6, 5.5], 4.0)
        self.assertEqual(s, "Deaths per game: 5.5 over your last 5 games; high rank 4.0. "
                            "The gap was 3.0 after your first 5 games here and is 1.5 now: closing.")
        self.assertEqual(trend.behind("deaths", 6.0, 4.0), 2.0)
        self.assertEqual(trend.behind("kda", 2.0, 3.5), 1.5)

    def test_at_or_better_than_high_rank(self):
        self.assertTrue(trend.sentence("kda", [2, 2, 2, 2, 2, 3.5], 3.0).endswith("You are at or better than high rank now."))
        self.assertTrue(trend.sentence("kda", [4, 4, 4, 4, 4, 2.5], 3.0).endswith(
            "You were at or better than high rank after your first 5 games here and are 0.50 behind now: widening."))

    def test_a_mix_names_its_own_high_rank_value_for_each_end(self):
        s = trend.sentence("cs_min", [1, 1, 1, 1, 2, 3, 4], 6.0, ref_then=3.0, mixed=True)
        self.assertEqual(s, "CS per minute: 4.0 over your last 5 games; high rank on the champions and roles of those "
                            "games 6.0. The gap was 1.0 after your first 5 games here and is 2.0 now: widening.")
        self.assertTrue(trend.sentence("cs_min", [1, 1, 1, 1, 2, 3], 6.0, ref_then=None, mixed=True).endswith(
            "No high-rank games saved for your first 5 games here, so there is no earlier gap to compare."))
        self.assertTrue(trend.sentence("cs_min", [1, 2], None, mixed=True).endswith("No high-rank games saved for these games."))

    def test_too_few_games_or_no_high_rank_line_says_so(self):
        self.assertEqual(trend.sentence("cs_min", [5.0, 5.5, 6.0], 8.0),
                         "CS per minute: 6.0 over your last 3 games; high rank 8.0. "
                         "Fewer than 6 games: too few to say whether the gap is closing.")
        self.assertEqual(trend.sentence("cs_min", [5.0], None),
                         "CS per minute: 5.0 over your last 1 game. No high-rank games saved for this pick.")
        self.assertEqual(trend.sentence("cs_min", [], 8.0), "CS per minute: no games.")


@unittest.skipIf(PySide6 is None, "PySide6 not installed")
class WindowTrendTest(unittest.TestCase):
    def window(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from epoch.desktop import make_window
        self.app = QApplication.instance() or QApplication([])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        w = make_window(trend_data(tmp.name))
        self.addCleanup(w.close)
        return w

    def pick(self, combo, value):
        combo.setCurrentIndex(combo.findData(value))

    def series(self, w, key):
        return {s.name(): [(p.x(), p.y()) for p in s.points()] for s in w.trend_charts[key].chart().series()}

    def test_trend_tab_has_the_picks_and_a_chart_per_stat(self):
        w = self.window()
        self.assertEqual([w.tabs.tabText(i) for i in range(w.tabs.count())], ["You vs high rank", "Matches", "Trend", "Deaths", "Goals", "Build"])
        self.assertEqual([w.trend_champ.itemText(i) for i in range(w.trend_champ.count())],
                         ["All champions", "Malzahar (7 games)", "Zyra (2 games)"])
        self.assertEqual([w.trend_role.itemText(i) for i in range(w.trend_role.count())],
                         ["All roles", "MIDDLE (7 games)", "UTILITY (2 games)"])
        self.assertEqual(list(w.trend_charts), ["cs_min", "deaths", "kda", "vision_min", "gold_min"])
        self.assertEqual([w.trend_heads[k].text() for k in w.trend_heads],
                         ["CS per minute", "Deaths per game", "KDA", "Vision score per minute", "Gold per minute"])
        self.assertEqual(len(w.trend_view["games"]), 9)  # all champions, all roles
        self.assertEqual(w.trend_note.text(),
                         "No high-rank games saved yet for Zyra UTILITY: the high-rank line leaves them out.")
        self.assertFalse(w.trend_note.isHidden())

    def test_champion_pick_draws_the_rolling_line_and_the_flat_high_rank_line(self):
        w = self.window()
        self.pick(w.trend_champ, "Malzahar")
        mine, high = self.series(w, "cs_min").values()
        self.assertEqual([x for x, _ in mine], [1, 2, 3, 4, 5, 6, 7])
        for (_, got), want in zip(mine, [2, 2.5, 3, 3.25, 3.4, 4.0, 4.4]):
            self.assertAlmostEqual(got, want)
        self.assertEqual([x for x, _ in high], [1, 7])  # flat from the first game to the last
        self.assertAlmostEqual(high[0][1], 160 / 30)
        self.assertEqual(high[0][1], high[1][1])
        self.assertEqual(list(self.series(w, "cs_min")), ["Me#NA1, last 5 games", "High rank"])
        self.assertEqual(w.trend_lines["cs_min"].text(), CLOSING)
        self.assertEqual(w.trend_sample.text(), "you: 7 games, high rank: 12 games. Low confidence: fewer than 10 games on your side.")
        self.assertTrue(w.trend_note.isHidden())
        self.assertIn("Me#NA1: 7 saved games on Malzahar, all roles, oldest to newest.", w.trend_head.text())

    def test_role_pick_and_a_pick_without_high_rank_games(self):
        w = self.window()
        self.pick(w.trend_role, "UTILITY")
        self.assertEqual(len(w.trend_view["games"]), 2)
        self.assertEqual(list(self.series(w, "kda")), ["Me#NA1, last 5 games"])  # no high-rank line to draw
        self.assertTrue(w.trend_sample.isHidden())
        self.assertEqual(w.trend_note.text(), "No high-rank games saved yet for Zyra UTILITY: there is no high-rank line.")
        self.assertTrue(w.trend_lines["kda"].text().endswith("No high-rank games saved for this pick."))
        self.pick(w.trend_champ, "Malzahar")  # Malzahar UTILITY: no such game
        self.assertEqual(w.trend_head.text(), "Me#NA1: no saved games on Malzahar, UTILITY.")
        self.assertTrue(all(c.isHidden() for c in w.trend_charts.values()))

    def test_other_tabs_are_unchanged(self):
        w = self.window()
        self.assertEqual(w.table.rowCount(), 8)
        self.assertEqual(w.match_table.rowCount(), 9)


@unittest.skipIf(AppTest is None, "streamlit not installed")
class PageTrendTest(unittest.TestCase):
    def run_page(self, **picks):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        trend_data(tmp.name)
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

    def charts(self, at):
        return [c for c in at.get("vega_lite_chart")]

    def test_trend_section_with_all_games(self):
        at = self.run_page()
        self.assertEqual([h.value for h in at.subheader][-4:], ["Trend", "Deaths", "Goals", "Build"])
        self.assertEqual(at.selectbox(key="trend_champ").options, ["All champions", "Malzahar (7 games)", "Zyra (2 games)"])
        self.assertEqual(at.selectbox(key="trend_role").options, ["All roles", "MIDDLE (7 games)", "UTILITY (2 games)"])
        caps = [c.value for c in at.caption]
        self.assertTrue(any(c.startswith("Me#NA1: 9 saved games on all champions, all roles, oldest to newest.") for c in caps))
        self.assertIn(":orange[No high-rank games saved yet for Zyra UTILITY: the high-rank line leaves them out.]", caps)
        self.assertEqual(len(self.charts(at)), 1 + 5 + 2)  # the minute-by-minute chart, one per trend stat, the deaths map and bars
        marks = [m.value for m in at.markdown]
        for label in ("CS per minute", "Deaths per game", "KDA", "Vision score per minute", "Gold per minute"):
            self.assertIn(f"**{label}**", marks)

    def test_champion_and_role_picks_filter_the_games(self):
        at = self.run_page(trend_champ="Malzahar", trend_role="MIDDLE")
        caps = [c.value for c in at.caption]
        self.assertTrue(any(c.startswith("Me#NA1: 7 saved games on Malzahar, MIDDLE, oldest to newest.") for c in caps))
        self.assertIn(CLOSING, [m.value for m in at.markdown])
        self.assertFalse(any("Zyra" in c for c in caps if "timelines" not in c))  # the Deaths section has its own picks
        at = self.run_page(trend_role="UTILITY")
        self.assertIn(":orange[No high-rank games saved yet for Zyra UTILITY: there is no high-rank line.]",
                      [c.value for c in at.caption])


if __name__ == "__main__":
    unittest.main()
