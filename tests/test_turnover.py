"""Guard against a cost comparison that moves the posts for one method."""

import unittest
from datetime import date
from types import SimpleNamespace

from carry_data import offset
from delivery_model import choose
from delivery_panel import PERP
from turnover_check import attribution, slower


class TurnoverTests(unittest.TestCase):
    def test_scaled_estimate_leaves_original_unchanged(self):
        original = {100: 0.0, 200: -3.0, 300: 40.0}
        self.assertEqual(slower(original, True, 0.8), ("weekly", {100: 0.0, 200: -3 * 0.8, 300: 32}))
        self.assertEqual(original[300], 40)
        with self.assertRaises(ValueError):
            slower(original, False, 1.1)

    def test_monday_restriction_allows_compulsory_roll(self):
        day = offset(date(2025, 1, 7))
        future = day + 40
        venue = SimpleNamespace(menu=lambda d: [future])

        def cost(k):
            return 7 if k == PERP else 10

        estimate = slower({future: 100}, True, 1.0)
        self.assertEqual(choose(venue, day, PERP, estimate, cost), PERP)
        self.assertEqual(choose(venue, day, day + 3, estimate, cost), future)
        self.assertEqual(choose(venue, day - 1, PERP, estimate, cost), future)

    def test_proportional_rebate_and_net_identity(self):
        a = dict(fees=3, slip=2, basis=8, funding=2, net=5)
        b = dict(fees=7, slip=4, basis=14, funding=0, net=3)
        r = attribution(a, b)
        self.assertEqual(r["parity_cost_fraction"], round(4 / 6, 6))
        self.assertEqual(r["net_gap_at_half_cost"], -1)
        self.assertIsNone(attribution(a, a)["parity_cost_fraction"])
        with self.assertRaises(ValueError):
            attribution({**a, "net": 11}, b)
