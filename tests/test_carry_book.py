import unittest
from datetime import date

import numpy as np
from test_carry_data import synthetic

from carry import block_interval
from carry_book import (
    Costs,
    combine_books,
    direction,
    drawdown,
    execution,
    run_asset,
    stats,
)
from carry_data import HORIZON, offset
from carry_model import valid_training, windows


def fixed_signal(asset, days=2, forecast=50.0, **kwargs):
    return run_asset(asset, np.arange(2, days + 2), np.full(days, forecast), (38, 0), **kwargs)


class BookTests(unittest.TestCase):
    def test_cross_both_legs_each_way(self):
        # One unit, 100 and 110, each traded twice.
        a = execution(1, 100.0, 110.0, Costs())
        b = execution(-1, 100.0, 110.0, Costs())
        np.testing.assert_allclose(np.add(a, b), [0.31, 0.084, 420.0])

    def test_terminal_and_settlement(self):
        d = synthetic()
        d.cashflow[48] = 100.0
        b = fixed_signal(d)
        # Quantity 150. Receives 08 and 16, then 00, 08 and 16.
        self.assertAlmostEqual(b.funding.sum(), 7.5)
        self.assertAlmostEqual(b.fees.sum(), 45.0)
        self.assertAlmostEqual(b.slip.sum(), 12.0)
        self.assertAlmostEqual(b.nav[-1], 50_000 + 7.5 - 45 - 12)
        self.assertEqual(b.held.sum(), 46.0)
        self.assertEqual((b.opens.sum(), b.closes.sum()), (1, 1))
        self.assertAlmostEqual(combine_books([b, b]).nav[-1], 2 * b.nav[-1])

    def test_midnight_before_resize(self):
        d = synthetic()
        d.cashflow[72] = -0.1
        b = run_asset(d, np.array([2, 3]), np.array([60.0, -1]), (38, 0))
        self.assertAlmostEqual(b.funding[1], -15.0)
        self.assertEqual(b.held[1], 1)
        self.assertEqual(b.closes[1], 1)

    def test_signed_basis_and_cash_identity(self):
        d = synthetic()
        d.perp[49, 0] = 101.0
        d.perp[95, 0] = 102.0
        self.assertAlmostEqual(fixed_signal(d).basis.sum(), -150.0)
        d.perp[95, 0] = 100.0
        self.assertAlmostEqual(fixed_signal(d).basis.sum(), 150.0)
        d.spot[49, 0] += 1.0
        self.assertAlmostEqual(fixed_signal(d).basis.sum(), 0.0)
        b = fixed_signal(d, forecast=37.0)
        self.assertEqual(stats(b)["net"], 0.0)
        self.assertIsNone(stats(b)["min_margin_ratio"])

    def test_unavailable_bar(self):
        d = synthetic()
        d.available[49] = False
        b = fixed_signal(d)
        self.assertEqual(b.nocross.sum(), 1)
        self.assertEqual(b.held[0], 0)
        d.available[95] = False
        with self.assertRaisesRegex(ValueError, "terminal"):
            fixed_signal(d)

    def test_preorder_quantity(self):
        d = synthetic()
        d.spot[49, 0] = 101.0
        b = fixed_signal(d)
        self.assertAlmostEqual(b.volume[0], 150 * 201)

    def test_limits_and_bad_inputs(self):
        self.assertTrue(direction(True, 1, 38, 0))
        self.assertFalse(direction(False, 1, 38, 0))
        d = synthetic()
        d.mark[51, 1] = 400.0
        with self.assertRaisesRegex(ArithmeticError, "Collateral"):
            fixed_signal(d)
        with self.assertRaises(ValueError):
            fixed_signal(d, costs=Costs(delay=0))
        with self.assertRaises(ValueError):
            fixed_signal(d, costs=Costs(slip_bp=-1))
        with self.assertRaises(ValueError):
            fixed_signal(d, forecast=np.nan)
        self.assertAlmostEqual(drawdown([105, 84], 100), 20.0)

    def test_purge_and_time_boundaries(self):
        days = np.arange(50, 55)
        y = np.ones(len(days))
        y[0] = np.nan
        np.testing.assert_array_equal(
            valid_training(days, y, 52 + HORIZON + 2), [False, True, True, False, False]
        )
        start = offset(date(2024, 2, 1))
        self.assertEqual(
            list(windows(np.arange(start, start + 30))), [(start, start + 29), (start + 29, start + 30)]
        )
        self.assertEqual(block_interval(np.full(50, 20.0), reps=300), [1.0, 1.0])
