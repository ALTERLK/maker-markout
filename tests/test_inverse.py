import unittest
from datetime import date

import numpy as np

from inverse_archives import ASSETS, DEV, TEST, files
from inverse_book import (
    BASE,
    LOTS,
    MIN_OPEN,
    SWEEP,
    Incomplete,
    Scenario,
    convert,
    inverse_trade,
    play,
    request,
)
from inverse_model import observations
from inverse_panel import (
    CLOSE,
    FACE,
    MARK,
    PERP,
    SPOT,
    START_MARK,
    VOL,
    VWAP,
    Panel,
    Tape,
    clock,
    index,
)


def market(length=180):
    n = 24 * length

    def series():
        return np.tile([100.0, 100000.0, 100.0, 0.0, 100.0, 100.0], (n, 1))

    return Panel(
        ASSETS[0], length, {i: Tape(0, series()) for i in (SPOT, PERP)}, np.zeros(n), {}, {}, {}
    )


FREE = Scenario(fee_scale=0.0, slip_scale=0.0)
DAYS = np.arange(3, 15)
POLICY = ["perpetual"] * len(DAYS)


class InverseTests(unittest.TestCase):
    def test_held_out_label_changes_have_no_effect(self):
        from inverse_model import fit_predict
        from inverse_panel import multiplier

        self.assertEqual((multiplier("BTC"), multiplier("ETH")), (100.0, 10.0))
        t = index(date(2025, 1, 1))

        def probe(rate):
            data = [(0, j, j + 56, 0, np.array([j, j % 8, j % 12]), 0.25, 1.0) for j in range(600)]
            data.extend(
                (len(ASSETS), j, j + 56, 0, np.array([j, j % 8, j % 12]), 0.25, rate)
                for j in [60, 130, 550, t]
            )
            proof = [{}]
            out, _ = fit_predict(data, np.array([t]), "fund", proof, True)
            self.assertEqual(proof[0]["fund"]["train_n"], 600)
            return out

        self.assertEqual(probe(8.0), probe(-8.0))

    def test_target_face_and_capital(self):
        c = market()
        c.asset = "BTC"
        b = play(c, DAYS, POLICY, FREE, 50000.0)
        self.assertEqual(b.initial, 50000.0)
        self.assertEqual(b.volume, 60000.0)
        self.assertAlmostEqual(b.pnl.sum(), 0.0)

    def test_single_cancelled_settlement(self):
        from inverse_panel import CANCELLED, validate_anchors

        hits = np.arange(CANCELLED + 24) % 8 == 0
        with self.assertRaises(ValueError):
            validate_anchors(hits)
        hits[CANCELLED] = False
        validate_anchors(hits)
        hits[CANCELLED + 8] = False
        with self.assertRaises(ValueError):
            validate_anchors(hits)

    def test_sources_disjoint(self):
        self.assertEqual(len(set(files(DEV))), 2208)
        self.assertFalse(set(files(DEV)) & set(files(TEST)))
        self.assertEqual(clock(index(date(2024, 2, 29))), date(2024, 2, 29))
        self.assertGreater(MIN_OPEN * FACE, SWEEP)

    def test_short_profit_in_coins(self):
        open_flow, _, _ = inverse_trade(0, 1, 100.0, 100.0, FREE)
        close_flow, _, _ = inverse_trade(0, -1, 80.0, 80.0, FREE)
        self.assertAlmostEqual(open_flow + close_flow, 0.025)
        self.assertAlmostEqual((open_flow + close_flow) * 80.0, 2.0)

    def test_matched_wealth_constant(self):
        c = market()
        for k in (SPOT, PERP):
            tape = c.legs[k].data
            x = np.linspace(150.0, 15.0, len(tape))
            tape[:, [VWAP, CLOSE, MARK, START_MARK]] = x[:, None]
        b = play(c, DAYS, POLICY, FREE)
        np.testing.assert_allclose(b.value, b.initial, rtol=0, atol=1e-8)
        self.assertAlmostEqual(b.served, 7 * 24)

    def test_funding_wallet(self):
        c = market()
        c.rates[::8] = 0.0001
        c.rates[72] = 0.05
        b = play(c, DAYS, POLICY, FREE)
        self.assertAlmostEqual(b.payments, LOTS * FACE * 0.0001 * 21)
        self.assertAlmostEqual(b.pnl.sum(), b.payments)
        self.assertEqual(b.spot_trades, 2)

    def test_crypto_fees_and_spot_charges(self):
        c = market()
        b = play(c, DAYS, POLICY, BASE)
        self.assertAlmostEqual(b.pnl.sum(), -b.fees - b.slippage)
        self.assertGreater(b.fees, 0.0)
        self.assertGreater(b.slippage, 0.0)
        self.assertAlmostEqual(b.min_cover, 1.0)
        self.assertGreater(convert(0.2, 100.0, BASE)[0], 0.0)
        self.assertLess(convert(-0.2, 100.0, BASE)[0], -20.0)

    def test_minimum_collateral_and_partial_fill(self):
        c = market()
        c.legs[PERP].data[73, VOL] = 20.0
        c.legs[PERP].data[74, VOL] = 100.0
        b = play(c, DAYS, POLICY, BASE)
        self.assertEqual(b.partial_hours, 2)
        self.assertAlmostEqual(b.value[1], b.initial)
        self.assertLess(b.value[2], b.initial)
        self.assertGreater(b.min_cover, 0.1)
        c.legs[PERP].data[240:, VOL] = 0.0
        with self.assertRaises(Incomplete):
            play(c, DAYS, POLICY, BASE)

    def test_no_carry_cash_fallback(self):
        c = market()
        b = play(c, DAYS, [("reserve", -1.0, {})] * len(DAYS))
        self.assertEqual(b.served, 0.0)
        self.assertEqual(b.pnl.sum(), 0.0)
        self.assertEqual(request(c, 15, None, ("reserve", 2.0, {})), PERP)
        self.assertIsNone(request(c, 15, 0, ("reserve", -2.0, {})))

    def test_forward_labels_and_past_only_predictors(self):
        c = market()
        rates, _ = observations(c)
        old = rates[0]
        c.rates[91 * 24 :] = 0.001
        after = observations(c)[0][0]
        np.testing.assert_array_equal(old[4], after[4])
        self.assertNotEqual(old[-1], after[-1])
        self.assertEqual(after[2] - after[1], 56)
