"""Tests for river-gauge rules and the scenario presets. Run with:  python -m unittest discover -s tests"""
import json
import os
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.core import hydro  # noqa: E402
from app.core import scenarios as sc  # noqa: E402
from app.core.geo import point_in_polygon  # noqa: E402

TH = hydro.Thresholds(normal=100, warning=400, danger=800, extreme=1200)


class GaugeRuleTests(unittest.TestCase):
    def test_severity_bands(self):
        self.assertEqual(hydro.severity(150, TH), "NORMAL")
        self.assertEqual(hydro.severity(400, TH), "WARNING")
        self.assertEqual(hydro.severity(900, TH), "DANGER")
        self.assertEqual(hydro.severity(5000, TH), "EXTREME_DANGER")
        self.assertEqual(hydro.severity(None, TH), "NORMAL")

    def test_trend(self):
        self.assertEqual(hydro.trend(100, [130, 160]), "RISING")
        self.assertEqual(hydro.trend(100, [80, 70]), "FALLING")
        self.assertEqual(hydro.trend(100, [104, 97]), "STEADY")
        self.assertEqual(hydro.trend(1.0, [1.2, 1.3]), "STEADY")      # tiny absolute change on a dry river
        self.assertEqual(hydro.trend(None, [5]), "STEADY")

    def test_thresholds_increase_even_for_flat_record(self):
        th = hydro.thresholds_from([10.0] * 400)
        self.assertLess(th.normal, th.warning)
        self.assertLess(th.warning, th.danger)
        self.assertLess(th.danger, th.extreme)

    def test_percentile(self):
        self.assertEqual(hydro.percentile([1, 2, 3, 4, 5], 50), 3)
        self.assertAlmostEqual(hydro.percentile([0, 10], 90), 9)

    def test_twenty_gauges_have_cells_and_thresholds(self):
        cells = json.loads((Path(__file__).resolve().parent.parent / "app" / "data" / "gauges.json").read_text())
        self.assertEqual(len(hydro.GAUGES), 20)
        self.assertEqual(set(cells), set(hydro.BY_ID))
        used = set()
        for gid, c in cells.items():
            self.assertLess(c["normal"], c["warning"], gid)
            self.assertLess(c["warning"], c["danger"], gid)
            self.assertLess(c["danger"], c["extreme"], gid)
            self.assertNotIn((c["cell_lat"], c["cell_lon"]), used, f"{gid} shares a GloFAS cell")
            used.add((c["cell_lat"], c["cell_lon"]))

    def test_india_grid_covers_the_country(self):
        pts = hydro.grid_points()
        self.assertEqual(len(pts), 11 * 12)
        self.assertTrue(any(la <= 8 for la, _ in pts) and any(la >= 34 for la, _ in pts))
        self.assertTrue(any(lo <= 68 for _, lo in pts) and any(lo >= 96 for _, lo in pts))

    def test_india_watch_keeps_seas_drops_neighbours(self):
        self.assertTrue(hydro.in_india_watch(21.0, 78.0))       # Nagpur
        self.assertTrue(hydro.in_india_watch(15.0, 87.0))       # Bay of Bengal
        self.assertTrue(hydro.in_india_watch(12.0, 93.0))       # Andaman Sea
        self.assertFalse(hydro.in_india_watch(30.0, 87.0))      # Tibet
        self.assertFalse(hydro.in_india_watch(27.0, 66.0))      # Pakistan
        outer = hydro.grid_points(hydro.OUTER_GRID)
        self.assertEqual(len(outer), 16 * 22)

    def test_google_mapping(self):
        self.assertEqual(hydro.GOOGLE_SEVERITY["EXTREME"], "EXTREME_DANGER")
        self.assertEqual(hydro.GOOGLE_TREND["RISE"], "RISING")


class ScenarioPresetTests(unittest.TestCase):
    def test_ids_unique_and_live_first(self):
        self.assertEqual(sc.SCENARIOS[0].id, "live")
        self.assertEqual(len(sc.BY_ID), len(sc.SCENARIOS))
        self.assertEqual(len(sc.ARCHIVE), 5)

    def test_archive_geometry_is_inside_its_region(self):
        for s in sc.ARCHIVE:
            w, so, e, n = s.bbox
            self.assertTrue(w < e and so < n, s.id)
            for h in s.hazards:
                for lat, lon in h.polygon:
                    self.assertTrue(so - 0.1 <= lat <= n + 0.1 and w - 0.1 <= lon <= e + 0.1, (s.id, h.name))
            for name, (lat, lon), _, cap in s.shelters:
                self.assertTrue(so <= lat <= n and w <= lon <= e, (s.id, name))
                self.assertGreater(cap, 0)

    def test_demo_shelters_are_not_inside_their_own_hazard_zones(self):
        for s in sc.ARCHIVE:
            for name, loc, _, _ in s.shelters:
                for h in s.hazards:
                    self.assertFalse(point_in_polygon(loc, h.polygon), (s.id, name, h.name))

    def test_times_parse_and_chapters_ordered(self):
        for s in sc.ARCHIVE:
            self.assertTrue(s.default_at, s.id)
            datetime.fromisoformat(s.default_at.replace("Z", "+00:00"))
            if s.hazards:
                datetime.fromisoformat(s.declared_at.replace("Z", "+00:00"))
            times = [datetime.fromisoformat(c[0]) for c in s.chapters]
            self.assertEqual(times, sorted(times), s.id)
            self.assertEqual(len(s.chapters), 5, s.id)

    def test_river_names_unique_across_scenarios(self):
        # river_points.name is unique in the database, so presets must not reuse Michaung's names.
        names = [r[0] for s in sc.ARCHIVE for r in s.rivers]
        michaung = {"Adyar (Saidapet)", "Cooum (Chetpet)", "Kosasthalaiyar (Ennore)", "Pallikaranai marsh inflow"}
        self.assertEqual(len(names), len(set(names)))
        self.assertFalse(michaung & set(names))


if __name__ == "__main__":
    unittest.main()
