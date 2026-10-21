"""Wire v1 codec: round trips, sizes, SMS limits and fixed test vectors (the Flutter codec must
produce exactly these bytes, see docs/WIRE_PROTOCOL.md)."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.core import wire as w  # noqa: E402

T0 = datetime(2023, 12, 4, 3, 0, tzinfo=timezone.utc)


def fixes(n, step_min=15):
    return [w.Fix(T0 + timedelta(minutes=step_min * i), 12.9716 + 0.002 * i, 80.2209 - 0.0015 * i) for i in range(n)]


class PrimitiveTests(unittest.TestCase):
    def test_zigzag(self):
        for n in (0, -1, 1, -2, 2, 123456, -123456, 2 ** 40, -(2 ** 40)):
            self.assertEqual(w.unzigzag(w.zigzag(n)), n)
        self.assertEqual([w.zigzag(x) for x in (0, -1, 1, -2)], [0, 1, 2, 3])

    def test_varint(self):
        for n in (0, 1, 127, 128, 300, 2 ** 31, 2 ** 56):
            out = bytearray()
            w.put_varint(out, n)
            self.assertEqual(w.Reader(bytes(out)).varint(), n)
        out = bytearray()
        w.put_varint(out, 300)
        self.assertEqual(bytes(out), b"\xac\x02")

    def test_polyline_matches_google_reference(self):
        pts = [[-120.2, 38.5], [-120.95, 40.7], [-126.453, 43.252]]
        self.assertEqual(w.encode_polyline(pts), "_p~iF~ps|U_ulLnnqC_mqNvxq`@")
        back = w.decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@")
        for a, b in zip(back, pts):
            self.assertAlmostEqual(a[0], b[0], places=5)
            self.assertAlmostEqual(a[1], b[1], places=5)


class UplinkTests(unittest.TestCase):
    def test_round_trip_keeps_everything(self):
        u = w.Uplink(seq=7, fixes=fixes(20), battery_pct=42, sos=True, note="water at chest level", state_v=3)
        d = w.decode_uplink(w.encode_uplink(u))
        self.assertEqual((d.seq, d.battery_pct, d.sos, d.safe, d.note, d.state_v), (7, 42, True, False, "water at chest level", 3))
        self.assertEqual(len(d.fixes), 20)
        for a, b in zip(d.fixes, u.fixes):
            self.assertEqual(a.at, b.at)
            self.assertAlmostEqual(a.lat, b.lat, places=5)
            self.assertAlmostEqual(a.lon, b.lon, places=5)

    def test_twenty_fixes_fit_in_one_sms_worth_of_bytes(self):
        b = w.encode_uplink(w.Uplink(seq=1, fixes=fixes(20), battery_pct=50))
        self.assertLess(len(b), 140)                    # JSON for the same fixes is ~2.2 KB

    def test_fixed_vector(self):
        u = w.Uplink(seq=1, fixes=fixes(2), battery_pct=42, state_v=0)
        self.assertEqual(w.b64e(w.encode_uplink(u)), "AQABACoCsL-FO5CsngGUodMHhAeQA6sC")

    def test_unknown_battery_and_shelter_flag(self):
        d = w.decode_uplink(w.encode_uplink(w.Uplink(seq=2, fixes=[], at_shelter=31, safe=True)))
        self.assertIsNone(d.battery_pct)
        self.assertEqual((d.at_shelter, d.safe, d.fixes), (31, True, []))

    def test_garbage_is_rejected(self):
        for bad in (b"", b"\x02\x00", b"\x01\x00\x01\x00\x32\x05", b"\x01\x08\x01\x00\x32\x00\x7f"):
            with self.assertRaises(w.WireError):
                w.decode_uplink(bad)

    def test_sms_split_each_text_fits_and_decodes(self):
        u = w.Uplink(seq=10, fixes=fixes(60), battery_pct=20, sos=True, note="help")
        texts = w.uplink_sms(u)
        self.assertGreater(len(texts), 1)
        got = []
        for i, t in enumerate(texts):
            self.assertLessEqual(len(t), w.SMS_MAX)
            d = w.decode_uplink(w.b64d(t[len(w.SMS_UP_PREFIX):]))
            self.assertEqual(d.seq, 10 + i)
            self.assertEqual(d.sos, i == len(texts) - 1)    # flags ride on the newest text only
            got += d.fixes
        self.assertEqual(len(got), 60)


class ReportTests(unittest.TestCase):
    """REPORT flag (16): a survivor report of what the person sees, at the last fix."""

    def test_fixed_vectors(self):
        u = w.Uplink(seq=9, fixes=fixes(2), battery_pct=63, report=1, report_people=3, note="Velachery main rd waist deep")
        self.assertEqual(w.b64e(w.encode_uplink(u)),
                         "ARgJAD8CsL-FO5CsngGUodMHhAeQA6sCHFZlbGFjaGVyeSBtYWluIHJkIHdhaXN0IGRlZXABAw")
        self.assertEqual(w.b64e(w.encode_uplink(w.Uplink(seq=10, fixes=fixes(1), report=7))), "ARAKAH8BsL-FO5CsngGUodMHBwA")

    def test_round_trip_with_sos(self):
        d = w.decode_uplink(w.encode_uplink(w.Uplink(seq=9, fixes=fixes(2), report=2, report_people=12, sos=True, note="x")))
        self.assertEqual((d.report, d.report_people, d.sos, d.note), (2, 12, True, "x"))
        self.assertEqual(w.REPORT_KINDS[d.report], "landslide")

    def test_report_rides_on_last_sms(self):
        texts = w.uplink_sms(w.Uplink(seq=1, fixes=fixes(60), report=1, report_people=2))
        decoded = [w.decode_uplink(w.b64d(t[len(w.SMS_UP_PREFIX):])) for t in texts]
        self.assertEqual([d.report for d in decoded], [None] * (len(texts) - 1) + [1])

    def test_bad_report_rejected(self):
        with self.assertRaises(w.WireError):
            w.decode_uplink(bytes([1, 16, 1, 0, 127, 0, 0, 0]))       # kind 0 is not a report


class EmergencySmsTests(unittest.TestCase):
    def test_fixed_vectors_and_round_trip(self):
        t = w.emergency_sms(3, "cyclone", "Cyclone Michaung - Chennai (DEMO replay)")
        self.assertEqual(t, "S2E AQMBQ3ljbG9uZSBNaWNoYXVuZyAtIENoZW5uYWkgKERFTU8gcmVwbGF5KQ")
        self.assertLessEqual(len(t), w.SMS_MAX)
        e = w.parse_emergency_sms(t)
        self.assertEqual((e.emergency_id, e.kind, e.name), (3, "cyclone", "Cyclone Michaung - Chennai (DEMO replay)"))
        # Non-ASCII becomes "?", the name is cut at 40 bytes.
        self.assertEqual(w.emergency_sms(12, "flood", "Wayanad landslides — Kerala"), "S2E AQwCV2F5YW5hZCBsYW5kc2xpZGVzIC0gS2VyYWxh")
        self.assertEqual(len(w.parse_emergency_sms(w.emergency_sms(1, "flood", "x" * 90)).name), w.MAX_EM_NAME)

    def test_emergency_over_vectors(self):
        self.assertEqual((w.end_sms(91), w.end_sms(300)), ("S2X AVs", "S2X AawC"))
        self.assertEqual(w.parse_end_sms("S2X AawC"), 300)
        with self.assertRaises(w.WireError):
            w.parse_end_sms("S2E AVs")

    def test_rescue_uplink_vectors(self):
        t = datetime(2026, 10, 19, 6, 0, tzinfo=timezone.utc)
        cases = [
            (w.Uplink(seq=7, fixes=[w.Fix(t, 12.96926, 77.507404)], battery_pct=64, reply=2, reply_reason=4, reply_people=3),
             "S2 ASAHAEAB4KGnZryongGokbIHAgQDAA"),
            (w.Uplink(seq=8, reply=1, reply_task=45), "S2 ASAIAH8AAQAALQ"),
            (w.Uplink(seq=9, msg="We are on the roof of the blue house"),
             "S2 AUAJAH8AJFdlIGFyZSBvbiB0aGUgcm9vZiBvZiB0aGUgYmx1ZSBob3VzZQA"),
            (w.Uplink(seq=3, fixes=[w.Fix(t, 12.96, 77.51)], battery_pct=80, action=4, action_task=45, action_count=4, action_place=116),
             "S2 AYADAFAB4KGnZoCangGwlbIHBC0EdAA"),
            (w.Uplink(seq=4, action=6, action_task=45, action_reason=1, note="nobody at the house"),
             "S2 AYgEAH8AE25vYm9keSBhdCB0aGUgaG91c2UGLQAAAQ"),
            (w.Uplink(seq=5, msg="Need water for 20", msg_task=0), "S2 AUAFAH8AEU5lZWQgd2F0ZXIgZm9yIDIwAA"),
        ]
        for u, sms in cases:
            self.assertEqual(w.uplink_sms(u), [sms])
            d = w.decode_uplink(w.b64d(sms[3:]))
            self.assertEqual(w.encode_uplink(d), w.encode_uplink(u))
        d = w.decode_uplink(w.b64d("ASAHAEAB4KGnZryongGokbIHAgQDAA"))
        self.assertEqual((d.reply, d.reply_reason, d.reply_people), (2, 4, 3))
        d = w.decode_uplink(w.b64d("AYgEAH8AE25vYm9keSBhdCB0aGUgaG91c2UGLQAAAQ"))
        self.assertEqual((d.action, d.action_task, d.action_reason, d.note), (6, 45, 1, "nobody at the house"))

    def test_rescue_uplink_flags_ride_on_last_text(self):
        t = datetime(2026, 10, 19, 6, 0, tzinfo=timezone.utc)
        u = w.Uplink(seq=20, fixes=[w.Fix(t + timedelta(minutes=i), 12.9 + i * 0.001, 77.5) for i in range(60)],
                     reply=4, reply_reason=1, msg="cannot see you", action=None)
        texts = w.uplink_sms(u)
        self.assertGreater(len(texts), 1)
        last = w.decode_uplink(w.b64d(texts[-1][3:]))
        self.assertEqual((last.reply, last.msg), (4, "cannot see you"))
        self.assertIsNone(w.decode_uplink(w.b64d(texts[0][3:])).reply)

    def test_rescue_downlink_vectors(self):
        self.assertEqual(w.task_sms(45, "assigned", None, 640, "NDRF Boat 3"), "S2T AS0CAEBORFJGIEJvYXQgMw")
        self.assertEqual(w.task_sms(45, "awaiting_confirm", "confirm", 0, "NDRF Boat 3"), "S2T AS0GAQBORFJGIEJvYXQgMw")
        self.assertEqual(w.task_sms(1234, "searching", "see_team", 12345, "Team Alpha"), "S2T AdIJBQLSCVRlYW0gQWxwaGE")
        t = w.parse_task_sms("S2T AdIJBQLSCVRlYW0gQWxwaGE")
        self.assertEqual((t.task_id, t.status, t.question, t.team_distance_m, t.team), (1234, "searching", "see_team", 12340, "Team Alpha"))  # 1234.5 rounds half-even
        self.assertEqual(w.msg_sms(45, 7, "team", "Boat 3", "We are 5 min away, stay on the roof"),
                         "S2M AS0HAQZCb2F0IDNXZSBhcmUgNSBtaW4gYXdheSwgc3RheSBvbiB0aGUgcm9vZg")
        long = w.msg_sms(45, 8, "cc", "Command", "x" * 300)
        self.assertLessEqual(len(long), w.SMS_MAX)
        m = w.parse_msg_sms(long)
        self.assertEqual((m.task_id, m.msg_id, m.sender, m.name), (45, 8, "cc", "Command"))
        self.assertEqual(m.text, "x" * 105)
        ta = w.msg_sms(45, 9, "citizen", "தன்", "கூரை" * 40)
        self.assertLessEqual(len(ta), w.SMS_MAX)
        self.assertNotIn("�", w.parse_msg_sms(ta).text)          # never cut inside a character
        self.assertEqual(w.assign_sms(45, "cluster", 125, 12.96926, 77.507404, 3, "tanmay +2"), "S2K AS0AfbyongGokbIHA3Rhbm1heSArMg")
        a = w.parse_assign_sms("S2K AS0AfbyongGokbIHA3Rhbm1heSArMg")
        self.assertEqual((a.task_id, a.kind, a.priority, a.lat, a.lon, a.people, a.label), (45, "cluster", 125, 12.96926, 77.5074, 3, "tanmay +2"))  # 1e-5 degree = 1.1 m

    def test_ack_sms_vectors(self):
        self.assertEqual(w.ack_sms(6, w.F_SAFE), "S2A AQYC")
        self.assertEqual(w.ack_sms(300, w.F_SOS | w.F_NOTE | w.F_REPORT), "S2A AawCGQ")
        a = w.parse_ack_sms("S2A AawCGQ")
        self.assertEqual((a.seq, a.flags), (300, 25))
        with self.assertRaises(w.WireError):
            w.parse_ack_sms("S2R AQYC")


class DownlinkTests(unittest.TestCase):
    def test_route_sms_fits_and_keeps_ends(self):
        line = [[80.2209 + 0.0001 * i, 12.9716 + 0.00012 * i + 0.0003 * (i % 3)] for i in range(400)]
        t = w.route_sms(12, 2430, "road flooded", line)
        self.assertLessEqual(len(t), w.SMS_MAX)
        r = w.parse_route_sms(t)
        self.assertEqual((r.shelter_id, r.distance_m, r.reason), (12, 2430, "road flooded"))
        self.assertAlmostEqual(r.coords[0][0], line[0][0], places=5)
        self.assertAlmostEqual(r.coords[-1][1], line[-1][1], places=5)

    def test_simplify_drops_straight_points(self):
        self.assertEqual(len(w.simplify([[80.0, 13.0], [80.001, 13.0], [80.002, 13.0]], 5)), 2)


class PingPolicyTests(unittest.TestCase):
    def test_risk_reports_often_safe_rarely_low_battery_stretches(self):
        self.assertEqual(w.next_ping_s("RESCUE", True, False, 80), 120)
        self.assertEqual(w.next_ping_s("OK", True, False, 80), 300)
        self.assertEqual(w.next_ping_s("OK", False, False, 80), 900)
        self.assertEqual(w.next_ping_s("OK", False, True, 80), 1800)
        self.assertEqual(w.next_ping_s("OK", True, False, 10), 900)


if __name__ == "__main__":
    unittest.main()
