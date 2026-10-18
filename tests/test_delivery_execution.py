import json
import unittest

import numpy as np
from test_delivery import fixture

from delivery_book import BASE, common_path, run
from delivery_checks import reconstruct
from delivery_extension import BASE_MS, canonical_rates
from delivery_minutes import match, sweep, tape_key
from delivery_panel import PERP, SPOT


def matrix(c, start, end, volume):
    out = {}
    for k in c.legs:
        rows = c.legs[k].bars
        out[(c.d.symbol, c.code(k))] = {
            h: np.tile([volume, rows[h, 0], rows[h, 0], rows[h, 0]], (60, 1)) for h in range(start, end)
        }
    return out


class ExecutionTests(unittest.TestCase):
    def test_units_and_direction(self):
        lots = {SPOT: 10, PERP: 25, 149: -35}
        changes = list(match(lots, {SPOT: 7, PERP: 12, 149: 15}))
        self.assertEqual(sum(n for _, _, n in changes), 15)
        self.assertEqual(sum(lots.values()), 0)
        self.assertEqual(lots[149], -20)
        self.assertEqual(
            tape_key("futures/um/monthly/klines/ETHUSDT_260327/1m/a"), ("ETHUSDT", "ETHUSDT_260327")
        )

    def test_cashflow_and_minute_repricing(self):
        c = fixture()
        days = np.arange(2, 12)
        size, _ = common_path(c, days)
        b = run(c, days, size, [0.0] * 4 + [10.0] * 4 + [0.0] * 2)
        data = matrix(c, 48, 288, 5000.0)
        result = sweep(c, b, data, 0.05, 23, "vwap", BASE)
        self.assertTrue(result["complete"])
        self.assertEqual(result["children"], 4)
        self.assertAlmostEqual(result["basis"], b.basis.sum())
        self.assertAlmostEqual(result["funding"], b.funding.sum())
        self.assertAlmostEqual(result["fees"], b.fees.sum())
        self.assertAlmostEqual(result["slip"], b.slip.sum())
        n, error = reconstruct(c, b, BASE)
        self.assertEqual(n, 240)
        self.assertLess(error, 1e-7)
        b.equity[7] += 0.5
        with self.assertRaises(ArithmeticError):
            reconstruct(c, b, BASE)

    def test_partial_and_unfilled_exit(self):
        c = fixture()
        days = np.arange(2, 6)
        b = run(c, days, np.ones(len(days)), ["perpetual"] * 4)
        data = matrix(c, 48, 144, 1.0)
        result = sweep(c, b, data, 0.01, 23, "vwap", BASE)
        self.assertFalse(result["complete"])
        self.assertEqual(result["unfinished_lots"], 400)
        result = sweep(c, b, data, 0.01, 1, "vwap", BASE)
        self.assertTrue(result["complete"])
        self.assertEqual(result["children"], 200)
        self.assertAlmostEqual(result["peak"], 0.01)

    def test_settlement_integrity(self):
        rows = [
            dict(symbol="BTCUSDT", fundingTime=BASE_MS + i * 28800000, fundingRate=0.0001)
            for i in range(60)
        ]
        raw = canonical_rates(rows, "BTCUSDT")
        self.assertEqual(len(json.loads(raw)), 60)
        with self.assertRaises(ValueError):
            canonical_rates(rows[1:], "BTCUSDT")
        with self.assertRaises(ValueError):
            canonical_rates(rows, "ETHUSDT")
