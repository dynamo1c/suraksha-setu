import unittest

from app.core import boundary as b


class BoundaryTest(unittest.TestCase):
    bbox = (12.80, 80.00, 13.10, 80.30)
    # a stormy south-west corner, calm elsewhere
    pts = [b.PointRisk(12.85, 80.05, 0.8, ("extremely heavy rain: 230 mm in 24 h",)), b.PointRisk(12.85, 80.25, 0.2),
           b.PointRisk(13.05, 80.05, 0.2), b.PointRisk(13.05, 80.25, 0.1)]

    def test_boundary_covers_the_dangerous_populated_part(self):
        homes = [(12.86, 80.06), (12.87, 80.07), (12.88, 80.05), (13.04, 80.24)]
        r = b.recommend(self.pts, homes, [(12.87, 80.06)], self.bbox)
        self.assertIsNotNone(r)
        self.assertEqual(r.people, 3)                       # the three homes in the storm, not the calm one
        self.assertEqual(r.shelters, 1)
        self.assertGreater(len(r.ring), 3)
        self.assertIn("extremely heavy rain", r.reasons[0])

    def test_nothing_when_calm(self):
        calm = [b.PointRisk(p.lat, p.lon, 0.1) for p in self.pts]
        self.assertIsNone(b.recommend(calm, [(12.86, 80.06)], [], self.bbox))

    def test_sea_and_empty_land_drop_out(self):
        r = b.recommend(self.pts, [(12.86, 80.06)], [], self.bbox)
        self.assertLess(r.area_km2, 40)                      # ~1.5 km around the one home, not the whole storm area


if __name__ == "__main__":
    unittest.main()
