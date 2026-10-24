"""Time ordering and control isolation for the residual forecasts."""

import unittest
from unittest.mock import patch

import numpy as np

from adaptive import CANDIDATES, REFERENCE, correction, predict
from adaptive_study import BASELINE14, select
from carry_data import VALID, calendar, offset
from delivery_book import BASE
from delivery_model import choose


class AdaptiveTest(unittest.TestCase):
    def test_no_future_training_labels(self):
        first = offset(VALID)  # January 2023
        self.assertEqual(str(calendar(first)), "2023-01-01")
        t = np.arange(first, first + 15)

        def data(shock):
            return [
                (
                    0,
                    d,
                    d + h,
                    0,
                    h,
                    np.array([np.sin(d / 14), float(d % 3)]),
                    1.0,
                    2.0,
                    (0.6 if d + h <= first - 2 else shock),
                    0.0,
                    0.0,
                )
                for h in [14, 56]
                for d in range(91, first + 15)
            ]

        a, b = [{}], [{}]
        clean, _ = predict(data(0), t, a, "rate")
        perturbed, _ = predict(data(1e9), t, b, "rate")
        self.assertEqual(a, b)
        self.assertEqual(clean, perturbed)
        for field in a[0].values():
            self.assertEqual(field["latest"], "2022-12-30")
            self.assertEqual(field["score"], 15)

    def test_maturity_boundary(self):
        first = offset(VALID)
        rows = [
            (
                0,
                d,
                d + h,
                0,
                h,
                np.array([1.0]),
                1.0,
                2.0,
                (5.0 if d + h == first - 2 else 1.0),
                0.0,
                0.0,
            )
            for h in [14, 56]
            for d in range(91, first + 1)
        ]
        called = []

        def capture(x, y, z, age):
            called.append(int(min(age)))
            self.assertEqual(int((y != 0).sum()), 1)
            return np.zeros(len(z))

        with patch("adaptive.correction", side_effect=capture):
            m, _ = predict(rows, np.array([first]), [{}], "test")
        self.assertEqual(called, [2, 2])
        self.assertEqual(m[0, first, 0, 14][0], 1)

    def test_zero_residual_yields_prior(self):
        x = np.arange(80.0).reshape(40, 2)
        np.testing.assert_array_equal(correction(x, np.zeros(40), -x, np.arange(40)), np.zeros(40))
        self.assertNotEqual(REFERENCE, BASELINE14)

    def test_no_switch_for_marginal_prediction(self):
        class Curve:
            def menu(self, day):
                return [180]

        self.assertEqual(choose(Curve(), 1, 0, {180: 34.0}, BASE.one_way), 0)
        self.assertEqual(choose(Curve(), 1, 0, {180: 34.01}, BASE.one_way), 180)

    def test_selection_ignores_earlier_diagnostic(self):
        book = {
            scenario: {name: {"ex_best_month_pp": i} for i, name in enumerate(CANDIDATES)}
            for scenario in ["base", "adverse", "early"]
        }
        book["adverse"][CANDIDATES[-1]]["ex_best_month_pp"] = -1
        book["early"][CANDIDATES[0]]["ex_best_month_pp"] = 1e8
        self.assertEqual(select(book)[0], CANDIDATES[-2])
