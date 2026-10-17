"""Predict the incremental value of a dated hedge at a finite exit horizon."""

from __future__ import annotations

import numpy as np
from threadpoolctl import threadpool_limits

from carry_data import OPEN
from carry_model import windows
from delivery_model import METHODS, ROLL, WARM, WINDOW, examples, fit


def curves(chain):
    """The response includes both the resale spread and foregone funding."""
    d = chain.d
    _, x, _ = examples(d)
    cash = np.cumsum(d.cashflow)
    rows = []
    for t in range(WARM, d.n):
        for k in chain.menu(t):
            tenor = k - t
            duration = min(tenor - ROLL, WINDOW)
            a = t * 24 + 1
            b = a + 24 * duration
            q = chain.legs[k]
            target = np.nan
            if b < len(cash) and d.available[a] and d.available[b] and q.liquid[a] and q.liquid[b]:
                sale = q.bars[a, OPEN] - d.perp[a, OPEN]
                cover = q.bars[b, OPEN] - d.perp[b, OPEN]
                target = (sale - cover - (cash[b] - cash[a])) * 1e4 / (d.spot[a, OPEN] * duration)
            rate = chain.spread[k][t] / tenor
            # Include the cross-sectional yield and maturity, not the expiry ID.
            extras = np.array([rate, tenor / 180, rate - x[t - WARM, 2]])
            rows.append((t, t + duration, k, duration, np.r_[x[t - WARM], extras], target))
    return rows


def add_relative(chains, f):
    parts = [curves(c) for c in chains]
    obs = [(i, *r) for i, rows in enumerate(parts) for r in rows]
    asset, t, end, contract, holding, x, target = [np.array(a) for a in zip(*obs, strict=True)]
    estimates = {m: np.full(len(t), np.nan) for m in METHODS}
    with threadpool_limits(limits=1):
        for (start, stop), audit in zip(windows(f.days), f.vintages, strict=True):
            train = (end + 2 <= start) & np.isfinite(target)
            test = (t >= start) & (t < stop)
            if train.sum() < 900:
                raise ValueError("Short history for spread regressions")
            audit["spread_train_n"] = int(train.sum())
            audit["spread_scored_n"] = int(test.sum())
            audit["spread_min_gap"] = int(start - end[train].max())
            if not test.any():
                continue
            out = fit(x[train], target[train], x[test], start - end[train])
            for m, v in out.items():
                estimates[m][test] = v
    idx = np.flatnonzero(t >= f.days[0])
    for method, v in estimates.items():
        if not np.isfinite(v[idx]).all():
            raise ValueError("Unscored term")
        table = [[{} for _ in f.days] for _ in chains]
        for j in idx:
            table[asset[j]][t[j] - f.days[0]][int(contract[j])] = float(holding[j] * v[j])
        f.values["spread_" + method] = table
    return f


def signals(chains, f):
    """Development candidates. Each day uses that morning's pre-trade inputs."""
    for m in (*METHODS, "trailing28", "trailing91"):
        output = {k: [[] for _ in chains] for k in ("cap", "confirm", "average")}
        for i, c in enumerate(chains):
            for j, day in enumerate(f.days):
                rate = f.values[m][i, j]
                levels = {k: {} for k in output}
                for k in c.menu(day):
                    t = k - day
                    v = c.spread[k][day] - t * rate
                    h = min(t - ROLL, WINDOW)
                    y = f.values["spread_" + m][i][j][k] if m in METHODS else v * h / t
                    levels["cap"][k] = v * h / t
                    levels["confirm"][k] = v if v <= 0 or y > 0 else 0.0
                    levels["average"][k] = 0.5 * (v + y)
                for typ in output:
                    output[typ][i].append(levels[typ])
        for typ, result in output.items():
            if m in METHODS or typ == "average":
                f.values[typ + "_" + m] = result
    for control in (*METHODS, "trailing28", "trailing91"):
        for policy in ("weekly", "hold"):
            f.values[policy + "_" + control] = [[(policy, r) for r in row] for row in f.values[control]]
    return f
