import unittest
from datetime import datetime, timezone

from app.core import wire
from app.core.wire_explain import explain, explain_reply

T = datetime(2023, 12, 4, 6, 0, tzinfo=timezone.utc)


class ExplainTest(unittest.TestCase):
    def test_help_packet_by_sms(self):
        u = wire.Uplink(seq=7, fixes=[wire.Fix(T, 12.9745, 80.2205)], battery_pct=22, sos=True, note="[trapped] 3 people")
        text = wire.uplink_sms(u)[0]
        out = explain(text)
        self.assertIn("app packet #7", out)
        self.assertIn("HELP “[trapped] 3 people”", out)
        self.assertIn("battery 22 %", out)
        self.assertIn("1 location fix", out)

    def test_receipt_route_and_emergency(self):
        self.assertIn("packet #6 arrived", explain("S2A AQYC"))
        r = wire.route_sms(116, 530, "road flooded", [[80.22, 12.97], [80.23, 12.98]])
        self.assertIn("shelter #116, 0.5 km", explain(r))
        self.assertIn("emergency declared", explain(wire.emergency_sms(3, "cyclone", "Cyclone Michaung")))

    def test_plain_text_and_joined_replies(self):
        self.assertIsNone(explain("HELP water inside house"))
        both = "S2A AQYC | " + wire.route_sms(5, 2400, "update", [[80.2, 12.9], [80.21, 12.91]])
        self.assertEqual(explain_reply(both).count(" | "), 1)
        self.assertEqual(explain("S2 !!!"), "Wire text that could not be read")


if __name__ == "__main__":
    unittest.main()
