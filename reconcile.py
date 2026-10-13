"""Independent cash-flow check for the two-leg account, without exporting position paths."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from acquire import ROOT
from archives import LOCK_DATE, SYMBOLS
from carry import LOCK, RESULT, SCENARIOS
from carry_data import load
from carry_model import forecasts, simulate


def reconstruct(d, days, score, gate, costs, *, orders=None):
    # Carry spot at its full cash purchase price. Track the short with synthetic
    # sale proceeds and an equal mark liability. No use of the P&L loop's deltas.
    free = 50_000.0
    qty = 0.0
    values = []
    count = 0
    lp, sp = d.spot, d.perp
    for index, day in enumerate(days):
        start = 24 * int(day)
        last = start - 1
        equity = free + qty * (lp[last, 3] - sp[last, 3])
        pct = qty * lp[last, 3] / equity
        target = qty
        if score[index] < (gate[1] if qty else gate[0]):
            target = 0.0
        elif pct < 0.2 or pct > 0.4:
            target = int(300 * equity / lp[last, 3]) / 1000.0
        for h in range(24):
            i = start + h
            if d.rates[i] != 0:
                payment = qty * d.mark[i, 0] * d.rates[i]
                free += payment * (costs.receipt if payment > 0 else 1.0)
            last_close = h == 23 and index == len(days) - 1
            if last_close or h == costs.delay:
                goal = 0.0 if last_close else target
                amount = goal - qty
                if amount and d.available[i]:
                    if orders is not None:
                        orders.append((i, amount))
                    adjust = costs.slip_bp / 10_000 * (1 if amount > 0 else -1)
                    spot = amount * lp[i, 0] * (1 + adjust)
                    perp = amount * sp[i, 0] * (1 - adjust)
                    free += (
                        perp
                        - spot
                        - abs(spot) * costs.spot_bp / 10_000
                        - abs(perp) * costs.perp_bp / 10_000
                    )
                    count += 1
                    qty = goal
            values.append(free + qty * (lp[i, 3] - sp[i, 3]))
    if qty != 0:
        raise ArithmeticError("Cash reconciliation found an open position")
    return np.array(values), count


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=ROOT / "local")
    args = p.parse_args()
    spec = json.loads(LOCK.read_text(encoding="utf8"))["selected"]
    expected = json.loads(RESULT.read_text(encoding="utf8"))
    asset = [load(args.cache, sym, evaluation=True) for sym in SYMBOLS]
    model = spec["model"]
    gate = (spec["entry"], spec["exit"])
    days, signals, _, _ = forecasts(asset, LOCK_DATE, (model,))
    worst = 0.0
    for key, cost in SCENARIOS.items():
        for tag, label in ((model, "ml"), ("always", "always")):
            book, sleeves = simulate(asset, days, signals[tag], gate, cost)
            for d, row, sleeve in zip(asset, signals[tag], sleeves, strict=True):
                equity, n = reconstruct(d, days, row, gate, cost)
                path = sleeve.hourly.ravel()
                worst = max(worst, float(np.max(np.abs(path - equity))))
                np.testing.assert_allclose(path, equity, rtol=0, atol=1e-6)
                if n != int((sleeve.opens + sleeve.closes + sleeve.resizes).sum()):
                    raise ArithmeticError("Rebalance counts differ")
            net = book.nav[-1] - book.initial
            np.testing.assert_allclose(net, expected["stress"][key][label]["net"], rtol=0, atol=1e-6)
    print(
        f"Reconciled {len(days) * 24 * 2 * 2 * len(SCENARIOS):,} hourly balances. Max error {worst:.2e} USDT."
    )


if __name__ == "__main__":
    main()
