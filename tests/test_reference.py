"""Boundary and ablation tests for cross-exchange forecasts."""

import json
import unittest
from datetime import date

import numpy as np

from adaptive import REFERENCE
from carry_data import VALID, offset
from reference_data import Chunk, canonical, utc
from reference_model import (
    F_INPUTS,
    HOME,
    HORIZONS,
    MODEL,
    PLAIN,
    Q_INPUTS,
    Frame,
    fit,
    project,
)
from reference_panel import medians, prior_sum
from reference_study import success


def frame(n):
    rng = np.random.default_rng(2020)
    day = np.arange(n)
    return Frame(
        np.zeros(n, dtype=int),
        day,
        day + 60,
        180 + rng.normal(size=n),
        1 + rng.normal(size=n),
        2 + rng.random(n),
        rng.normal(size=(n, len(F_INPUTS))),
        rng.normal(size=(n, len(Q_INPUTS))),
        np.zeros(n, bool),
        rng.normal(size=(n, 3)),
        rng.normal(size=(n, 3)),
    )


class ReferenceTest(unittest.TestCase):
    def test_session_boundary(self):
        v = np.arange(96, dtype=float)
        self.assertAlmostEqual(prior_sum(v, 1, 1)[2], sum(range(23, 47)))
        self.assertTrue(np.isnan(prior_sum(v, 1, 1)[1]))
        v[47:] = 1e9
        self.assertAlmostEqual(medians(v, 24, 1, 6)[2], 34.5)
        v[23:42] = np.nan
        self.assertTrue(np.isnan(medians(v, 24, 1, 6)[2]))

    def test_canonical_drops_empty_bars(self):
        start = date(2022, 1, 1)
        block = Chunk("BTC", None, "bars", start, date(2022, 1, 2))
        t = utc(start)
        data = dict(
            status="ok",
            ticks=[t + 3600000 * k for k in (-1, 0, 1, 2, 24)],
            close=[10.0] * 5,
            volume=[0, 1, 0, 2, 3],
            cost=[0, 10, 0, 20, 30],
        )
        self.assertEqual(
            json.loads(canonical(block, data)), [[t, 10.0, 1.0, 10.0], [t + 7200000, 10.0, 2.0, 20.0]]
        )
        data["ticks"][3] = t
        with self.assertRaises(ValueError):
            canonical(block, data)

    def test_label_embargo(self):
        first = offset(VALID)
        t = np.arange(first, first + 8)
        obs = frame(t[-1] + 1)
        a, logs, _ = project(obs, t)
        for i, h in enumerate(HORIZONS):
            ix = obs.day + h > first - 2
            obs.future_rate[ix, i] = 1e9
            obs.future_value[ix, i] = -1e9
            self.assertEqual(logs[0][f"rate_{h}"]["latest"], "2022-12-30")
        b, _, _ = project(obs, t)
        for tag in a:
            np.testing.assert_array_equal(a[tag][t], b[tag][t])

    def test_source_isolation(self):
        t = np.arange(offset(VALID), offset(VALID) + 25)
        obs = frame(t[-1] + 1)
        x, _, _ = project(obs, t)
        obs.fund_x[:, F_INPUTS.index("ref_1_7")] = 0
        obs.roll_x[:, Q_INPUTS.index("gap")] = 0
        y, _, _ = project(obs, t)
        np.testing.assert_array_equal(x[HOME][t], y[HOME][t])
        self.assertFalse(np.allclose(x[MODEL][t], y[MODEL][t]))
        expected = (obs.premium - obs.prior * 60) * 0.5 * (1 + np.mean(HORIZONS) / 60)
        np.testing.assert_allclose(x[PLAIN], expected)

    def test_neutral_inputs_do_not_move_prior(self):
        rng = np.random.default_rng(3)
        q = fit(rng.normal(size=(50, 3)), rng.random(50), np.ones(50), np.zeros((1, 3)))
        np.testing.assert_array_equal(q, [0.0])

    def test_gate_needs_both_year_specific_and_absolute_excess(self):
        s = {MODEL: {"vs_28_pp": 0.2}}
        v = {REFERENCE: {"excess_pp": 0.5, "by_year_pp": {"2026": 0.01}}, PLAIN: {"excess_pp": 0.1}}
        self.assertTrue(success(v, s))
        v[REFERENCE]["by_year_pp"]["2026"] = 0
        self.assertFalse(success(v, s))
        v[REFERENCE]["by_year_pp"]["2026"] = 0.1
        v[REFERENCE]["excess_pp"] = 0.499
        self.assertFalse(success(v, s))
        v[REFERENCE]["excess_pp"] = 0.501
        v[PLAIN]["excess_pp"] = 0
        self.assertFalse(success(v, s))
