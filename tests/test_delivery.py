import unittest
from datetime import date

import numpy as np
from test_carry_data import synthetic

from archives import DEV, TEST
from carry_book import run_asset
from delivery_archives import candidates, maturity, pins, universe
from delivery_book import BASE, Friction, common_path, run, trades
from delivery_design import CANDIDATES, design
from delivery_model import WINDOW, choose, examples, training
from delivery_panel import PERP, SPOT, Contract, clean, curve
from delivery_spread import curves


def fixture(days=170, expiry=157):
    d = synthetic(days)
    q = d.perp.copy()
    q[:, :4] += 2.0
    q[:, 4] = 10_000.0
    p = Contract(d.perp, d.mark, d.available, d.proxy)
    s = Contract(d.spot, d.spot, d.available, d.proxy)
    return curve(d, {PERP: p, SPOT: s, expiry: clean(q, q, expiry)})


class TermTests(unittest.TestCase):
    def test_dates_and_pins(self):
        self.assertEqual(maturity(2025, 3), date(2025, 3, 28))
        self.assertEqual(len(list(candidates(2024, 12))), 3)
        self.assertFalse(set(universe(DEV)) & set(universe(TEST)))
        self.assertEqual(len(pins(DEV)), 320)
        with self.assertRaises(ValueError):
            maturity(2022, 5)
        with self.assertRaises(ValueError):
            design([fixture()])
        self.assertEqual(len(set(CANDIDATES)), 21)

    def test_no_trade_at_placeholder_or_expiry(self):
        x = synthetic(10).perp
        x[0:4, 4] = 0.0
        x[10, 4] = 0.0
        x[10, 0] = 550.0
        x[11, :4] = 95.0
        y = clean(x, x, 7)
        self.assertTrue(np.isnan(y.bars[3, 0]))
        self.assertFalse(y.liquid[10])
        self.assertEqual(y.bars[10, 0], 100)
        self.assertFalse(y.liquid[7 * 24 + 8])
        self.assertTrue(np.isnan(y.bars[7 * 24 + 8, 3]))

    def test_exclusive_cutoff_and_purged_targets(self):
        c = fixture()
        x, y, z = examples(c.d)
        k = np.flatnonzero(x == 95)[0]
        old = y[k].copy()
        self.assertAlmostEqual(z[k], 3.0)
        end = 95 + WINDOW
        self.assertFalse(training(x, z, end + 1)[k])
        self.assertTrue(training(x, z, end + 2)[k])
        c.d.rates[95 * 24 :] = 0.99
        c.d.perp[95 * 24 :, 3] *= 1.2
        np.testing.assert_array_equal(old, examples(c.d)[1][k])
        a = curve(c.d, c.legs)
        self.assertEqual(a.spread[157][95], c.spread[157][95])
        self.assertNotEqual(a.spread[157][96], c.spread[157][96])

    def test_term_labels_stop_before_roll(self):
        c = fixture()
        obs = {x[0]: x for x in curves(c)}
        self.assertAlmostEqual(obs[95][-1], -3.0)
        self.assertEqual(obs[95][3], 56)
        self.assertEqual(obs[151][1], 152)
        self.assertEqual(obs[151][3], 1)
        self.assertNotIn(152, obs)
        c.legs[157].bars[152 * 24 + 1, 0] -= 1.0
        self.assertAlmostEqual(curves(c)[-1][-1], 97.0)

    def test_hurdle_and_contract_rotation(self):
        c = fixture()
        costs = BASE.one_way
        self.assertEqual(choose(c, 70, 0, {157: 34.0}, costs), 0)
        self.assertEqual(choose(c, 70, 0, {157: 34.01}, costs), 157)
        self.assertEqual(choose(c, 70, 157, {157: -34.01}, costs), 0)
        self.assertEqual(choose(c, 152, 157, {}, costs), 0)
        with self.assertRaises(ValueError):
            choose(c, 70, 0, {}, costs)
        self.assertEqual(trades(1.0, 0, 1.0, 157), {0: 1.0, 157: -1.0})
        self.assertEqual(trades(1.0, 157, 2.0, 157), {-1: 1.0, 157: -1.0})

    def test_cash_passive_and_switch(self):
        c = fixture()
        days = np.arange(2, 8)
        size, ref = common_path(c, days)
        b = run(c, days, size, ["perpetual"] * 6)
        legacy = run_asset(c.d, days, np.ones(6), (0.5, 0.5))
        np.testing.assert_allclose(b.equity, ref, atol=1e-8, rtol=0)
        np.testing.assert_allclose(b.equity, legacy.hourly.ravel(), atol=1e-8, rtol=0)
        a = run(c, days, size, [0.0, 0.0, 10.0, 10.0, 0.0, 0.0])
        self.assertEqual(a.switches.sum(), 2)
        self.assertAlmostEqual(a.funding.sum(), 150 * 0.01 * 6)
        self.assertAlmostEqual(a.basis.sum(), 0.0)
        self.assertEqual(len(a.orders), 4)
        self.assertNotIn(SPOT, a.orders[1][1])
        self.assertAlmostEqual(a.fees.sum(), 150 * (100 * 0.002 + 100 * 0.001 + 102 * 0.002))
        self.assertAlmostEqual(a.slip.sum(), 150 * (100 * 0.0008 + 102 * 0.002))

    def test_terminal_price_costs_and_failed_join(self):
        c = fixture()
        days = np.array([2, 3])
        size = np.array([1.0, 1.0])
        c.legs[157].bars[95, 0] = 101.0
        b = run(c, days, size, [0.0, 0.0])
        self.assertEqual(b.basis.sum(), 1.0)
        self.assertEqual(b.funding.sum(), 0.0)
        self.assertEqual(b.equity[-1], b.marked[-1])
        c.legs[157].liquid[49] = False
        self.assertEqual(run(c, days, size, [0.0, 0.0]).missing.sum(), 1)
        c.legs[157].liquid[95] = False
        with self.assertRaises(ValueError):
            run(c, days, size, [0.0, 0.0])
        with self.assertRaises(ValueError):
            run(c, days, size, [0.0, 0.0], Friction(lag=8))

    def test_margin_guard(self):
        c = fixture()
        c.legs[157].marks[50, 1] = 1e6
        with self.assertRaises(ArithmeticError):
            run(c, np.array([2, 3]), np.array([1.0, 1.0]), [0.0, 0.0])
