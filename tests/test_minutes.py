import unittest

from archives import MINUTE, filenames
from minute_stress import children, reference, reprice


class Timing(unittest.TestCase):
    def setUp(self):
        self.panel = {}
        for t in (1, 2):
            for delay in (0, 1):
                self.panel[("coin", "spot", t, delay)] = (100.0, 100.0 + delay * t, 98.0, 102.0, 20.0)
                self.panel[("coin", "perp", t, delay)] = (100.0, 100.0 + delay * t, 98.0, 102.0, 50.0)
        self.orders = {"coin": [(1, 1.0), (2, -1.0)]}

    def test_minutes(self):
        self.assertEqual(len(filenames(MINUTE)), 92)
        self.assertTrue(all("/1m/" in k for k in filenames(MINUTE)))
        self.assertEqual(reference(self.panel, "coin", 2, 1, "spot", "worst_print"), (102.0, 20.0))
        self.assertEqual(reference(self.panel, "coin", 2, -1, "perp", "worst_print"), (98.0, 50.0))

    def test_integer_slices(self):
        orders = list(children([(12, -0.038)], 5))
        self.assertEqual([q for t, i, q in orders], [-0.008, -0.008, -0.008, -0.007, -0.007])
        self.assertAlmostEqual(sum(q for t, i, q in orders), -0.038)
        self.assertEqual(list(children([(3, 0.002)], 5)), [(3, 0, 0.001), (3, 1, 0.001)])
        with self.assertRaises(ValueError):
            list(children([(4, 0.0005)], 5))

    def test_delays_and_signs(self):
        def check(k):
            return reprice(self.orders, self.panel, 10.0, k)

        self.assertEqual(check("vwap")["net"], 9.62)
        self.assertEqual(check("vwap")["volume_share_pct"]["perp"]["max"], 2.0)
        self.assertEqual(check("worst_print")["basis"], -8.0)
        self.assertEqual(check("late_spot")["basis"], 1.0)
        self.assertEqual(check("late_perp")["basis"], -1.0)
        with self.assertRaises(ValueError):
            reprice({"coin": [(1, 1.0)]}, self.panel, 0.0, "vwap")
