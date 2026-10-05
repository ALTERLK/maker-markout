"""Synthetic out-of-time splits, feed safety and executable inference parity."""

import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from threadpoolctl import threadpool_limits

from acquire import DAYS, HOLDOUT, VENUES, files
from bridge import export_trees, rust_score, scorer
from evaluate import paired_intervals
from features import US, combine, visible_features
from risk import tail_columns
from shadow import predict
from streams import TOPICS, Hold, Window, parse
from walk import columns, folds


class Separation(unittest.TestCase):
    def test_expanding_folds(self):
        covered = []
        for train, test in folds():
            self.assertEqual(tuple(train), DAYS[:12] + tuple(covered))
            self.assertLess(max(train), min(test))
            self.assertEqual(len(test), 4)
            covered.extend(test)
        self.assertEqual(tuple(covered), DAYS[12:])
        self.assertLess(max(covered), HOLDOUT)
        self.assertFalse(set(files()) & set(files([HOLDOUT])))

    def test_controls_exclude_other_venue(self):
        keys = ["imbalance", "spread", "rv30", "peer_imbalance", "gap", "venue", "peer_fresh", "flow1"]
        self.assertEqual(columns(keys)["local"], [0, 1, 2, 5, 7, 8])
        self.assertEqual(tail_columns(keys)["volatility"], [2, 5, 8])

    def test_resampling_preserves_venue_pairs_and_denominators(self):
        rows = []
        for day, weight in [("a", 1), ("b", 3)]:
            for venue in VENUES:
                base = dict(labelled=10 * weight, adverse=5 * weight)
                full = dict(
                    labelled=5 * weight, adverse=1 if day == "a" else 6, matched_expected=2.5 * weight
                )
                rows.append(
                    dict(
                        day=day,
                        venue=venue,
                        scenarios={"base": {"full": full, "all": base}},
                        tests={k: {"auc": 0.5} for k in ("full", "linear", "local")},
                    )
                )
        result = paired_intervals(rows)
        self.assertAlmostEqual(result["matched_reduction_pp"]["estimate"], 15.0)
        self.assertAlmostEqual(result["matched_reduction_pp"]["lo"], 10.0)
        self.assertAlmostEqual(result["matched_reduction_pp"]["hi"], 30.0)
        with self.assertRaises(ValueError):
            paired_intervals(rows[:-1])
        with self.assertRaises(ValueError):
            paired_intervals([rows[0], rows[0], *rows[2:]])


class PublicStreams(unittest.TestCase):
    def test_binance_time_and_sign(self):
        tick = dict(e="markPriceUpdate", E=10, T=101, r=".001", p="201", i="200")
        self.assertEqual(
            list(parse("binance_market", {"data": tick}, {})),
            [("derivative_ticker", 10, 101000, 0.001, 201.0, 200.0)],
        )
        trade = dict(e="aggTrade", T=11, p="210", q="1", m=True)
        self.assertEqual(next(parse("binance_market", {"data": trade}, {}))[-1], -1)

    def test_bybit_deltas_and_reset(self):
        row = dict(nextFundingTime="90", fundingRate=".002", markPrice="100", indexPrice="101")
        message = {"topic": TOPICS[2], "type": "snapshot", "data": row, "ts": 15}
        state = {}
        self.assertEqual(len(list(parse("bybit", message, state))), 1)
        message.update(type="delta", data={"markPrice": "105"})
        self.assertEqual(next(parse("bybit", message, state))[-2:], (105.0, 101.0))
        message.update(type="snapshot")
        self.assertEqual(list(parse("bybit", message, state)), [])
        with self.assertRaises(ValueError):
            list(parse("bybit", {"success": False}, {}))

    def test_public_book_and_trade_fields(self):
        msg = {"topic": TOPICS[0], "data": {"b": [["2", "4"]], "a": [["3", "5"]]}, "ts": 6, "cts": 5}
        self.assertEqual(next(parse("bybit", msg, {})), ("quotes", 5, 2.0, 3.0, 4.0, 5.0))
        msg["data"]["b"][0][0] = "3"
        with self.assertRaises(ValueError):
            list(parse("bybit", msg, {}))
        event = {"T": 1, "S": "Buy", "p": "11", "v": "2"}
        self.assertEqual(next(parse("bybit", {"topic": TOPICS[1], "data": [event]}, {}))[-1], 1)

    @staticmethod
    def populated():
        window = Window()
        for t in range(1, 66):
            q = ("quotes", t * 1000, 100.0, 101.0, 10.0, 12.0)
            r = ("trades", t * 1000, 101.0, 1.0, 1)
            d = ("derivative_ticker", t * 1000, 200 * US, 0.0, 100.0, 101.0)
            window.push("bybit", [q, r, d], t * US)
            window.push("binance_book", [q], t * US)
            window.push("binance_market", [r, d], t * US)
        return window

    def test_tied_quotes_are_invisible_and_missing_feed_fails_closed(self):
        window = self.populated()
        t = 66 * US
        a, b = window.snapshot(t).values()
        _, keys = combine(a, b, VENUES[0])
        self.assertEqual(len(keys), 36)
        x = window.features(t, keys + ["side"])
        self.assertEqual(x.shape, (4, 37))
        window.push("bybit", [("quotes", 65_999, 500.0, 510.0, 1.0, 3.0)], t)
        np.testing.assert_array_equal(x, window.features(t, keys + ["side"]))
        with self.assertRaisesRegex(Hold, "stale_quotes"):
            window.snapshot(t + 4 * US)
        window.reset("bybit", "test")
        with self.assertRaisesRegex(Hold, "disconnected"):
            window.snapshot(t)
        window.push("bybit", [("quotes", 66000, 1.0, 2.0, 3.0, 4.0)], t)
        with self.assertRaisesRegex(Hold, "warming_up"):
            window.snapshot(t + US)

    def test_snapshot_matches_batch_features(self):
        t = np.arange(1, 66, dtype=np.int64) * US

        def const(x):
            return np.full_like(t, x, dtype=np.float64)

        feeds = dict(
            quotes=dict(
                seen=t,
                bid_price=const(100),
                ask_price=const(101),
                bid_amount=const(10),
                ask_amount=const(12),
            ),
            trades=dict(seen=t, amount=const(1), direction=const(1)),
            derivative_ticker=dict(
                seen=t,
                funding_timestamp=const(200 * US),
                funding_rate=const(0),
                mark_price=const(100),
                index_price=const(101),
            ),
        )
        batch = visible_features(feeds, np.arange(50, 67) * US)
        last = self.populated().snapshot(66 * US)["bybit"]
        for key, values in batch["x"].items():
            self.assertAlmostEqual(values[-1], last["x"][key][0], msg=key)


class RustScoring(unittest.TestCase):
    def test_batch_and_interactive_match_sklearn(self):
        g = np.random.default_rng(42)
        x = g.normal(size=(500, 7)).astype(np.float32)
        y = (x[:, 0] + 0.4 * x[:, 5] > 0.1).astype(int)
        with tempfile.TemporaryDirectory() as tmp, threadpool_limits(limits=1):
            model = HistGradientBoostingClassifier(max_iter=6, early_stopping=False, random_state=1).fit(
                x[:400], y[:400]
            )
            dest = Path(tmp) / "forest.bin"
            export_trees(model, dest)
            expected = model.predict_proba(x[400:])[:, 1]
            np.testing.assert_allclose(rust_score(dest, x[400:]), expected, rtol=0, atol=1e-12)
            with subprocess.Popen(
                [str(scorer()), str(dest), "--interactive"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
            ) as proc:
                received = np.concatenate([predict(proc, block) for block in np.split(x[400:], 25)])
                proc.stdin.close()
                proc.wait(timeout=5)
                self.assertEqual(proc.returncode, 0)
            np.testing.assert_allclose(received, expected, rtol=0, atol=1e-12)
