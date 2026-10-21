"""Funding and relative carry on equal-dollar inverse contracts."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from carry_data import offset
from carry_model import windows
from delivery_model import ROLL, WARM, WINDOW
from inverse_archives import TARGETS
from inverse_panel import (
    ASSETS,
    CLOSE,
    FIRST,
    FLOW,
    PERP,
    SPOT,
    START_MARK,
    VOL,
    VWAP,
    clock,
    index,
)

ACTIVE = "anchored"
LEARNED = (ACTIVE, "unanchored")
SIGNALS = (*LEARNED, "trailing28", "trailing91")
BOOKS = (*SIGNALS, "perpetual", "near", "far", "longest")


def observations(panel):
    p = panel.legs[PERP].data
    s = panel.legs[SPOT].data
    idx = (ASSETS + TARGETS).index(panel.asset)
    identity = np.eye(len(ASSETS))[idx] if idx < len(ASSETS) else np.full(len(ASSETS), 1 / len(ASSETS))
    d = np.arange(WARM, panel.n)
    h = d * 24

    def past(x, k):
        y = np.r_[0.0, np.cumsum(x, dtype=float)]
        return y[h] - y[h - k * 24]

    returns = np.diff(np.log(s[:, CLOSE]), prepend=np.log(s[0, CLOSE]))
    signed = panel.rates * s[:, CLOSE] / p[:, START_MARK] * 1e4
    f7, f28, f91 = (past(signed, j) / j for j in (7, 28, 91))
    x = np.column_stack(
        [
            np.clip(f7, -9, 9),
            np.clip(f28, -9, 9),
            np.clip(f91, -9, 9),
            past(s[:, CLOSE] / p[:, CLOSE] - 1, 7) * 1e4 / 168,
            -past(p[:, FLOW], 7) / np.maximum(1.0, past(p[:, VOL], 7)),
            past(returns, 28),
            np.sqrt(np.maximum(0.0, past(returns**2, 28) / 28)),
            np.repeat(identity[None, :], len(d), axis=0),
        ]
    )
    if not np.isfinite(x).all():
        raise ValueError("Bad feature panel")
    funding = np.cumsum(signed)
    rates = []
    spreads = []
    for i, t in enumerate(d):
        a = int(t) * 24 + 1
        b = a + 24 * WINDOW
        y = (funding[b] - funding[a]) / WINDOW if b < len(s) else np.nan
        rates.append((idx, t, t + WINDOW, PERP, x[i], x[i, 1], y))
        for k in panel.menu(t):
            tenor = k - t
            duration = min(tenor - ROLL, WINDOW)
            b = a + 24 * duration
            q = panel.legs[k]
            y = np.nan
            if (
                b < len(s)
                and min(s[a, VOL], s[b, VOL], p[a, VOL], p[b, VOL], q.row(a)[VOL], q.row(b)[VOL]) > 0
            ):

                def premium(h):
                    return 1e4 * s[h, VWAP] * (1 / p[h, VWAP] - 1 / q.row(h)[VWAP])

                y = (premium(a) - premium(b) - funding[b] + funding[a]) / duration
            daily = panel.spread[k][t] / tenor
            prior = daily - x[i, 1]
            features = np.r_[x[i], daily, tenor / 180.0, prior]
            spreads.append((idx, t, t + duration, k, features, prior, y))
    return rates, spreads


def estimate(x, y, x_next, age):
    weights = 2.0 ** (-age / 365.0)
    scale = StandardScaler().fit(x, sample_weight=weights)
    ridge = Ridge(alpha=0.5 * weights.sum())
    ridge.fit(scale.transform(x), np.clip(y, -6.0, 9.0), sample_weight=weights)
    return ridge.predict(scale.transform(x_next))


@dataclass
class Scores:
    days: np.ndarray
    actions: dict
    audit: list
    errors: dict
    funding: dict


def fit_predict(rows, days, tag, audit, transfer=False):
    asset, t, end, expiry, x, prior, y = [np.array(a) for a in zip(*rows, strict=True)]
    scores = {m: np.full(len(t), np.nan) for m in LEARNED}
    shift = offset(FIRST)
    use = asset >= len(ASSETS) if transfer else asset < len(ASSETS)
    for (left, right), entry in zip(windows(days + shift), audit, strict=True):
        first, stop = left - shift, right - shift
        train = (end + 2 <= first) & np.isfinite(y) & (asset < len(ASSETS))
        test = (t >= first) & (t < stop) & use
        if train.sum() < 500:
            raise ValueError("Short training history")
        entry[tag] = dict(
            train_n=int(train.sum()), score_n=int(test.sum()), latest_label=str(clock(end[train].max()))
        )
        if not test.any():
            continue
        age = first - end[train]
        scores["unanchored"][test] = estimate(x[train], y[train], x[test], age)
        adj = estimate(x[train], y[train] - prior[train], x[test], age)
        scores[ACTIVE][test] = prior[test] + adj
    ix = np.flatnonzero((t >= days[0]) & use)
    if not all(np.isfinite(v[ix]).all() for v in scores.values()):
        raise ValueError("Incomplete estimates")
    scored = {}
    for j in ix:
        key = (int(asset[j]) - len(ASSETS) * int(transfer), int(t[j]), int(expiry[j]))
        scored[key] = {m: float(v[j]) for m, v in scores.items()}
        daily = prior[j] + x[j, 1] if tag == "term" else 0.0
        for col, method in ((1, "trailing28"), (2, "trailing91")):
            scored[key][method] = float(daily - x[j, col] if tag == "term" else x[j, col])
    valid = ix[np.isfinite(y[ix])]
    detail = {"matured": len(valid)}
    for m in SIGNALS:
        v = np.array(
            [scored[(asset[j] - len(ASSETS) * int(transfer), t[j], expiry[j])][m] for j in valid]
        )
        detail[m] = dict(
            mae=round(float(np.mean(abs(v - y[valid]))), 6), bias=round(float(np.mean(v - y[valid])), 6)
        )
    return scored, detail


def predict(panel, start, targets=None):
    if tuple(c.asset for c in panel) != ASSETS or len({c.n for c in panel}) != 1:
        raise ValueError("Panel universe changed")
    days = np.arange(index(start), panel[0].n)
    if targets is not None and tuple(c.asset for c in targets) != TARGETS:
        raise ValueError("Wrong held-out instruments")
    train = panel
    if targets is not None:
        panel = targets
    all_rows = [observations(c) for c in train + (targets or [])]
    audit = [{"asof": str(clock(first - offset(FIRST)))} for first, _ in windows(days + offset(FIRST))]
    with threadpool_limits(limits=1):
        fund, err_f = fit_predict(
            [r for a, b in all_rows for r in a], days, "fund", audit, targets is not None
        )
        term, err_t = fit_predict(
            [r for a, b in all_rows for r in b], days, "term", audit, targets is not None
        )
    actions = {m: [[{} for t in days] for c in panel] for m in SIGNALS}
    for i, c in enumerate(panel):
        for j, d in enumerate(days):
            for k in c.menu(d):
                for m in SIGNALS:
                    convergence = c.spread[k][d] - (k - d) * fund[i, d, PERP][m]
                    direct = min(WINDOW, k - d - ROLL) * term[i, d, k][m]
                    actions[m][i][j][k] = 0.5 * (convergence + direct)
    daily = {
        m: np.array([[fund[i, d, PERP][m] for d in days] for i in range(len(panel))]) for m in SIGNALS
    }
    return Scores(days, actions, audit, {"funding": err_f, "relative": err_t}, daily)
