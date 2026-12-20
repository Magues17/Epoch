"""The Build view: completed items from Data Dragon, the first three completed items and when each was finished, the
skill max order, the high-rank comparison, the desktop window's tab and the page's section."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from epoch import builds

from test_sample_size import ME, make_data
from test_trend import my_game

try:
    import PySide6  # noqa: F401
except ImportError:
    PySide6 = None
try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

MIN = 60_000


def item(name, frm=(), into=(), tags=(), buy=True, sr=True, **extra):
    return {"name": name, "from": [str(i) for i in frm], "into": [str(i) for i in into], "tags": list(tags),
            "gold": {"purchasable": buy, "total": 3000}, "maps": {"11": sr, "12": True}, **extra}


ITEMS = {"version": "16.1.1", "data": {
    "1001": item("Boots", tags=["Boots"], into=[3020]),
    "3020": item("Sorcerer's Shoes", frm=[1001], tags=["Boots"]),
    "1052": item("Amplifying Tome", into=[3802]),
    "3802": item("Lost Chapter", frm=[1052], into=[3118, 6653]),
    "3118": item("Malignance", frm=[3802]),
    "6653": item("Liandry's Torment", frm=[3802]),
    "3157": item("Zhonya's Hourglass", frm=[1052]),
    "4645": item("Shadowflame", frm=[1052]),
    "3003": item("Archangel's Staff", frm=[1052], into=[3040]),
    "3040": item("Seraph's Embrace", frm=[3003], buy=False),
    "2003": item("Health Potion", tags=["Consumable"]),
    "223118": item("Malignance", frm=[3802], sr=False),
    "7777": item("Ornn upgrade", frm=[3118], requiredAlly="Ornn"),
}}
Q_FIRST = "QWEQQRQQWRWWWEEEE"  # Q reaches 5 points first, then W, then E
E_FIRST = "EQWEEREEQRQQQWWWW"


def buy(minute, item_id, pid=1):
    return {"type": "ITEM_PURCHASED", "timestamp": int(minute * MIN), "participantId": pid, "itemId": item_id}


def build_timeline(puuid, bought, skills, extra=()):
    """A timeline with the player as participant 1: he buys [(minute, item id)] and levels skills in this order
    ("Q", "W", "E", "R"), one a minute from minute 1; participant 2 buys a Shadowflame at minute 5, which is not his."""
    slot = {"Q": 1, "W": 2, "E": 3, "R": 4}
    events = ([buy(m, i) for m, i in bought] + [buy(5, 4645, pid=2)] + list(extra)
              + [{"type": "SKILL_LEVEL_UP", "timestamp": (n + 1) * MIN - 1000, "participantId": 1, "skillSlot": slot[s],
                  "levelUpType": "NORMAL"} for n, s in enumerate(skills)])
    frames = [{"timestamp": m * MIN, "participantFrames": {},
               "events": sorted((e for e in events if m * MIN <= e["timestamp"] < (m + 1) * MIN), key=lambda e: e["timestamp"])}
              for m in range(31)]
    return {"metadata": {"participants": [puuid, "mate", "enemy"]}, "info": {"frames": frames}}


MY_A = [(1, 1052), (8, 3802), (10.5, 3118), (14, 3020), (20, 6653), (26, 3157)]  # 4 games
MY_B = [(1, 2003), (12, 6653), (21, 3118)]  # 2 games, two items only
HIGH = [(1, 1001), (9.5, 3118), (19, 4645), (25, 3157), (28, 3003)]
SENTENCES = [
    "1st item: Malignance, the same as high rank; you finish it at 10.5 min against 9.5 (1.0 min later).",
    "2nd item: you build Liandry's Torment most, high rank Shadowflame; you finish your 2nd item at 20.3 min against "
    "19.0 (1.3 min later).",
    "3rd item: Zhonya's Hourglass, the same as high rank; you finish it at 26.0 min against 25.0 (1.0 min later).",
    "Skill max: you max Q > W > E (4 of 6 games), high rank E > Q > W (12 of 12): a different order.",
]
TABLE = [
    ("1st item", "Malignance, 4 of 6 games, 10.5 min", "Malignance, 12 of 12 games, 9.5 min"),
    ("2nd item", "Liandry's Torment, 4 of 6 games, 20.0 min", "Shadowflame, 12 of 12 games, 19.0 min"),
    ("3rd item", "Zhonya's Hourglass, 4 of 4 games, 26.0 min", "Zhonya's Hourglass, 12 of 12 games, 25.0 min"),
    ("Skill max order", "Q > W > E, 4 of 6 games", "E > Q > W, 12 of 12 games"),
]


def build_data(folder, items=True):
    """A data folder: 7 Malzahar MIDDLE games (4 built A with a Q max, 2 built B with an E max, 1 with no saved
    timeline), 2 Zyra UTILITY games, and 12 high-rank Malzahar MIDDLE games built HIGH with an E max. No high-rank
    Zyra games. The Data Dragon items are saved unless items=False."""
    data = make_data(folder, mine=0, high=12)
    for i in range(12):
        (data / "timelines" / f"NA1_h{i}.json").write_text(json.dumps(build_timeline(f"h{i}", HIGH, E_FIRST)), encoding="utf-8")
    games = ([my_game(f"NA1_b{i}", i) for i in range(7)]
             + [my_game(f"NA1_z{i}", 10 + i, champ="Zyra", pos="UTILITY", cs=30) for i in range(2)])
    for g in games:
        mid = g["metadata"]["matchId"]
        (data / "players" / "me-na1" / "matches" / f"{mid}.json").write_text(json.dumps(g), encoding="utf-8")
        if mid == "NA1_b6":
            continue  # no timeline saved for this one
        n = int(mid[-1])
        tl = build_timeline(ME, MY_A if n < 4 or mid.startswith("NA1_z") else MY_B, Q_FIRST if n < 4 else E_FIRST)
        (data / "timelines" / f"{mid}.json").write_text(json.dumps(tl), encoding="utf-8")
    if items:
        (data / "ddragon").mkdir()
        (data / "ddragon" / "item.json").write_text(json.dumps(ITEMS), encoding="utf-8")
    return data


class ItemsTest(unittest.TestCase):
    def test_completed_items(self):
        names = sorted(ITEMS["data"][str(i)]["name"] for i in builds.completed_ids(ITEMS))
        # no boots, components, consumables, other maps' copies or Ornn upgrades; Archangel's counts because
        # Seraph's Embrace cannot be bought
        self.assertEqual(names, ["Archangel's Staff", "Liandry's Torment", "Malignance", "Shadowflame",
                                 "Zhonya's Hourglass"])
        self.assertEqual(builds.item_name(ITEMS, 3118), "Malignance")
        self.assertEqual(builds.item_name(ITEMS, 999999), "Item 999999")

    def test_fetch_once_and_cache(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        asked = []

        def get_json(url):
            asked.append(url)
            return ["16.24.1", "16.23.1"] if url.endswith("versions.json") else {"type": "item", "data": ITEMS["data"]}
        self.assertIsNone(builds.load_items(tmp.name))
        builds.fetch_items(tmp.name, get_json)
        self.assertEqual(asked, ["https://ddragon.leagueoflegends.com/api/versions.json",
                                 "https://ddragon.leagueoflegends.com/cdn/16.24.1/data/en_US/item.json"])
        got = builds.load_items(tmp.name)
        self.assertEqual((got["version"], builds.item_name(got, 6653)), ("16.24.1", "Liandry's Torment"))
        self.assertTrue((Path(tmp.name) / "ddragon" / "item.json").exists())


class GameTest(unittest.TestCase):
    completed = builds.completed_ids(ITEMS)

    def test_first_three_completed_items(self):
        got = builds.first_completed(build_timeline(ME, MY_A + [(29, 4645)], Q_FIRST), ME, self.completed)
        self.assertEqual(got, [(3118, 10.5), (6653, 20.0), (3157, 26.0)])  # components, boots and a 4th item left out
        self.assertEqual(builds.first_completed(build_timeline(ME, MY_A, Q_FIRST), "someone else", self.completed), [])

    def test_an_undone_purchase_and_a_second_copy_do_not_count(self):
        undo = {"type": "ITEM_UNDO", "timestamp": int(9.6 * MIN), "participantId": 1, "beforeId": 4645, "afterId": 0}
        tl = build_timeline(ME, [(9.5, 4645), (10, 3118), (12, 3118), (15, 4645)], Q_FIRST, extra=[undo])
        self.assertEqual(builds.first_completed(tl, ME, self.completed), [(3118, 10.0), (4645, 15.0)])

    def test_max_order(self):
        self.assertEqual(builds.max_order(build_timeline(ME, [], Q_FIRST), ME), "Q > W > E")
        self.assertEqual(builds.max_order(build_timeline(ME, [], E_FIRST), ME), "E > Q > W")
        self.assertEqual(builds.max_order(build_timeline(ME, [], "QEWQQRQEE"), ME), "Q > E > W")  # ended before a max
        self.assertIsNone(builds.max_order(build_timeline(ME, [], ""), ME))
        evolve = {"type": "SKILL_LEVEL_UP", "timestamp": 1000, "participantId": 1, "skillSlot": 3, "levelUpType": "EVOLVE"}
        self.assertEqual(builds.max_order(build_timeline(ME, [], "WQ", extra=[evolve]), ME), "W > Q > E")


class ViewTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = build_data(tmp.name)
        self.tl = self.data / "timelines"
        from epoch.desktop import load
        _, self.rows, _, _, base = load(self.data / "players" / "me-na1", self.data / "baseline")
        self.high = base["Malzahar"]

    def test_against_high_rank(self):
        v = builds.view(self.rows, self.high, self.tl, ITEMS, "Malzahar", "MIDDLE")
        self.assertEqual((v["picked"], v["mine_n"], v["high_n"]), (7, 6, 12))  # one game has no timeline
        self.assertEqual(builds.table(v, ITEMS), TABLE)
        self.assertEqual(v["sentences"], SENTENCES)
        self.assertEqual(builds.caption("Me#NA1", v),
                         "Me#NA1: first three completed items and skill max order in 6 games on Malzahar MIDDLE, from "
                         "saved timelines; high rank on the same champion and role. Boots, consumables and components "
                         "left out; item names from Data Dragon 16.1.1. 1 game has no saved timeline and is left out.")

    def test_no_high_rank_games(self):
        v = builds.view(self.rows, [], self.tl, ITEMS, "Zyra", "UTILITY")
        self.assertEqual((v["mine_n"], v["high_n"]), (2, 0))
        self.assertEqual(builds.table(v, ITEMS)[0], ("1st item", "Malignance, 2 of 2 games, 10.5 min", "-"))
        self.assertEqual(v["sentences"], ["No high-rank timelines saved for this champion and role, so there is "
                                          "nothing to compare with."])


@unittest.skipIf(PySide6 is None, "PySide6 not installed")
class WindowBuildTest(unittest.TestCase):
    def window(self, items=True):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from epoch.desktop import make_window
        self.app = QApplication.instance() or QApplication([])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        w = make_window(build_data(tmp.name, items))
        self.addCleanup(w.close)
        return w

    def test_build_tab_draws_when_opened(self):
        w = self.window()
        self.assertEqual(w.tabs.tabText(5), "Build")
        self.assertIsNone(w.builds_drawn)  # timelines are not read until the tab is open
        w.tabs.setCurrentIndex(5)
        self.assertEqual([w.build_pick.itemText(i) for i in range(w.build_pick.count())],
                         ["Malzahar MIDDLE (7 games)", "Zyra UTILITY (2 games)"])
        cells = [tuple(w.build_table.item(r, c).text() for c in range(3)) for r in range(w.build_table.rowCount())]
        self.assertEqual(cells, TABLE)
        self.assertEqual(w.build_lines.text(), "\n".join(SENTENCES))
        self.assertEqual(w.build_sample.text(), "you: 6 games, high rank: 12 games. Low confidence: fewer than 10 games on your side.")
        self.assertTrue(w.build_fetch.isHidden())
        w.build_pick.setCurrentIndex(1)
        self.assertEqual(w.build_view["champion"], "Zyra")
        self.assertTrue(w.build_sample.isHidden())

    def test_without_item_names_it_offers_the_fetch(self):
        w = self.window(items=False)
        w.tabs.setCurrentIndex(5)
        self.assertFalse(w.build_fetch.isHidden())
        self.assertTrue(w.build_table.isHidden())
        self.assertIn("Data Dragon", w.build_head.text())


@unittest.skipIf(AppTest is None, "streamlit not installed")
class PageBuildTest(unittest.TestCase):
    def run_page(self, items=True, **picks):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        build_data(tmp.name, items)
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

    def test_build_section(self):
        at = self.run_page()
        self.assertEqual([h.value for h in at.subheader][-1], "Build")
        self.assertEqual(at.selectbox(key="build_pick").options, ["Malzahar MIDDLE (7 games)", "Zyra UTILITY (2 games)"])
        table = at.table[-1].value
        self.assertEqual(list(table["You"]), [row[1] for row in TABLE])
        self.assertEqual(list(table["High rank"]), [row[2] for row in TABLE])
        marks = [m.value for m in at.markdown]
        for line in SENTENCES:
            self.assertIn(line, marks)

    def test_without_item_names_it_offers_the_fetch(self):
        at = self.run_page(items=False)
        self.assertIn("Get item names from Riot Data Dragon (once)", [b.label for b in at.button])


if __name__ == "__main__":
    unittest.main()
