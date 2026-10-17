"""Tests for road-exact blocking and route-change messages. Run with:  python -m unittest discover -s tests"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.core import roadblock as rb  # noqa: E402
from app.core.geo import haversine_m, point_in_polygon  # noqa: E402

# A straight 200 m east-west road stretch between two junctions in Velachery.
A, B = (12.9800, 80.2200), (12.9800, 80.2218)


class RoadBlockTests(unittest.TestCase):
    def test_trim_shortens_both_ends(self):
        line = rb.trim_line([A, B], 8)
        self.assertAlmostEqual(rb.length_m([A, B]) - rb.length_m(line), 16, delta=0.5)

    def test_short_stretch_keeps_its_middle(self):
        short = [A, (12.9800, 80.22015)]                  # ~16 m
        self.assertGreater(rb.length_m(rb.trim_line(short, 8)), 4)

    def test_block_covers_the_road_but_not_the_junctions_or_parallel_roads(self):
        ring = rb.block_polygon([A, B])
        mid = ((A[0] + B[0]) / 2, (A[1] + B[1]) / 2)
        self.assertTrue(point_in_polygon(mid, ring))
        self.assertFalse(point_in_polygon(A, ring))       # crossing roads at the junctions stay open
        self.assertFalse(point_in_polygon(B, ring))
        parallel = (mid[0] + 20 / 111_320, mid[1])        # a road 20 m north
        self.assertGreater(haversine_m(mid, parallel), 15)
        self.assertFalse(point_in_polygon(parallel, ring))

    def test_reason_and_messages(self):
        reason = rb.block_reason("Velachery Main Road", "flooded", "flooding")
        self.assertEqual(reason, "Velachery Main Road is flooded")
        self.assertEqual(rb.block_reason(None, "blocked", "landslide"), "A road on your route is blocked by a landslide")
        msg = rb.message("reroute", reason, "Govt School", 2400, 1500)
        self.assertIn("ROUTE CHANGED: Velachery Main Road is flooded", msg)
        self.assertIn("2.4 km (+900 m)", msg)
        self.assertTrue(rb.message("reassigned", "School X is closed", "Hall Y", 3100, None).startswith("SHELTER CHANGED"))
        self.assertIn("HELP", rb.message("no_route", reason, None, None, None))
        self.assertLessEqual(len(msg), 160)

    def test_main_street(self):
        self.assertEqual(rb.main_street([["", 500], ["Velachery Main Road", 900], ["4th Street", 100]]), "Velachery Main Road")
        self.assertIsNone(rb.main_street([["", 300]]))


if __name__ == "__main__":
    unittest.main()
