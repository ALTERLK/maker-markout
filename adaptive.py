"""Learn corrections to trailing funding and constant-yield run-off with purged monthly fits."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from archives import SYMBOLS
from carry_data import CLOSE, FLOW, OPEN, VOLUME, calendar, offset
from carry_model import windows
from delivery_panel import ROLL

REFERENCE = "average_trailing28"
WARM = 91
H = 56
FUND = "funding"
CURVE = "curve"
BOTH = "joint"
CANDIDATES = (FUND, CURVE, BOTH, "fast", "blend")
CONTROLS = (
    REFERENCE,
    "same_window28",
    "trailing28",
    "near",
    "far",
    "longest",
    "perpetual",
    "average_trailing7",
    "average_trailing91",
)


@dataclass
class Signals:
    days: np.ndarray
    values: dict
    vintages: list
    accuracy: dict


def samples(chain, asset):
    d = chain.d
    t = np.arange(WARM, d.n)
    hour = t * 24

    def mean(x, n):
        a = np.r_[0.0, np.cumsum(x)]
        return (a[hour] - a[hour - 24 * n]) / n

    rates = 1e4 * d.rates
    s = d.spot[:, CLOSE]
    p = d.perp
    basis = (p[:, CLOSE] / s - 1) * 1e4
    returns = np.diff(np.log(s), prepend=np.log(s[0]))
    f1, f7, f28, f91 = [mean(rates, n) for n in (1, 7, 28, 91)]
    context = mean(np.abs(rates), 28)
    # Bounded ratios allow transfer between low and high nominal yield regimes.
    scale = 1 + context
    f_inputs = np.column_stack(
        [
            (f1 - f7) / scale,
            (f7 - f28) / scale,
            (f28 - f91) / scale,
            (mean(basis, 1) - mean(basis, 7)) / 24 / scale,
            (mean(basis, 7) - mean(basis, 28)) / 24 / scale,
            (mean(np.minimum(rates, 1), 28) - f28) / scale,
            mean(p[:, FLOW], 7) / np.maximum(1, mean(p[:, VOLUME], 7)),
            mean(returns, 7) * 7,
            mean(returns, 28) * 28,
            np.sqrt(np.maximum(0, mean(returns**2, 28))),
        ]
    )
    if not np.isfinite(f_inputs).all():
        raise ValueError("Nonfinite history")
    funding = np.cumsum(d.cashflow)
    base = []
    quarter = []
    for i, day in enumerate(t):
        a = day * 24 + 1
        for n in (14, H):
            b = a + n * 24
            target = np.nan
            if b < len(s) and d.available[a] and d.available[b]:
                target = (funding[b] - funding[a]) * 1e4 / (d.spot[a, OPEN] * n)
            base.append(
                (asset, day, day + n, 0, n, f_inputs[i], f28[i], scale[i], target, f7[i], f91[i])
            )
        menu = chain.menu(day)
        for k in menu:
            tenor = k - day
            yld = chain.spread[k][day] / tenor
            nearby = chain.spread[menu[0]][day] / (menu[0] - day)
            far = chain.spread[menu[-1]][day] / (menu[-1] - day)
            vol = scale[i]

            def change(lag):
                old = chain.spread[k][day - lag]
                return (yld - old / (tenor + lag)) / vol if np.isfinite(old) else 0.0

            u = np.r_[
                f_inputs[i],
                (yld - f28[i]) / vol,
                tenor / 180,
                (far - nearby) / vol,
                change(1),
                change(7),
                change(28),
            ]
            q = chain.legs[k]
            for n in (14, H):
                life = min(tenor - ROLL, n)
                b = a + life * 24
                target = np.nan
                if b < len(s) and d.available[a] and d.available[b] and q.liquid[a] and q.liquid[b]:
                    sale = q.bars[a, OPEN] - p[a, OPEN]
                    cover = q.bars[b, OPEN] - p[b, OPEN]
                    target = (sale - cover - (funding[b] - funding[a])) * 1e4 / (d.spot[a, OPEN] * life)
                quarter.append(
                    (asset, day, day + life, k, n, u, yld - f28[i], vol, target, f7[i], f91[i])
                )
    return base, quarter


def correction(x, y, new, age):
    w = 2.0 ** (-age / 365)
    scaler = StandardScaler().fit(x, sample_weight=w)
    z = np.clip(scaler.transform(x), -4, 4)
    next_z = np.clip(scaler.transform(new), -4, 4)
    fit = Ridge(alpha=w.sum() * 0.50)
    fit.fit(z, np.clip(y, -2.0, 2.0), sample_weight=w)
    return fit.predict(next_z)


def predict(entries, days, audit, name):
    asset, t, end, k, h, x, anchor, scale, response, f7, f91 = [
        np.asarray(arr) for arr in zip(*entries, strict=True)
    ]
    estimated = np.full(len(t), np.nan)
    for (start, stop), record in zip(windows(days), audit, strict=True):
        eligible = (end + 2 <= start) & np.isfinite(response)
        predict = (t >= start) & (t < stop)
        for horizon in (14, H):
            use = eligible & (h == horizon)
            test = predict & (h == horizon)
            if use.sum() < 300:
                raise ValueError("Training sample is too short")
            record[name + str(horizon)] = dict(
                train=int(use.sum()), latest=str(calendar(end[use].max())), score=int(test.sum())
            )
            if not test.any():
                continue
            resid = (response[use] - anchor[use]) / scale[use]
            shift = correction(x[use], resid, x[test], start - end[use])
            estimated[test] = anchor[test] + shift * scale[test]
    new = t >= days[0]
    if not np.isfinite(estimated[new]).all():
        raise ValueError("Failed to produce all forecasts")
    results = {}
    for i in np.flatnonzero(new):
        results[asset[i], t[i], k[i], h[i]] = (estimated[i], anchor[i], f7[i], f91[i])
    quality = {}
    for horizon in (14, H):
        valid = new & np.isfinite(response) & (h == horizon)
        quality[str(horizon)] = {"count": int(valid.sum())}
        for method, s in [("learned", estimated), ("prior", anchor)]:
            delta = s[valid] - response[valid]
            quality[str(horizon)][method] = dict(
                mae=round(float(abs(delta).mean()), 6), bias=round(float(delta.mean()), 6)
            )
    return results, quality


def build(chains, start):
    if tuple(c.d.symbol for c in chains) != SYMBOLS or len({c.d.n for c in chains}) != 1:
        raise ValueError("Unaligned panel")
    days = np.arange(offset(start), chains[0].d.n)
    obs = [samples(c, i) for i, c in enumerate(chains)]
    audit = [{"asof": str(calendar(d))} for d, _ in windows(days)]
    with threadpool_limits(limits=1):
        fund, ef = predict([z for a, _ in obs for z in a], days, audit, "fund")
        terms, et = predict([z for _, b in obs for z in b], days, audit, "spread")
    all_keys = (
        *CANDIDATES,
        REFERENCE,
        "same_window28",
        "trailing28",
        "average_trailing7",
        "average_trailing91",
    )
    actions = {key: [[{} for _ in days] for _ in chains] for key in all_keys}
    for i, c in enumerate(chains):
        for j, d in enumerate(days):
            f, prior, f7, f91 = fund[i, d, 0, H]
            f14 = fund[i, d, 0, 14][0]
            for k in c.menu(d):
                tenor = k - d
                life = min(tenor - ROLL, H)
                v = c.spread[k][d]
                y = terms[i, d, k, H][0]
                y14 = terms[i, d, k, 14][0]

                def put(method, score, i=i, j=j, k=k):
                    actions[method][i][j][int(k)] = float(score)

                put("trailing28", v - prior * tenor)
                put("same_window28", 0.5 * (v - prior * tenor) * (1 + min(14, life) / tenor))
                for field, r in [
                    (REFERENCE, prior),
                    ("average_trailing7", f7),
                    ("average_trailing91", f91),
                ]:
                    adj = v - r * tenor
                    put(field, 0.5 * (adj + adj * life / tenor))
                put(FUND, 0.5 * (v - tenor * f + life * (v / tenor - f)))
                put(CURVE, 0.5 * (v - tenor * prior + life * y))
                joint = 0.5 * (v - tenor * f + life * y)
                fast = 0.5 * (v - tenor * f14 + min(14, life) * y14)
                put(BOTH, joint)
                put("fast", fast)
                put("blend", 0.5 * (joint + fast))
    return Signals(days, actions, audit, {"funding": ef, "relative": et})
