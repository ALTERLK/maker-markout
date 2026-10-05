"""Offline tests for temporal isolation, event matching, markouts and the cash ledger."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from acquire import DAYS, files
from features import (
    US,
    combine,
    delta_sum,
    grid,
    ordered,
    previous,
    side_features,
    visible_features,
)
from ledger import allowed_fills, expected_bad_by_bucket, ledger
from panel import carry, markouts, run_engine


def fixture():
    ts = np.arange(500, 620, dtype=np.int64) * US
    f = {"timestamp": ts, "local_timestamp": ts + 1000, "seen": ts + 1000}
    x = np.linspace(101, 102, len(ts))
    return {
        "quotes": dict(f, bid_price=x, ask_price=x + 0.1, bid_amount=x / 100, ask_amount=x / 150),
        "trades": dict(f, price=x, amount=x / 1000, direction=np.ones_like(x)),
        "derivative_ticker": dict(
            f,
            funding_timestamp=np.full_like(ts, 620 * US),
            funding_rate=x / 1e6,
            mark_price=x,
            index_price=x + 0.2,
        ),
    }


class TimeAndFeatures(unittest.TestCase):
    def test_dates_and_archives(self):
        self.assertEqual((len(DAYS), len(set(files()))), (36, 216))
        self.assertEqual((DAYS[0], DAYS[-1]), ("2023-12-01", "2026-11-01"))
        t = grid(DAYS[0])
        self.assertEqual(t[0] % (86_400 * US), 60 * US)
        self.assertTrue(np.all(np.diff(t) == US))
        self.assertLess(t[-1] % (86_400 * US) + 6 * US, 86_400 * US)

    def test_future_perturbation_preserves_features(self):
        a = fixture()
        t = np.arange(570, 582, dtype=np.int64) * US
        before = visible_features(a, t)
        # Change both venues at and after the final decision, across all three feeds.
        for feed in a.values():
            future = feed["seen"] >= t[-1]
            for field in feed:
                if field not in ("timestamp", "local_timestamp", "seen", "direction"):
                    feed[field][future] *= 3
        after = visible_features(a, t)
        x, names = combine(before, before, "bybit")
        y, _ = combine(after, after, "bybit")
        np.testing.assert_array_equal(x, y)
        np.testing.assert_array_equal(after["limit"], before["limit"])
        self.assertNotIn("markout", names)

    def test_receipt_delay_overrides_exchange_clock(self):
        a = fixture()
        q = a["quotes"]
        q["seen"] = q["seen"].copy()
        i = 80
        q["seen"][i] = q["timestamp"][i] + US
        q["bid_price"][i] = 91
        q["ask_price"][i] = 91.1
        outcome = visible_features(a, np.array([q["timestamp"][i] + US]))
        self.assertEqual(outcome["limit"][0, 0], q["bid_price"][i - 1])

    def test_missing_peer_never_uses_first_future_price(self):
        a = fixture()
        t = np.arange(400, 410, dtype=np.int64) * US
        future = visible_features(a, t)
        self.assertFalse(future["ok"].any())
        self.assertFalse(np.any(future["limit"]))
        self.assertTrue(all(np.all(c == 0) for c in future["x"].values()))

    def test_exclusive_previous_and_strict_windows(self):
        ticks = np.array([1, 2, 2, 4, 9]) * US
        i, ok = previous(ticks, np.array([1, 2, 3, 8]) * US)
        np.testing.assert_array_equal(ok, [False, True, True, False])
        np.testing.assert_array_equal(i[1:], [0, 2, 3])
        val = delta_sum(ticks, np.ones(5), np.array([4]) * US, 2)
        self.assertEqual(val[0], 2)

    def test_stable_clock_sort(self):
        q = ordered({"clock": np.array([2, 1, 2]), "seq": np.arange(3)}, "clock")
        np.testing.assert_array_equal(q["seq"], [1, 0, 2])

    def test_orientation(self):
        z = side_features(
            np.array([[1, 2, 3]], dtype=np.float32), ["peer_flow1", "spread", "basis"], np.array([0, 1])
        )
        np.testing.assert_equal(z, [[1, 2, 3, 1], [-1, 2, -3, -1]])

    def test_stale_mark_is_missing_not_a_profit(self):
        q = dict(
            timestamp=np.array([10, 11]) * US,
            bid_price=np.array([99, 100]),
            ask_price=np.array([101, 102]),
        )
        fills = np.array([[[6 * US, 6 * US]], [[10 * US, 0]]])
        value = markouts(q, fills, np.full((2, 2), 100.0))
        np.testing.assert_allclose(value[0, 0], [100, -100])
        self.assertTrue(np.isnan(value[1]).all())

    def test_funding_does_not_peek_at_final_print(self):
        d = {
            "seen": np.array([4, 5, 6]) * US,
            "funding_timestamp": np.array([5] * 3) * US,
            "mark_price": np.array([100.0] * 3),
            "funding_rate": np.array([0.01, 0.03, 0.05]),
        }
        result, used, missing = carry(d, np.array([4, 5, 6]) * US)
        np.testing.assert_equal(result, [0, 1, 0])
        self.assertEqual((used, missing), ([5 * US], []))


class Ledger(unittest.TestCase):
    def test_round_trip(self):
        x = np.array([[100.0, 102.0], [100.0, 102.0]])
        sel = np.ones((2, 2), bool)
        r, _ = ledger(x, sel, sel, np.array([101.0, 101.0]), x[-1], np.zeros(2))
        self.assertAlmostEqual(r["gross_usdt"], 0.008)
        self.assertAlmostEqual(r["net_usdt"], 0.008 - 0.808 * 0.0001)
        self.assertEqual(r["liquidated_lots"], 0)

    def test_carry_and_exit_on_long_and_short(self):
        for side in (0, 1):
            limits = np.array([[100.0, 102.0], [100.0, 102.0]])
            done = np.zeros_like(limits, dtype=bool)
            done[0, side] = True
            r, _ = ledger(
                limits,
                done,
                done,
                np.array([101.0, 101.0]),
                limits[-1],
                np.array([3.0, 2.0]),
                maker_bp=0,
                close_bp=0,
            )
            self.assertAlmostEqual(r["net_usdt"], (2 * side - 1) * 0.004)
            self.assertAlmostEqual(r["terminal_spread_usdt"], 0.002)

    def test_capacity_reserved_at_submission(self):
        e = np.array([[True, False], [True, True], [True, False]])
        a = allowed_fills(e, e, cap=1)
        np.testing.assert_equal(a, [[True, False], [False, True], [True, False]])

    def test_blocked_side_does_not_drift_past_cap(self):
        rng = np.random.default_rng(8)
        z = rng.integers(0, 2, (300, 2)).astype(bool)
        z[30:90] = [False, True]
        done = allowed_fills(np.ones_like(z), z, 3)
        self.assertEqual(np.abs(np.cumsum(done[:, 0].astype(int) - done[:, 1])).max(), 3)

    def test_equal_coverage_control(self):
        marks = np.array([[-1.0, 2.0], [0.0, 0.0], [-5.0, np.nan]])
        chosen = np.array([[True, True], [False, False], [True, True]])
        self.assertEqual(expected_bad_by_bucket(marks, chosen, np.array([0, 0, 1])), 1.5)

    def test_invalid_mark_is_rejected(self):
        with self.assertRaises(ValueError):
            ledger(
                np.array([[100.0, 101.0]]),
                np.array([[True, False]]),
                np.array([[True, True]]),
                np.array([np.nan]),
                np.array([100.0, 101.0]),
                np.zeros(1),
            )


class RustParity(unittest.TestCase):
    def test_independent_scalar_replay(self):
        rng = np.random.default_rng(206)
        ts = np.arange(100, 280, dtype=np.int64) * US
        qt = np.arange(ts[0] - US, ts[-1] + 2 * US, 90_000)
        bid = (100 + rng.integers(0, 5, len(qt))).astype(float)
        q = dict(
            timestamp=qt,
            bid_price=bid,
            ask_price=bid + 2,
            bid_amount=rng.integers(1, 10, len(qt)) / 1000,
            ask_amount=rng.integers(1, 10, len(qt)) / 1000,
        )
        n = 5200
        tt = np.sort(rng.integers(ts[0], ts[-1] + US, n))
        tape = dict(
            timestamp=tt,
            price=rng.integers(100, 107, n).astype(float),
            amount=rng.integers(1, 5, n) / 1000,
            direction=rng.choice([-1, 1], n),
        )
        limits = np.tile([102.0, 104.0], (len(ts), 1))
        with TemporaryDirectory() as sub:
            rust = run_engine(q, tape, ts, limits, Path(sub))
        expected = np.zeros_like(rust)
        for i, t in enumerate(ts):
            for k, delay in enumerate((100_000, 25_000, 250_000, 100_000)):
                arrival = t + delay
                j = np.flatnonzero(qt <= arrival)[-1]
                event_indices = np.flatnonzero((tt > arrival) & (tt < arrival + 750_000))
                for side, s in enumerate((1, -1)):
                    price = limits[i, side]
                    if (s == 1 and price >= bid[j] + 2) or (s == -1 and price <= bid[j]):
                        expected[i, k, side] = -1
                        continue
                    ahead = round(q["ask_amount" if side else "bid_amount"][j] * 1000)
                    through, at = 0, 0
                    for m in event_indices:
                        if tape["direction"][m] != -s:
                            continue
                        px = tape["price"][m]
                        vol = round(tape["amount"][m] * 1000)
                        if s * (px - price) < 0:
                            through += vol
                        if k == 3 and px == price == bid[j] + 2 * side:
                            at += vol
                        if through >= 2 or at >= ahead + 2:
                            expected[i, k, side] = tt[m]
                            break
        np.testing.assert_array_equal(rust, expected)


if __name__ == "__main__":
    unittest.main()
