"""Tests for the core algorithms. Run with:  python -m unittest discover -s tests"""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.core import allocator as al  # noqa: E402
from app.core import sms  # noqa: E402
from app.core import stranded as st  # noqa: E402
from app.core.geo import haversine_m, point_in_polygon  # noqa: E402
from app.core.reconciliation import reconcile  # noqa: E402

NOW = datetime(2023, 12, 4, 12, 0, tzinfo=timezone.utc)
VELACHERY = (12.9791, 80.2209)
# A rough box around Velachery as a severe flood zone
FLOOD = st.HazardZone("Z1", [(12.970, 80.210), (12.970, 80.232), (12.990, 80.232), (12.990, 80.210)], 0.9)


class GeoTests(unittest.TestCase):
    def test_haversine_known_distance(self):
        # Chennai Central to Chennai airport is ~14.5 km straight-line
        d = haversine_m((13.0827, 80.2752), (12.9941, 80.1709))
        self.assertTrue(14_000 < d < 15_000, d)

    def test_point_in_polygon(self):
        self.assertTrue(point_in_polygon(VELACHERY, FLOOD.polygon))
        self.assertFalse(point_in_polygon((13.08, 80.27), FLOOD.polygon))


class AllocatorTests(unittest.TestCase):
    def setUp(self):
        self.near = al.Shelter("S-near", (12.981, 80.222), capacity=10)
        self.far = al.Shelter("S-far", (12.995, 80.240), capacity=100)

    def test_group_is_never_split(self):
        units = [al.Unit("fam", VELACHERY, size=6), al.Unit("solo", VELACHERY, size=5)]
        r = al.allocate(units, [self.near, self.far])
        self.assertIsNotNone(r.assignments["fam"].shelter_id)
        self.assertIsNotNone(r.assignments["solo"].shelter_id)
        for sid, load in r.load.items():
            cap = {"S-near": 10, "S-far": 100}[sid]
            self.assertLessEqual(load, cap)

    def test_highest_hazard_placed_first(self):
        tiny = al.Shelter("S-tiny", (12.980, 80.221), capacity=3)
        units = [al.Unit("low", VELACHERY, 3, hazard=0.1), al.Unit("high", VELACHERY, 3, hazard=0.9)]
        r = al.allocate(units, [tiny, self.far])
        self.assertEqual(r.assignments["high"].shelter_id, "S-tiny")
        self.assertEqual(r.assignments["low"].shelter_id, "S-far")

    def test_unreachable_shelters_skipped(self):
        def blocked(a, b):
            return None if b == self.near.location else al.straight_line_distance(a, b)
        r = al.allocate([al.Unit("u", VELACHERY, 2)], [self.near, self.far], distance_fn=blocked)
        self.assertEqual(r.assignments["u"].shelter_id, "S-far")

    def test_no_capacity_reported(self):
        r = al.allocate([al.Unit("big", VELACHERY, 500)], [self.near, self.far])
        self.assertIsNone(r.assignments["big"].shelter_id)
        self.assertIn("full", r.assignments["big"].reason)

    def test_rebalance_moves_only_affected_units(self):
        a, b = al.Shelter("A", (12.980, 80.221), 50), al.Shelter("B", (12.990, 80.230), 50)
        units = [al.Unit(f"u{i}", VELACHERY, 2) for i in range(10)]
        first = al.allocate(units, [a, b])
        prev = {k: v.shelter_id for k, v in first.assignments.items()}
        a.open = False   # shelter A closes (e.g. flooded)
        second = al.rebalance(units, [a, b], prev)
        moved = {u for u, s in prev.items() if s == "A"}
        self.assertEqual(set(second.changed), moved)
        self.assertTrue(all(x.shelter_id == "B" for x in second.assignments.values()))

    def test_rebalance_keeps_existing_before_newcomers(self):
        s = al.Shelter("S", (12.980, 80.221), 4)
        old = al.Unit("old", VELACHERY, 4, hazard=0.1)
        new = al.Unit("new", VELACHERY, 4, hazard=0.9)
        r = al.rebalance([old, new], [s], {"old": "S"})
        self.assertEqual(r.assignments["old"].shelter_id, "S")
        self.assertIsNone(r.assignments["new"].shelter_id)

    def test_shelter_in_severe_zone_skipped_while_safe_one_has_room(self):
        flooded = al.Shelter("S-flooded", (12.980, 80.221), 10, hazard=0.9)   # right next door, in the flood
        dry = al.Shelter("S-dry", (12.995, 80.240), 10)                        # further, outside any zone
        r = al.allocate([al.Unit("u", VELACHERY, 4)], [flooded, dry])
        self.assertEqual(r.assignments["u"].shelter_id, "S-dry")

    def test_shelter_in_severe_zone_is_last_resort(self):
        flooded = al.Shelter("S-flooded", (12.980, 80.221), 10, hazard=0.9)
        dry = al.Shelter("S-dry", (12.995, 80.240), 3)
        r = al.allocate([al.Unit("a", VELACHERY, 3), al.Unit("b", VELACHERY, 3)], [flooded, dry])
        placed = {u: a.shelter_id for u, a in r.assignments.items()}
        self.assertEqual(sorted(placed.values()), ["S-dry", "S-flooded"])
        last = next(a for a in r.assignments.values() if a.shelter_id == "S-flooded")
        self.assertIn("last resort", last.reason)

    def test_moderate_zone_shelter_is_penalised_not_excluded(self):
        # Same distance; the one in a MODERATE (0.3) zone loses, but is still usable.
        mild = al.Shelter("A-mild", (12.985, 80.2209), 10, hazard=0.3)
        calm = al.Shelter("B-calm", (12.9732, 80.2209), 10)
        r = al.allocate([al.Unit("u", VELACHERY, 2)], [mild, calm])
        self.assertEqual(r.assignments["u"].shelter_id, "B-calm")
        r = al.allocate([al.Unit("u", VELACHERY, 2)], [mild])
        self.assertEqual(r.assignments["u"].shelter_id, "A-mild")

    def test_rebalance_moves_people_out_of_shelter_that_flooded(self):
        s = al.Shelter("S", (12.980, 80.221), 10)
        dry = al.Shelter("S-dry", (12.995, 80.240), 10)
        units = [al.Unit("u", VELACHERY, 2)]
        s.hazard = 0.8   # a hazard zone is drawn over shelter S after people were sent there
        r = al.rebalance(units, [s, dry], {"u": "S"})
        self.assertEqual(r.assignments["u"].shelter_id, "S-dry")
        self.assertEqual(r.changed, ["u"])

    def test_rebalance_moves_to_much_closer_new_shelter(self):
        far = al.Shelter("far", (13.010, 80.250), 50)                 # ~4.5 km away
        units = [al.Unit("u", VELACHERY, 2)]
        nearby = al.Shelter("nearby", (12.981, 80.222), 50)          # opened later, ~250 m away
        r = al.rebalance(units, [far, nearby], {"u": "far"})
        self.assertEqual(r.assignments["u"].shelter_id, "nearby")
        self.assertIn("closer", r.assignments["u"].reason)

    def test_rebalance_keeps_shelter_when_new_one_only_slightly_closer(self):
        a = al.Shelter("a", (12.990, 80.230), 50)                     # ~1.5 km
        b = al.Shelter("b", (12.986, 80.228), 50)                     # ~1.0 km: closer, but < 40 % and < 500 m
        r = al.rebalance([al.Unit("u", VELACHERY, 2)], [a, b], {"u": "a"})
        self.assertEqual(r.assignments["u"].shelter_id, "a")

    def test_rebalance_no_move_when_closer_shelter_is_full_of_kept_people(self):
        far = al.Shelter("far", (13.010, 80.250), 50)
        nearby = al.Shelter("nearby", (12.981, 80.222), 4)
        units = [al.Unit("kept", VELACHERY, 4), al.Unit("u", VELACHERY, 2)]
        r = al.rebalance(units, [far, nearby], {"kept": "nearby", "u": "far"})
        self.assertEqual(r.assignments["u"].shelter_id, "far")
        self.assertEqual(r.assignments["kept"].shelter_id, "nearby")


class ZoneSweepTests(unittest.TestCase):
    def test_people_inside_severe_zone_get_one_sweep(self):
        people = [person(f"p{i}") for i in range(30)] + [person("home", checked_in=True), person("out", loc=(13.08, 80.27))]
        sw = st.zone_sweeps(people, [FLOOD], {"Z1": "Velachery"})
        self.assertEqual(len(sw), 1)
        self.assertEqual(len(sw[0].person_ids), 30)            # sheltered and outside people not counted
        self.assertEqual(sw[0].teams, 2)                        # 30 people / 25 per team
        self.assertIn("Velachery", sw[0].reasons[0])

    def test_mild_zone_gets_no_sweep_and_severity_ranks(self):
        mild = st.HazardZone("Z2", FLOOD.polygon, 0.2)
        self.assertEqual(st.zone_sweeps([person("a")], [mild]), [])
        far = (13.10, 80.27)
        high = st.HazardZone("Z3", [(13.09, 80.26), (13.09, 80.28), (13.11, 80.28), (13.11, 80.26)], 0.45)
        sw = st.zone_sweeps([person("a"), person("b", loc=far), person("c", loc=far)], [FLOOD, high])
        self.assertEqual([s.zone_id for s in sw], ["Z1", "Z3"])  # 0.9 x 1 person = 0.45 x 2 people: tie, zone id order
        self.assertEqual(sw[0].priority, sw[1].priority)


def person(pid, loc=VELACHERY, ago_min=0, pings=10, battery=80, **kw):
    return st.PersonStatus(pid, loc, NOW - timedelta(minutes=ago_min), ping_count=pings,
                           battery_pct=battery, **kw)


class StrandedTests(unittest.TestCase):
    def test_sos_is_top_priority(self):
        a = st.assess(person("p", sos=True), [FLOOD], NOW)
        self.assertEqual((a.status, a.score), ("RESCUE", 100.0))

    def test_checked_in_is_safe(self):
        a = st.assess(person("p", ago_min=500, checked_in=True), [FLOOD], NOW)
        self.assertEqual(a.status, "SAFE")

    def test_silent_in_severe_flood_zone_needs_rescue(self):
        a = st.assess(person("p", ago_min=120), [FLOOD], NOW)
        self.assertEqual(a.status, "RESCUE", a)

    def test_active_phone_in_flood_zone_is_ok_at_first(self):
        a = st.assess(person("p", ago_min=5), [FLOOD], NOW)
        self.assertEqual(a.status, "WATCH" if a.score >= st.WATCH_THRESHOLD else "OK")
        self.assertNotEqual(a.status, "RESCUE")

    def test_stuck_in_zone_escalates(self):
        a = st.assess(person("p", ago_min=5, dwell_in_hazard_s=5 * 3600), [FLOOD], NOW)
        self.assertEqual(a.status, "RESCUE", a)

    def test_waiting_at_home_a_few_hours_is_watch_not_rescue(self):
        a = st.assess(person("p", ago_min=5, dwell_in_hazard_s=2.5 * 3600), [FLOOD], NOW)
        self.assertEqual(a.status, "WATCH", a)

    def test_silent_outside_hazard_is_watch_not_rescue(self):
        a = st.assess(person("p", loc=(13.08, 80.27), ago_min=120), [FLOOD], NOW)
        self.assertEqual(a.status, "WATCH", a)

    def test_area_outage_lowers_individual_weight(self):
        crowd = [person(f"p{i}", loc=(12.9791 + i * 1e-4, 80.2209), ago_min=60) for i in range(10)]
        alone = st.assess(person("x", ago_min=60), [FLOOD], NOW)
        res = st.assess_all(crowd, [FLOOD], NOW)
        self.assertTrue(all(a.outage_area for a in res.values()))
        self.assertLess(res["p0"].score, alone.score)

    def test_clustering_merges_neighbours_into_one_task(self):
        people = [person(f"a{i}", loc=(12.9791 + i * 5e-4, 80.2209), ago_min=180, pings=1) for i in range(5)]
        people += [person("b0", loc=(12.9850, 80.2300), ago_min=180, pings=1)]
        res = st.assess_all(people, [FLOOD], NOW)
        tasks = st.cluster(people, res)
        self.assertEqual(len(tasks), 2)
        self.assertEqual(tasks[0].people, 5)                 # bigger cluster ranks first
        self.assertGreater(tasks[0].priority, tasks[1].priority)

    def test_dwell_time(self):
        pings = [(NOW - timedelta(minutes=m), VELACHERY) for m in (90, 60, 30, 0)]
        pings.insert(0, (NOW - timedelta(minutes=120), (13.08, 80.27)))   # was outside earlier
        self.assertEqual(st.dwell_time_s(pings, [FLOOD]), 90 * 60)

    def test_sos_reason_never_hidden_and_silence_merged(self):
        silent = [st.Assessment(str(i), 80, "RESCUE", ["last seen inside flood zone (severity 90%)",
                                                         "seen only once, at the start of the emergency",
                                                         f"silent {500 + i} min", "battery was 9% (phone likely dead)"])
                  for i in range(4)]
        sos = st.Assessment("s", 100, "RESCUE", ["SOS pressed"])
        reasons, n_sos = st.task_reasons(silent + [sos])
        self.assertEqual(reasons[0], "SOS pressed")
        self.assertEqual(n_sos, 1)
        self.assertIn("silent up to 8 h ×4", reasons)
        self.assertFalse(any(r.startswith("silent 50") for r in reasons))

    def test_dwell_reasons_merged(self):
        stuck = [st.Assessment(str(i), 70, "RESCUE", [f"stuck in hazard zone for {880 + i} min"]) for i in range(3)]
        self.assertEqual(st.task_reasons(stuck)[0], ["stuck in hazard zone up to 14 h ×3"])

    def test_lone_sos_outranks_silent_family(self):
        fam = [st.PersonStatus(f"f{i}", (12.9791 + i * 1e-5, 80.2209), NOW - timedelta(hours=3), 1) for i in range(5)]
        lone = st.PersonStatus("s", (12.9500, 80.2000), NOW, 3, sos=True)
        people = fam + [lone]
        tasks = st.cluster(people, st.assess_all(people, [FLOOD], NOW))
        self.assertEqual(tasks[0].person_ids, ["s"])
        self.assertEqual(tasks[0].reasons[0], "SOS pressed")

    def test_task_keeps_id_when_people_mostly_same(self):
        old = {7: {"a", "b", "c"}, 9: {"x", "y"}}
        new = [{"x", "y", "z"}, {"a", "b", "c", "d"}]          # both grew a little, order swapped
        self.assertEqual(st.match_tasks(old, new), {0: 9, 1: 7})

    def test_task_split_reuses_old_id_only_once(self):
        old = {7: {"a", "b", "c", "d"}}
        new = [{"a", "b"}, {"c", "d", "e"}]                    # split in two, each holds half
        m = st.match_tasks(old, new)
        self.assertEqual(list(m.values()), [7])                 # id reused once, never twice

    def test_unrelated_task_gets_new_id(self):
        self.assertEqual(st.match_tasks({7: {"a", "b", "c"}}, [{"a", "x", "y", "z"}]), {})


class SmsTests(unittest.TestCase):
    def test_ping_roundtrip(self):
        text = sms.format_ping(12.97912, 80.22091, 42, NOW)
        self.assertLessEqual(len(text), 160)
        c = sms.parse(text)
        self.assertEqual((c.kind, c.battery_pct, c.sent_at), ("PING", 42, NOW))
        self.assertAlmostEqual(c.lat, 12.97912)

    def test_commands(self):
        self.assertEqual(sms.parse("help water rising").kind, "HELP")
        self.assertEqual(sms.parse("help water rising").text, "water rising")
        self.assertEqual(sms.parse("Shelter 600042").pincode, "600042")
        self.assertEqual(sms.parse("safe").kind, "SAFE")
        self.assertEqual(sms.parse("hello").kind, "UNKNOWN")
        self.assertIsNone(sms.reply_for(sms.parse(text := sms.format_ping(1.0, 2.0, 3, NOW))), text)
        self.assertIn("pincode", sms.reply_for(sms.parse("SHELTER")))
        # a keypad phone with no location anywhere is not told "your location is with the team"
        self.assertIn("call this number", sms.reply_for(sms.parse("HELP roof"), located=False))
        self.assertIn("location is with", sms.reply_for(sms.parse("HELP roof")))


class ReconciliationTests(unittest.TestCase):
    def test_counts_and_split_groups(self):
        people = [person("a", checked_in=True), person("b", ago_min=180, pings=1), person("c", marked_safe=True)]
        res = st.assess_all(people, [FLOOD], NOW)
        r = reconcile(res, {"a"}, {"a": "Velachery", "b": "Velachery", "c": "Adyar"},
                      {"a": "fam1", "b": "fam1"})
        self.assertEqual(r.counts["in_shelter"], 1)
        self.assertEqual(r.counts["needs_rescue"], 1)
        self.assertEqual(r.counts["safe_elsewhere"], 1)
        self.assertEqual(r.split_groups, ["fam1"])
        self.assertEqual(r.by_area[0].area, "Velachery")


if __name__ == "__main__":
    unittest.main()
