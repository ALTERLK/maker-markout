import unittest

from replication import summarise


class Replication(unittest.TestCase):
    def test_paired_days(self):
        a = [dict(day=i, net=i, entry_value=100.0) for i in (-1, 0, 1, 2)]
        b = [dict(day=i, net=-i, entry_value=100.0) for i in (-1, 0, 1, 2)]
        r = summarise([a, b], reps=100)
        self.assertEqual(r["net_bp"], [50.0, -50.0])
        self.assertEqual(r["date_interval_bp"], [0.0, 0.0])
        self.assertEqual(r["without_best_date_bp"], [0.0, -100.0])
        self.assertFalse(r["both_positive"])
        with self.assertRaises(ValueError):
            summarise([a, b[::-1]])

    def test_empty_date_draws(self):
        a = [dict(day=i, net=i, entry_value=i) for i in (0, 1)]
        r = summarise([a, a], reps=100)
        self.assertTrue(r["empty_draws"] > 0)
        self.assertTrue(r["both_positive"])
        self.assertEqual(r["without_best_date_bp"], [None, None])
