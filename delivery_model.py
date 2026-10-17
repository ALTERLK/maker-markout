"""Walk-forward opportunity cost of replacing a linear perpetual with a future."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from sklearn.ensemble import ExtraTreesRegressor
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from archives import SYMBOLS
from carry_data import CLOSE, FLOW, OPEN, VOLUME, calendar, offset
from carry_model import windows
from delivery_panel import PERP, ROLL

WINDOW = 56
LAGS = (7, 28, 91)
METHODS = ("ridge", "trees", "blend")
RULES = ("perpetual", "near", "far", "trailing28", "trailing91")
INPUTS = ("eth", "fund7", "fund28", "fund91", "discount", "sell_pressure", "drift", "rv")
WARM = max(LAGS)


def examples(d):
    """Cash paid on an unchanged short over 56 days, in bp/day of initial spot."""
    days = np.arange(WARM, d.n)
    h = days * 24

    def past(x, k):
        u = np.r_[0.0, np.cumsum(x, dtype=float)]
        return u[h] - u[h - k * 24]

    s, p = d.spot[:, CLOSE], d.perp
    r = np.diff(np.log(s), prepend=np.log(s[0]))
    parts = [
        np.full(len(h), float(d.symbol == SYMBOLS[1])),
        *(past(d.rates, k) * 1e4 / k for k in LAGS),
        past(1 - p[:, CLOSE] / s, 7) * 1e4 / 168,
        -past(p[:, FLOW], 7) / np.maximum(1.0, past(p[:, VOLUME], 7)),
        past(r, 28),
        np.sqrt(np.maximum(0.0, past(r**2, 28) / 28)),
    ]
    x = np.column_stack(parts)
    if x.shape != (len(h), len(INPUTS)) or not np.isfinite(x).all():
        raise ValueError("Non-finite predictor")
    a = h + 1
    b = a + 24 * WINDOW
    ix = np.flatnonzero(b < len(s))
    ix = ix[d.available[a[ix]] & d.available[b[ix]]]
    y = np.full(len(h), np.nan)
    c = np.cumsum(d.cashflow)
    y[ix] = (c[b[ix]] - c[a[ix]]) * 1e4 / (WINDOW * d.spot[a[ix], OPEN])
    return days, x, y


def training(dates, y, first):
    # The last included label ends at 01 UTC at least 47 hours before refit.
    return np.isfinite(y) & (dates + WINDOW + 2 <= first)


def fit(x, y, z, age):
    # Bound the influence of short-lived funding spikes. Do not clip evaluation P&L.
    weights = 2.0 ** (-age / 365)
    ys = np.clip(y, -6, 9)
    scaler = StandardScaler().fit(x, sample_weight=weights)
    linear = Ridge(alpha=weights.sum() * 0.5)
    linear.fit(scaler.transform(x), ys, sample_weight=weights)
    r = linear.predict(scaler.transform(z))
    trees = ExtraTreesRegressor(
        n_estimators=96, max_depth=3, min_samples_leaf=90, max_features=0.75, n_jobs=1, random_state=417
    )
    trees.fit(x, ys, sample_weight=weights)
    t = trees.predict(z)
    return {"ridge": r, "trees": t, "blend": (r + t) / 2}


@dataclass
class Forecast:
    days: np.ndarray
    values: dict
    actual: np.ndarray
    vintages: list


def forecast(panel, start):
    if tuple(p.d.symbol for p in panel) != SYMBOLS or len({p.d.n for p in panel}) != 1:
        raise ValueError("Unaligned asset calendars")
    sets = [examples(p.d) for p in panel]
    dates, x, y = [np.concatenate(block) for block in zip(*sets, strict=True)]
    days = np.arange(offset(start), panel[0].d.n)
    keep = dates >= days[0]
    scores = {m: np.full(len(dates), np.nan) for m in METHODS}
    for k in (28, 91):
        scores[f"trailing{k}"] = x[:, INPUTS.index(f"fund{k}")]
    records = []
    with threadpool_limits(limits=1):
        for first, stop in windows(days):
            ok = training(dates, y, first)
            if ok.sum() < 900:
                raise ValueError("Insufficient training history")
            use = (dates >= first) & (dates < stop)
            records.append(
                dict(
                    first=str(calendar(first)),
                    last=str(calendar(stop - 1)),
                    last_label_end=str(calendar(dates[ok].max() + WINDOW)),
                    train_n=int(ok.sum()),
                    scored_n=int(use.sum()),
                )
            )
            out = fit(x[ok], y[ok], x[use], first - WINDOW - dates[ok])
            for m, v in out.items():
                scores[m][use] = v
    if not all(np.isfinite(v[keep]).all() for v in scores.values()):
        raise ArithmeticError("Missing score")
    return Forecast(
        days, {k: v[keep].reshape(2, -1) for k, v in scores.items()}, y[keep].reshape(2, -1), records
    )


def choose(chain, day, old, rule, cost):
    """All scores in bp of spot, accounting for the replacement hedge's funding."""
    if isinstance(rule, tuple):
        mode, rule = rule
        if mode == "hold" and old and old - day > ROLL:
            return old
        if (
            mode == "weekly"
            and old is not None
            and (not old or old - day > ROLL)
            and calendar(day).weekday() != 0
        ):
            return old
    if rule == "perpetual":
        return PERP
    menu = chain.menu(day)
    if rule in ("near", "far", "longest"):
        if old and old - day > ROLL and (rule != "longest" or not menu or menu[-1] <= old):
            return old
        return (menu[0] if rule == "near" else menu[-1]) if menu else PERP
    if old and old - day > ROLL and old not in menu:
        return old
    score = {PERP: 0.0}
    if isinstance(rule, dict):
        if sorted(rule) != menu or not all(np.isfinite(v) for v in rule.values()):
            raise ValueError("Incomplete projected spreads")
        score.update(rule)
    else:
        if not isinstance(rule, (float, np.floating, int)) or not np.isfinite(rule):
            raise ValueError("Expected a daily funding estimate")
        for k in menu:
            score[k] = chain.spread[k][day] - (k - day) * rule
    best = max(score, key=score.get)
    if old is None or old not in score:
        # A mandatory trade pays a crossing whichever contract wins.
        return max(score, key=lambda k: score[k] - 2 * cost(k))
    if best == old:
        return old
    # Require enough estimated spread to cross out and back on both contracts.
    hurdle = 2 * (cost(old) + cost(best))
    return best if score[best] - score[old] > hurdle else old
