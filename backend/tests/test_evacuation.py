import unittest
from datetime import datetime, timedelta, timezone

from app.core import evacuation as ev

NOW = datetime(2023, 12, 3, 12, 0, tzinfo=timezone.utc)


def series(past_mm=0.0, future=()):
    """24 dry/wet past hours, then the given future hourly rain."""
    hs = [ev.Hour(NOW - timedelta(hours=23 - i), past_mm) for i in range(24)]
    hs += [ev.Hour(NOW + timedelta(hours=i + 1), mm, g) for i, (mm, g) in enumerate(future)]
    return hs


class EvacuationTest(unittest.TestCase):
    def test_dry_forecast_needs_nothing(self):
        o = ev.decide(ev.project(series(0, [(0, 10)] * 24), NOW), NOW)
        self.assertEqual(o.level, "NONE")
        self.assertIsNone(o.impact_at)

    def test_heavy_rain_soon_means_evacuate(self):
        # 30 mm/h for 6 h + gales: extremely heavy within a few hours
        o = ev.decide(ev.project(series(2, [(30, 100)] * 8 + [(0, 0)] * 16), NOW), NOW)
        self.assertEqual(o.level, "EVACUATE")
        self.assertTrue(NOW < o.impact_at <= NOW + timedelta(hours=6))
        self.assertTrue(any("forecast reaches SEVERE" in r for r in o.reasons))

    def test_far_off_rain_is_a_watch_or_warning(self):
        o = ev.decide(ev.project(series(0, [(0, 0)] * 14 + [(25, 70)] * 10), NOW), NOW)
        self.assertIn(o.level, ("WATCH", "WARNING"))
        self.assertGreater(o.high_at, NOW + timedelta(hours=6))

    def test_already_severe_zone_is_evacuate_now(self):
        o = ev.decide(ev.project(series(0, [(0, 0)] * 24), NOW), NOW, zone_severity=0.8)
        self.assertEqual(o.level, "EVACUATE")
        self.assertEqual(o.impact_at, NOW)

    def test_river_forecast_raises_the_score(self):
        rain = series(5, [(5, 20)] * 24)
        dry = ev.project(rain, NOW)
        wet = ev.project(rain, NOW, [ev.RiverDay(NOW.replace(hour=0) + timedelta(days=1), 8.0, "Adyar", 1500)])
        self.assertGreater(wet[-1].score, dry[-1].score)
        self.assertTrue(any("Adyar forecast 8.0x" in r for r in wet[-1].reasons))

    def test_leave_by_and_vulnerable_get_an_extra_hour(self):
        impact = NOW + timedelta(hours=5)
        lb = ev.leave_by(impact, 20 * 60, False, NOW)
        lbv = ev.leave_by(impact, 20 * 60, True, NOW)
        self.assertEqual(lb, impact - timedelta(minutes=20 + 45))
        self.assertEqual(lb - lbv, timedelta(hours=1))
        self.assertEqual(ev.leave_by(NOW + timedelta(minutes=30), 3600, True, NOW), NOW)     # leave now

    def test_vulnerable_households_are_told_first(self):
        lb = NOW + timedelta(hours=3)
        self.assertEqual(ev.wave_time(NOW, True, lb), NOW)
        self.assertEqual(ev.wave_time(NOW, False, lb), NOW + ev.WAVE_GAP)
        self.assertEqual(ev.wave_time(NOW, False, NOW + timedelta(minutes=5)), NOW)          # no time to wait


if __name__ == "__main__":
    unittest.main()
