"""Prevent duplicate use of liquidity and keep the model-search audit paired."""

import unittest

import numpy as np

from delivery_minutes import submit_and_match
from selection_check import null_test


class CapacityTests(unittest.TestCase):
    def test_missing_prior_volume_never_fills(self):
        qty = {1: 4, 2: -4}
        self.assertFalse(list(submit_and_match(qty, {}, {1: 4, 2: 4})))
        self.assertEqual(qty, {1: 4, 2: -4})

    def test_sparse_next_minute_preserves_pair(self):
        qty = {-1: 5, 0: 6, 2100: -11}
        history = {-1: 4, 0: 6, 2100: 9}
        current = {-1: 1, 0: 5, 2100: 11}
        self.assertEqual(list(submit_and_match(qty, history, current)), [(-1, 2100, 1), (0, 2100, 5)])
        self.assertEqual(qty, {-1: 4, 0: 1, 2100: -5})
        self.assertEqual(sum(qty.values()), 0)
        self.assertEqual(current[2100], 11)

    def test_no_recycling_thin_leg(self):
        qty = {0: 8, -1: 8, 2100: -16}
        tr = list(submit_and_match(qty, {0: 8, -1: 8, 2100: 16}, {0: 8, -1: 8, 2100: 9}))
        self.assertEqual(sum(n for _, _, n in tr), 9)
        self.assertEqual(qty[2100], -7)

    def test_identical_series_have_no_search_penalty(self):
        a = np.array([-1.0, 0, 1, 3.0, -1, 0, 1, 0])
        b = null_test(np.column_stack((a, a)), 0, 2, reps=500)
        self.assertEqual(b["one_sided"], b["search_adjusted"])
        self.assertEqual(b["family_max"], b["one_sided"])

    def test_adjusted_cannot_favour_the_winner(self):
        x = np.random.default_rng(42).normal(size=(22, 7))
        p = null_test(x, 0, 3, reps=500)
        self.assertGreaterEqual(p["search_adjusted"], p["one_sided"])
        self.assertEqual(p, null_test(x, 0, 3, reps=500))
