"""Tests for the road flood-risk model. Run with:  python -m unittest discover -s tests"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.core import road_risk as rr  # noqa: E402
from app.core.geo import haversine_m, point_in_polygon  # noqa: E402
from app.core.severity import RiverReading  # noqa: E402

# Michaung, 4-5 Dec 2023: ~220 mm in 24 h, ~20 mm/h bursts, rivers many times normal.
PEAK_RIVERS = [
    RiverReading("Adyar (Saidapet)", (13.025, 80.225), 694, 30.8),
    RiverReading("Pallikaranai marsh inflow", (12.925, 80.175), 160, 11.8),
]
MARSH_ROAD = rr.BY_ID["PAL-200"]
HIGH_GROUND = rr.BY_ID["ANNA-TEY"]


class RoadRiskTests(unittest.TestCase):
    def test_dry_day_is_low_everywhere(self):
        for c in rr.CORRIDORS:
            r = rr.assess(c, 0, 0, [])
            self.assertEqual((r.score, r.level), (0.0, "LOW"), c.id)

    def test_marsh_road_is_severe_at_the_peak(self):
        r = rr.assess(MARSH_ROAD, 220, 20, PEAK_RIVERS)
        self.assertEqual(r.level, "SEVERE")
        self.assertGreater(r.components["river"], 0.9)

    def test_same_storm_rates_high_ground_lower(self):
        marsh = rr.assess(MARSH_ROAD, 220, 20, PEAK_RIVERS)
        high = rr.assess(HIGH_GROUND, 220, 20, PEAK_RIVERS)
        self.assertLess(high.score, marsh.score)
        self.assertIn(high.level, ("MODERATE", "HIGH"))

    def test_reasons_explain_the_score(self):
        r = rr.assess(rr.BY_ID["ADY-SAI"], 210, 12, PEAK_RIVERS)
        text = " | ".join(r.reasons)
        self.assertIn("210 mm rain in 24 h", text)
        self.assertIn("Adyar river 23x normal flow (50 m away)", text)
        self.assertIn("Low-lying (6 m above sea level)", text)
        self.assertIn("Flooded before (2015)", text)

    def test_river_far_away_does_not_count(self):
        far = rr.Corridor("X", "far road", "", ((13.0, 80.2), (13.01, 80.2)), 5,
                          (rr.Water("Adyar river", 5000, "Adyar"),))
        self.assertEqual(rr.assess(far, 0, 0, PEAK_RIVERS).components["river"], 0.0)

    def test_buffer_contains_road_and_not_far_points(self):
        c = rr.BY_ID["VEL-TAM"]
        ring = rr.buffer_line(c.points, 40)
        self.assertEqual(ring[0], ring[-1])
        a, b = c.points[1], c.points[2]
        mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        self.assertTrue(point_in_polygon(mid, ring))
        off = (mid[0], mid[1] + 0.002)           # ~220 m east of the road
        self.assertGreater(haversine_m(mid, off), 150)
        self.assertFalse(point_in_polygon(off, ring))

    def test_corridor_ids_unique(self):
        self.assertEqual(len(rr.BY_ID), len(rr.CORRIDORS))


if __name__ == "__main__":
    unittest.main()
