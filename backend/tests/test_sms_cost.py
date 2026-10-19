import unittest

from app.core import sms_cost as sc


class SmsCostTest(unittest.TestCase):
    def test_english_fits_160(self):
        self.assertEqual(sc.encoding("Go to Ananda Bhavan now."), "GSM-7")
        self.assertEqual(sc.parts("x" * 160), 1)
        self.assertEqual(sc.parts("x" * 161), 2)
        self.assertEqual(sc.parts("x" * 306), 2)
        self.assertEqual(sc.parts("x" * 307), 3)

    def test_tamil_is_ucs2_70(self):
        t = "உடனே வெளியேறுங்கள்"
        self.assertEqual(sc.encoding(t), "UCS-2")
        self.assertEqual(sc.parts("அ" * 70), 1)
        self.assertEqual(sc.parts("அ" * 71), 2)
        self.assertEqual(sc.parts("₹ fee"), 1)                       # rupee sign forces UCS-2 but still short

    def test_extension_chars_count_double(self):
        self.assertEqual(sc.parts("[" * 80), 1)
        self.assertEqual(sc.parts("[" * 81), 2)

    def test_android_limit_dominates_big_batches(self):
        self.assertLess(sc.send_minutes(20), 2)
        self.assertGreaterEqual(sc.send_minutes(100), 90)           # 4 windows of 30 at the default limit
        self.assertLess(sc.send_minutes(100, per_30min=0), 5)       # limit raised: the phone's own speed
        self.assertLess(sc.send_minutes(100, gateways=4), sc.send_minutes(100))


if __name__ == "__main__":
    unittest.main()
