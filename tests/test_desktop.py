import os
import tempfile
import unittest

from epoch.compare import compare
from epoch.desktop import table_rows

try:
    import PySide6  # noqa: F401
except ImportError:
    PySide6 = None


class TableRowsTest(unittest.TestCase):
    def test_formats_like_the_page(self):
        mine = {"kda": 2.5, "deaths": 6.0, "cs_min": 6.0, "gold_min": 400, "vision_min": 0.5,
                "dmg_share": 0.25, "kp": 0.5, "win_rate": 0.4}
        high = {"kda": 5.0, "deaths": 4.0, "cs_min": 8.0, "gold_min": 400, "vision_min": 1.0,
                "dmg_share": 0.25, "kp": 0.5, "win_rate": 0.5}
        rows = dict((r[0], r[1:]) for r in table_rows(compare(mine, high)))
        self.assertEqual(rows["KDA"], ("2.50", "5.00", 50))
        self.assertEqual(rows["Deaths per game"], ("6.0", "4.0", 50))  # fewer is better
        self.assertEqual(rows["CS per minute"], ("6.0", "8.0", 75))
        self.assertEqual(rows["Damage share"], ("25%", "25%", 100))


@unittest.skipIf(PySide6 is None, "PySide6 not installed")
class WindowTest(unittest.TestCase):
    def test_empty_data_dir_says_load_a_player(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from epoch.desktop import make_window
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as d:
            w = make_window(d)
            self.assertEqual(w.windowTitle(), "Epoch: you vs high rank")
            self.assertEqual(w.riot_id.text(), "KONNOR#1983")
            self.assertEqual(w.status.text(), "No player loaded yet. Type a Riot ID and press Load.")
            self.assertEqual(w.player.count(), 0)
            self.assertEqual([w.view_pick.itemText(i) for i in range(w.view_pick.count())], ["CS", "Gold", "XP", "Vision"])
            self.assertTrue(w.view_pick.isHidden())  # shown with the chart, once there is a champion to show
            w.close()
        app.processEvents()


if __name__ == "__main__":
    unittest.main()
