"""Opportunity value of retaining a dated hedge when switching later is possible."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from threadpoolctl import threadpool_limits

from adaptive import Signals
from archives import SYMBOLS
from carry_data import CLOSE, FLOW, OPEN, VOLUME, calendar, offset
from carry_model import windows
from delivery_book import BASE
from delivery_panel import PERP, ROLL
from positioning_data import changes
from reference_model import fit
from reference_panel import prior_sum

WINDOW = 28
REVIEW = (3, 7, 14)
WARM = 91
HAIRCUT = 0.80
MODEL = "switch_value"
PLAIN = "switch_prior"
HOME = "without_positioning"
EXTRA = ("no_haircut", "strong_haircut", "position_only", "weekly_value", "uncentred")
CONTRASTS = (MODEL, PLAIN, HOME, *EXTRA)
CROSS = BASE.one_way(PERP) + BASE.one_way(1)


@dataclass
class Opportunities:
    asset: np.ndarray
    day: np.ndarray
    expiry: np.ndarray
    x: np.ndarray
    prior: np.ndarray
    scale: np.ndarray
    observed: np.ndarray
    increments: np.ndarray
    crossing: np.ndarray

    @property
    def life(self):
        return np.minimum(WINDOW, self.expiry - self.day - ROLL)


def rows(c, aux, i):
    d = c.d
    if len(aux) != d.n:
        raise ValueError("Inconsistent positioning calendar")
    rates = 1e4 * d.rates
    f1, f7, f28 = (prior_sum(rates, n) / n for n in (1, 7, 28))
    scale = 1 + prior_sum(abs(rates), 28) / 28
    spot = d.spot[:, CLOSE]
    prem = (d.perp[:, CLOSE] / spot - 1) * 1e4
    b1, b7, b28 = (prior_sum(prem, n) / (24 * n) for n in (1, 7, 28))
    flow = prior_sum(d.perp[:, FLOW], 7) / np.maximum(1, prior_sum(d.perp[:, VOLUME], 7))
    returns = prior_sum(np.diff(np.log(spot), prepend=np.log(spot[0])), 7)
    paid = np.cumsum(d.cashflow)
    for t in range(WARM, d.n):
        menu = c.menu(t)
        if not menu:
            continue
        pos, observed = changes(aux, t)
        s = scale[t]
        slope = c.spread[menu[-1]][t] / (menu[-1] - t) - c.spread[menu[0]][t] / (menu[0] - t)
        for k in menu:
            p = c.spread[k][t]
            rate = p / (k - t)
            x = [
                (rate - f7[t]) / s,
                (rate - f28[t]) / s,
                slope / s,
                (b1[t] - b7[t]) / s,
                (b7[t] - b28[t]) / s,
                (f1[t] - f7[t]) / s,
                (f7[t] - f28[t]) / s,
                flow[t],
                returns[t],
                *pos,
            ]
            # Labels alone can read these future trades. If a print is missing
            # leave the label unavailable and still score the opportunity.
            v = np.full(WINDOW, np.nan)
            fee = np.full(WINDOW + 1, np.nan)
            q = c.legs[k]
            n = min(WINDOW, k - t - ROLL, d.n - 1 - t)
            h = (t + np.arange(n + 1)) * 24 + 1
            seen = q.liquid[h] & d.available[h]
            ref = d.spot[h[0], OPEN]
            if seen[0]:
                dated, perp = q.bars[h, OPEN], d.perp[h, OPEN]
                pair = (-np.diff(dated - perp) - np.diff(paid[h])) * 1e4 / ref
                v[:n] = np.where(seen[:-1] & seen[1:], pair, np.nan)
                fee[: n + 1] = (dated * BASE.one_way(k) + perp * BASE.one_way(PERP)) / ref
            yield (i, t, k, x, np.clip(p - (k - t) * f28[t], -CROSS, CROSS), s, observed, v, fee)


def collect(chains, aux):
    data = [r for i, (c, a) in enumerate(zip(chains, aux, strict=True)) for r in rows(c, a, i)]
    out = Opportunities(*(np.asarray(b) for b in zip(*data, strict=True)))
    if not np.isfinite(out.x).all():
        raise ValueError("Incomplete feature vector")
    return out


def target(data, every):
    """Historical difference of two optimal continuation values, in bp.

    At a review the leg with the lower value can switch. Its shortfall is
    bounded by the cost of crossing both contracts. Do not charge the first
    trade here. The decision compares this value with the current cost.
    """
    if every < 1:
        raise ValueError("A positive review interval is required")
    life = data.life
    fee = data.crossing
    roll = data.expiry - data.day - ROLL <= WINDOW
    out = np.where(roll, -fee[np.arange(len(life)), life], 0.0)
    for i in range(WINDOW - 1, -1, -1):
        diff = out + data.increments[:, i]
        if i and i % every == 0:
            diff = np.clip(diff, -fee[:, i], fee[:, i])
        out = np.where(life > i, diff, out)
    return out


def forecasts(data, days):
    d = data.day
    audit = [{"asof": str(calendar(a))} for a, _ in windows(days)]
    fields = {
        MODEL: slice(None),
        HOME: slice(None, -5),
        "position_only": slice(-5, None),
        "uncentred": slice(None),
    }
    results = {k: [] for k in fields}
    info = {
        "opportunities": int((d >= days[0]).sum()),
        "complete": int(((d >= days[0]) & (data.observed == 5)).sum()),
    }
    stop = d + data.life
    for n in REVIEW:
        cash = target(data, n)
        denom = np.sqrt(np.minimum(data.life, n) * (data.expiry - d + 28) * data.scale)
        out = {key: np.full(len(d), np.nan) for key in fields}
        for (a, b), log in zip(windows(days), audit, strict=True):
            ok = (stop + 2 <= a) & np.isfinite(cash)
            use = (d >= a) & (d < b)
            if ok.sum() < 200:
                raise ValueError("Insufficient training sample")
            log[f"review_{n}"] = dict(
                train=int(ok.sum()), latest=str(calendar(stop[ok].max())), score=int(use.sum())
            )
            if not use.any():
                continue
            w = 2.0 ** ((stop[ok] - a) / 365)
            y = (cash[ok] - data.prior[ok]) / denom[ok]
            for key, ix in fields.items():
                # Keep the prior at a typical historical state. Intercept
                # remains zero after centring on the training sample.
                mu = 0.0 if key == "uncentred" else np.average(data.x[ok, ix], axis=0, weights=w)
                r = fit(data.x[ok, ix] - mu, y, w, data.x[use, ix] - mu, False)
                out[key][use] = data.prior[use] + denom[use] * r
        valid = (d >= days[0]) & np.isfinite(cash)
        diag = {"n": int(valid.sum())}
        for key, values in {**out, PLAIN: data.prior}.items():
            if key in results:
                results[key].append(values)
            f = values[valid]
            v = cash[valid]
            diag[key] = {
                "mae": round(float(abs(f - v).mean()), 6),
                "sign_match": round(float((np.sign(f) == np.sign(v)).mean()), 6),
            }
        info[f"review_{n}"] = diag
    mean = {k: np.mean(v, axis=0) for k, v in results.items()}
    # Each comparison already prices later hedge changes. Express a
    # single switch value on the existing round-trip hurdle scale.
    scores = {k: 2 * HAIRCUT * v for k, v in mean.items()}
    scores[PLAIN] = 2 * HAIRCUT * data.prior
    scores["no_haircut"] = 2 * mean[MODEL]
    scores["strong_haircut"] = 2 * 0.6 * mean[MODEL]
    scores["weekly_value"] = 2 * HAIRCUT * results[MODEL][REVIEW.index(7)]
    return scores, audit, info


def build(chains, aux, start):
    if tuple(c.d.symbol for c in chains) != SYMBOLS or len({c.d.n for c in chains}) != 1:
        raise ValueError("Unexpected panel")
    days = np.arange(offset(start), chains[0].d.n)
    data = collect(chains, aux)
    with threadpool_limits(limits=1):
        vec, logs, stats = forecasts(data, days)
    methods = {}
    use = np.flatnonzero(data.day >= days[0])
    for key, y in vec.items():
        if not np.isfinite(y[use]).all():
            raise ArithmeticError("Non-finite forecast")
        lookup = [[{} for _ in days] for _ in chains]
        for j in use:
            lookup[data.asset[j]][data.day[j] - days[0]][int(data.expiry[j])] = float(y[j])
        methods[key] = lookup
    return Signals(days, methods, logs, stats)
