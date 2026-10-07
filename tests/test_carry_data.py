import unittest

import numpy as np

from archives import DEV, TEST, filenames, manifest
from carry_data import (
    HORIZON,
    WARMUP,
    Instrument,
    clean_legs,
    features,
    forward,
    utc_ms,
)


def synthetic(days=140):
    n = days * 24
    s = np.tile([100.0, 100.0, 100.0, 100.0, 100.0, 1.0], (n, 1))
    p = s.copy()
    rate = np.zeros(n)
    rate[::8] = 1e-4
    return Instrument(
        "BTCUSDT", s, p, p.copy(), rate, 100 * rate, np.ones(n, bool), np.zeros(n, bool), {}
    )


class CausalData(unittest.TestCase):
    def test_inputs(self):
        self.assertEqual(len(manifest(DEV)), 384)
        self.assertEqual(len(filenames(TEST)), 184)
        self.assertFalse(set(filenames(TEST)) & set(filenames(DEV)))
        self.assertEqual(utc_ms(1735689600000000), utc_ms(1735689600000))

    def test_inactive_prices(self):
        a = synthetic().spot[:4].copy()
        a[1] = np.nan
        a[2, 4] = 0
        a[3, 0] = 999.0
        out, usable = clean_legs(a)
        np.testing.assert_array_equal(usable, [True, False, False, True])
        np.testing.assert_allclose(out[:, 0], [100, 100, 100, 999])
        np.testing.assert_allclose(out[:, 4], [100, 0, 0, 100])

    def test_no_lookahead_at_midnight(self):
        leg = synthetic()
        days, x, _ = features(leg)
        cut = days[5] * 24
        leg.spot[cut:, 3] = 88.0
        leg.perp[cut:, 5] = -80.0
        leg.rates[cut:] = -0.005
        new = features(leg)[1]
        np.testing.assert_array_equal(x[:6], new[:6])
        self.assertFalse(np.array_equal(x[6], new[6]))

    def test_match_units_and_settlement_clock(self):
        d = synthetic()
        day = WARMUP
        a, b = day * 24 + 1, (day + HORIZON) * 24 + 1
        d.cashflow[a - 1] = 500.0
        d.cashflow[b - 1] += 0.25
        d.perp[a, 0] += 0.50
        d.perp[b, 0] += 0.10
        label = forward(d, np.array([day, d.n - 1]))
        self.assertAlmostEqual(label[0], 3 * HORIZON + 25 + 50 - 10)
        self.assertTrue(np.isnan(label[1]))
        d.available[b] = False
        self.assertTrue(np.isnan(forward(d, np.array([day]))[0]))
