"""Tests for the area severity score. Run with:  python -m unittest discover -s tests"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.core import severity as sv  # noqa: E402

VELACHERY = (12.9791, 80.2209)
ADYAR = sv.RiverReading("Adyar", (13.025, 80.225), discharge_m3s=694, normal_m3s=30.8)   # Michaung peak, 5 Dec


class SeverityTests(unittest.TestCase):
    def test_calm_day_is_low(self):
        s = sv.assess(0, 0, 20)
        self.assertEqual(s.score, 0.0)
        self.assertEqual(s.level, "LOW")
        self.assertEqual(s.reasons, [])

    def test_michaung_peak_is_severe_and_explained(self):
        # ~200 mm in 24 h, 25 mm/h downpour, 85 km/h gusts, Adyar at 22x normal 5 km away
        s = sv.assess(200, 25, 85, VELACHERY, [ADYAR])
        self.assertEqual(s.level, "SEVERE")
        self.assertTrue(any("very heavy rain" in r for r in s.reasons), s.reasons)
        self.assertTrue(any("Adyar" in r for r in s.reasons), s.reasons)

    def test_more_rain_never_lowers_score(self):
        scores = [sv.assess(mm, 0, 0).score for mm in range(0, 400, 10)]
        self.assertEqual(scores, sorted(scores))

    def test_imd_rain_bands(self):
        self.assertAlmostEqual(sv.assess(64.5, 0, 0).components["rain_24h"], 0.4)
        self.assertAlmostEqual(sv.assess(204.5, 0, 0).components["rain_24h"], 0.85)
        self.assertEqual(sv.assess(1000, 0, 0).components["rain_24h"], 1.0)

    def test_river_fades_with_distance(self):
        near = sv.assess(0, 0, 0, (13.02, 80.225), [ADYAR]).components["river"]
        mid = sv.assess(0, 0, 0, (12.98, 80.225), [ADYAR]).components["river"]     # ~5 km
        far = sv.assess(0, 0, 0, (12.90, 80.225), [ADYAR]).components["river"]     # ~14 km
        self.assertEqual(near, 1.0)
        self.assertTrue(0 < mid < near, mid)
        self.assertEqual(far, 0.0)

    def test_normal_river_flow_adds_nothing(self):
        normal = sv.RiverReading("Adyar", (13.025, 80.225), discharge_m3s=40, normal_m3s=30.8)
        self.assertEqual(sv.assess(0, 0, 0, (13.025, 80.225), [normal]).components["river"], 0.0)

    def test_most_relevant_river_wins(self):
        calm_near = sv.RiverReading("Calm", (12.98, 80.22), discharge_m3s=10, normal_m3s=10)
        s, r, _ = sv.river_influence(VELACHERY, [calm_near, ADYAR])
        self.assertEqual(r.name, "Adyar")
        self.assertGreater(s, 0)


if __name__ == "__main__":
    unittest.main()
