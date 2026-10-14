import unittest

import numpy as np

from features import US
from sweeps import LIVE_US, first_executions, flatten
from transfer import inputs
from wide import design, record, replay


def order_fixture():
    return {
        "row": np.array([0, 0, 1, 2, 4]),
        "sign": np.array([-1, 1, 1, 1, -1]),
        "venue": np.array([0, 0, 0, 0, 1]),
        "entry": np.array([102.0, 98.0, 99.0, 99.0, 99.0]),
        "exit": np.array([200.0, 200.0, 101.0, 100.0, 100.0]),
        "time_in": np.array([510_000, 490_000, 1_500_000, 2_500_000, 4_500_000]),
        "time_out": np.array([61, 61, 62, 63, 65]) * US,
        "stale": np.array([False, False, False, False, True]),
        "passive": np.array([False, False, False, True, False]),
        "depth": np.array([12] * 5),
        "x": np.zeros((5, 37)),
    }


class WideQuotes(unittest.TestCase):
    def test_native_units_and_precision_guard(self):
        from sweeps import trade_units

        amounts = np.array([1_234_567.1, 0.1, 49.9])
        sizes, lot = trade_units(amounts, 50.0)
        self.assertEqual(sizes[-2:].sum(), lot)
        np.testing.assert_array_equal(sizes / 10_000, amounts)
        with self.assertRaises(ValueError):
            trade_units(np.array([0.00001]), 50.0)

    def test_transfer_is_disjoint(self):
        for symbol in ("SOLUSDT", "XRPUSDT"):
            self.assertEqual(len(set(inputs(symbol))), 144)
            self.assertTrue(set(inputs(symbol)).isdisjoint(inputs()))
        with self.assertRaises(ValueError):
            inputs("BTCUSDT")
        self.assertEqual(len(set(inputs())), 144)
        self.assertTrue(all(x.endswith("/ETHUSDT.csv.gz") for x in inputs()))

    def test_volume_expiry_and_strict_price(self):
        tape = dict(
            timestamp=np.array([100, 110, 111, 112, 100 + LIVE_US, US + 101, US + 102]),
            direction=np.full(7, -1),
            price=np.array([99.0, 100.0, 99.0, 99.0, 99.0, 99.0, 99.0]),
            amount=np.array([2.0, 1.0, 0.4, 0.4, 1.0, 0.5, 0.5]),
        )
        idx, done = first_executions(tape, np.array([0, US]), np.array([100.0, 100.0]), 1, 100, 1.0)
        np.testing.assert_array_equal(idx, [1])
        np.testing.assert_array_equal(done, [US + 102])

    def test_timeout_and_passive_exit(self):
        q = dict(timestamp=np.array([US, 61 * US]), bid_price=np.array([99.0, 97.0]))
        tape = dict(
            timestamp=np.array([2 * US, 3 * US]),
            direction=np.array([1, 1]),
            amount=np.array([1.0, 1.0]),
            price=np.array([100.0, 101.0]),
        )

        def leave(target):
            return flatten(q, tape, np.array([0]), 1, np.array([target]), 100, 1.0)

        self.assertEqual([x[0] for x in leave(100.0)], [100.0, 3 * US, True, False])
        self.assertEqual([x[0] for x in leave(98.0)], [99.0, US + 100, False, False])
        self.assertEqual([x[0] for x in leave(102.0)], [97.0, 61 * US + 100, False, False])
        q["timestamp"][1] -= 3 * US
        self.assertTrue(leave(102.0)[3][0])

    def test_flat_after_two_sided_fill(self):
        z = order_fixture()
        v = replay(z, np.ones(5, bool), np.arange(5) * US, 1.0)
        self.assertEqual((v["round_trips"], v["paired"], v["passive_exits"], v["stale"]), (3, 1, 1, 1))
        self.assertAlmostEqual(v["gross"], 4.0)
        self.assertAlmostEqual(v["entry_value"], 98 + 99 + 99)
        self.assertAlmostEqual(v["maker_value"], 498.0)
        self.assertAlmostEqual(v["taker_value"], 100.0)
        self.assertAlmostEqual(record([v])["net"], 4.0 - 498 * 0.00025 - 100 * 0.0016)
        self.assertIsNone(record([replay(z, np.zeros(5, bool), np.arange(5) * US, 1.0)])["bp_per_entry"])

    def test_score_does_not_see_execution(self):
        z = order_fixture()
        before = design(z)
        for key in ("entry", "exit", "time_in", "time_out", "stale", "passive"):
            z[key][:] = 0
        np.testing.assert_array_equal(before, design(z))

    def test_inventory_blocks_same_venue_only(self):
        z = order_fixture()
        v = replay(z, np.array([True, False, True, True, True]), np.arange(5) * US, 1.0)
        self.assertEqual(v["round_trips"], 2)
        self.assertAlmostEqual(v["gross"], -99.0)
