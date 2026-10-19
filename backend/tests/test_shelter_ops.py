import unittest
from datetime import datetime, timezone

from app.core import shelter_ops as so


def person(i, age=30, skills=(), verified=(), volunteer=False, busy=False, shifts=0):
    return so.Person(i, f"P{i}", age, set(skills), set(verified), volunteer, busy, None, shifts)


class ShelterOpsTest(unittest.TestCase):
    def test_needs_grow_with_the_crowd(self):
        small, big = so.needs(so.Crowd(20)), so.needs(so.Crowd(400, children=60, elderly=35))
        self.assertEqual(small["food"], 1)
        self.assertEqual(big["food"], 8)                  # 1 per 50
        self.assertEqual(big["childcare"], 4)             # 1 per 15 children
        self.assertEqual(big["elderly"], 4)               # 1 per 10 elderly / disabled
        self.assertEqual(big["medical"], 2)
        self.assertNotIn("childcare", small)              # no children: no child-care corner
        self.assertEqual(so.needs(so.Crowd(0)), {})

    def test_gaps(self):
        self.assertEqual(so.gaps({"food": 3, "medical": 1}, {"food": 1, "medical": 1}), {"food": 2})

    def test_skill_holders_first_minors_never(self):
        role = so.ROLE_BY_KEY["food"]
        ps = [person(1, volunteer=True), person(2, skills=["cook"]), person(3, age=15, skills=["cook"]), person(4, busy=True, skills=["cook"])]
        c = so.candidates(role, ps)
        self.assertEqual([p.id for p, _ in c], [2, 1])
        self.assertEqual(c[0][1], "Cook")
        self.assertEqual(c[1][1], "willing to volunteer")

    def test_medical_needs_a_medical_skill_and_checked_doctors_first(self):
        role = so.ROLE_BY_KEY["medical"]
        ps = [person(1, volunteer=True), person(2, skills=["doctor"]), person(3, skills=["doctor"], verified=["doctor"]),
              person(4, skills=["first_aid"])]
        c = so.candidates(role, ps)
        self.assertEqual([p.id for p, _ in c], [3, 4, 2])   # checked doctor, first aid (no ID needed), unchecked doctor
        self.assertIn("ID not checked", c[2][1])
        self.assertNotIn(1, [p.id for p, _ in c])         # a plain volunteer is never put on the medical post

    def test_fewer_shifts_first(self):
        role = so.ROLE_BY_KEY["cleaning"]
        c = so.candidates(role, [person(1, volunteer=True, shifts=3), person(2, volunteer=True, shifts=0)])
        self.assertEqual(c[0][0].id, 2)

    def test_shift_window_is_4_hours_in_indian_time(self):
        start, end = so.shift_window(datetime(2023, 12, 4, 7, 10, tzinfo=timezone.utc))      # 12:40 IST
        self.assertEqual((start.hour, start.minute), (6, 30))                                 # 12:00 IST
        self.assertEqual((end - start).total_seconds(), 4 * 3600)

    def test_medical_transfers(self):
        t = so.transfers([{"id": 1, "name": "A", "gap": 0, "spare": 2}, {"id": 2, "name": "B", "gap": 1, "spare": 0},
                          {"id": 3, "name": "C", "gap": 2, "spare": 0}])
        self.assertEqual(sum(x["people"] for x in t), 2)
        self.assertEqual(t[0]["to"], 3)


if __name__ == "__main__":
    unittest.main()
