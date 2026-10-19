import unittest

from app.core import dispatch as d
from app.core.geo import haversine_m


def travel(team, task):
    dist = haversine_m((team.lat, team.lon), (task.lat, task.lon))
    return dist, d.straight_travel(team, task, dist)


class DispatchTest(unittest.TestCase):
    task = d.TaskIn(1, 13.000, 80.200, people=4, priority=100)

    def team(self, i, kind="boat", lat=13.005, lon=80.200, cap=6, status="available", held=(), age=60):
        return d.TeamIn(i, f"T{i}", kind, cap, status, lat, lon, age, list(held))

    def test_nearest_free_team_first(self):
        near, far = self.team(1, lat=13.004), self.team(2, lat=13.030)
        r = d.rank(self.task, [far, near], travel)
        self.assertEqual([s.team_id for s in r], [1, 2])
        self.assertIn("seats ✓", r[0].reasons[-1])

    def test_vehicle_never_suggested_into_flood(self):
        flooded = d.TaskIn(1, 13.0, 80.2, people=2, flooded=True)
        car, boat = self.team(1, kind="vehicle", lat=13.001), self.team(2, kind="boat", lat=13.02)
        r = d.rank(flooded, [car, boat], travel)
        self.assertEqual(r[0].team_id, 2)
        self.assertFalse(r[1].ok)
        self.assertIn("cannot drive into the flooded area", r[1].reasons)

    def test_off_duty_and_sos_left_out(self):
        r = d.rank(self.task, [self.team(1, status="off_duty"), self.team(2, status="sos"), self.team(3)], travel)
        self.assertEqual([s.team_id for s in r], [3])

    def test_busy_team_waits_its_turn(self):
        busy_near = self.team(1, lat=13.001, held=["en_route"])
        free_far = self.team(2, lat=13.02)
        r = d.rank(self.task, [busy_near, free_far], travel)
        self.assertEqual(r[0].team_id, 2)                    # 20 min busy > ~10 min of extra boat travel
        self.assertIn("busy: free in ~20 min", r[1].reasons)

    def test_extra_trips_cost_round_trips(self):
        big = d.TaskIn(1, 13.0, 80.2, people=10)
        small, large = self.team(1, cap=4, lat=13.004), self.team(2, cap=12, lat=13.006)
        r = d.rank(big, [small, large], travel)
        self.assertEqual(r[0].team_id, 2)
        self.assertEqual(r[1].trips, 3)

    def test_medical_team_preferred_for_medical_need(self):
        med = d.TaskIn(1, 13.0, 80.2, people=1, medical=True)
        foot, medic = self.team(1, kind="foot", lat=13.002), self.team(2, kind="medical", lat=13.004)
        r = d.rank(med, [foot, medic], travel)
        self.assertEqual(r[0].team_id, 2)

    def test_unknown_or_stale_position_ranks_lower(self):
        unknown = d.TeamIn(1, "U", "boat", 6, "available")
        stale = self.team(2, lat=13.004, age=40 * 60)
        fresh = self.team(3, lat=13.006)
        r = d.rank(self.task, [unknown, stale, fresh], travel)
        self.assertEqual([s.team_id for s in r], [3, 2, 1])

    def test_plan_gives_each_team_one_task_at_a_time(self):
        t1 = d.TaskIn(1, 13.000, 80.2, people=2, priority=200)
        t2 = d.TaskIn(2, 13.001, 80.2, people=2, priority=100)
        a, b = self.team(1, lat=13.0005), self.team(2, lat=13.01)
        p = d.plan([t2, t1], [a, b], travel)
        self.assertEqual([(task.id, s.team_id) for task, s in p], [(1, 1), (2, 2)])
        # a team far away loses to the first team finishing its task (20 min) and coming over
        p = d.plan([t2, t1], [a, self.team(2, lat=13.05)], travel)
        self.assertEqual([(task.id, s.team_id) for task, s in p], [(1, 1), (2, 1)])
        self.assertIn("busy: free in ~20 min", p[1][1].reasons)

    def test_no_route_is_not_suggested(self):
        r = d.rank(self.task, [self.team(1)], lambda team, task: None)
        self.assertFalse(r[0].ok)
        self.assertIn("no safe route", r[0].reasons)


if __name__ == "__main__":
    unittest.main()
