"""Clock, data quality, and continuation accounting tests."""

import unittest
from datetime import date

import numpy as np

from carry_data import VALID, offset
from positioning_data import FIELDS, changes, summary
from positioning_model import (
    HOME,
    MODEL,
    PLAIN,
    WINDOW,
    Opportunities,
    forecasts,
    target,
)


def panel(m):
    rng = np.random.default_rng(2637)
    d = np.arange(m)
    return Opportunities(
        np.zeros(m, dtype=int),
        d,
        d + 90,
        rng.normal(size=(m, 14)),
        rng.uniform(-17, 17, m),
        np.ones(m),
        np.full(m, 5),
        rng.normal(size=(m, WINDOW)),
        np.full((m, WINDOW + 1), 17.0),
    )


class DecisionTests(unittest.TestCase):
    def test_friction_bounds_the_continuation(self):
        x = panel(3)
        x.increments[:] = 0.0
        x.increments[:, 0] = [1.0, 4.0, 2.0]
        x.increments[:, 7] = [55.0, -45.0, 5.0]
        np.testing.assert_allclose(target(x, 7), [18, -13, 7])
        np.testing.assert_allclose(target(x, 14), [56, -41, 7])

    def test_compulsory_switch_charged_once(self):
        x = panel(2)
        x.expiry = x.day + np.array([6, 12])
        x.increments[:] = np.nan
        x.increments[:, 0] = 10.0
        x.increments[1, 1:7] = 0.0
        np.testing.assert_allclose(target(x, 7), [-7.0, -7.0])
        x.increments[1, 2] = np.nan
        self.assertTrue(np.isnan(target(x, 7)[1]))

    def test_no_ahead_of_time_labels(self):
        first = offset(VALID)
        days = np.arange(first, first + 20)
        x = panel(days[-1] + 1)
        a, log, _ = forecasts(x, days)
        x.increments[x.day + x.life + 2 > first] = 1.0e10
        b, _, _ = forecasts(x, days)
        for key in a:
            np.testing.assert_array_equal(a[key][days], b[key][days])
        self.assertEqual(log[0]["review_7"]["latest"], "2022-12-30")

    def test_remove_positioning(self):
        days = np.arange(offset(VALID), offset(VALID) + 12)
        x = panel(days[-1] + 1)
        a, _, _ = forecasts(x, days)
        x.x[:, -5:] = 0.0
        b, _, _ = forecasts(x, days)
        np.testing.assert_allclose(a[HOME][days], b[MODEL][days])
        np.testing.assert_allclose(a[PLAIN][days], b[PLAIN][days])
        self.assertFalse(np.allclose(a[MODEL][days], b[MODEL][days]))

    def test_extra_lag_and_missing_positions(self):
        y = np.arange(120.0).reshape(40, 3)
        z, c = changes(y, 36)
        y[35:] = 1e8
        self.assertEqual(c, 5)
        np.testing.assert_array_equal(z, [21, 84, 21, 84, 21])
        np.testing.assert_array_equal(changes(y, 36)[0], z)
        y[34, 1] = np.nan
        z, c = changes(y, 36)
        self.assertEqual(c, 3)
        np.testing.assert_array_equal(z, [0, 0, 21, 84, 21])

    def test_duplicates_never_increase_coverage(self):
        d = date(2023, 1, 1)

        def row(i, v):
            ts = f"{d} {i // 12:02d}:{(i % 12) * 5:02d}:00"
            return {"create_time": ts, "symbol": "BTCUSDT", **{c: str(v) for c in FIELDS}}

        good = [row(i, 2.0) for i in range(144)]
        med, counts = summary(good[::-1] + good, "BTCUSDT", d)
        np.testing.assert_allclose(med, np.log(2.0))
        self.assertEqual(counts["repeats"], 144)
        bad, counts = summary(good + [row(0, 4.0)], "BTCUSDT", d)
        self.assertTrue(np.isnan(bad).all())
        self.assertEqual(counts["conflicting_slots"], 1)
