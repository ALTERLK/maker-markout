"""Learn the value of two hedge choices at three horizons, with a common funding anchor."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from adaptive import Signals
from archives import SYMBOLS
from carry_data import CLOSE, FLOW, OPEN, VOLUME, calendar, offset
from carry_model import windows
from delivery_panel import ROLL
from reference_panel import prior_sum, reference_spreads

HORIZONS = (7, 14, 28)
WARM = 91
MODEL = "cross_venue"
PLAIN = "no_fit"
HOME = "single_venue"
CONTRASTS = (MODEL, PLAIN, HOME, "funding_only", "roll_only", "centred")
F_INPUTS = (
    "rate_1_7",
    "rate_7_28",
    "rate_28_91",
    "basis_1_7",
    "basis_7_28",
    "ref_1_7",
    "ref_7_28",
    "flow",
    "ret7",
    "ret28",
)
Q_INPUTS = ("gap", "ref_7_28", "basis_7_28", "rate_7_28", "flow", "ret7", "front_carry", "slope")
EXTERNAL = {"gap", "ref_1_7", "ref_7_28"}


@dataclass
class Frame:
    asset: np.ndarray
    day: np.ndarray
    k: np.ndarray
    premium: np.ndarray
    prior: np.ndarray
    scale: np.ndarray
    fund_x: np.ndarray
    roll_x: np.ndarray
    missing: np.ndarray
    future_rate: np.ndarray
    future_value: np.ndarray

    @property
    def tenor(self):
        return self.k - self.day


def observations(chain, feed, asset):
    d = chain.d
    ext = reference_spreads(chain, feed)
    f1, f7, f28, f91 = (prior_sum(1e4 * d.rates, n) / n for n in (1, 7, 28, 91))
    z1, z7, z28 = (prior_sum(1e4 * feed.rate, n, 1) / n for n in (1, 7, 28))
    scale = 1 + prior_sum(abs(d.rates) * 1e4, 28) / 28
    cash = np.cumsum(d.cashflow)
    spread = (d.perp[:, CLOSE] / d.spot[:, CLOSE] - 1) * 1e4
    b1, b7, b28 = (prior_sum(spread, n) / (n * 24) for n in (1, 7, 28))
    flow = prior_sum(d.perp[:, FLOW], 7) / np.maximum(1, prior_sum(d.perp[:, VOLUME], 7))
    spot = d.spot[:, CLOSE]
    r = np.diff(np.log(spot), prepend=np.log(spot[0]))
    macro = {
        "rate_1_7": (f1 - f7) / scale,
        "rate_7_28": (f7 - f28) / scale,
        "rate_28_91": (f28 - f91) / scale,
        "basis_1_7": (b1 - b7) / scale,
        "basis_7_28": (b7 - b28) / scale,
        "ref_1_7": (z1 - z7) / scale,
        "ref_7_28": (z7 - z28) / scale,
        "flow": flow,
        "ret7": prior_sum(r, 7),
        "ret28": prior_sum(r, 28),
    }
    for t in range(WARM, d.n):
        menu = chain.menu(t)
        if not menu:
            continue
        u = 24 * t + 1
        now = {k: x[t] for k, x in macro.items()}
        now["slope"] = (
            chain.spread[menu[-1]][t] / (menu[-1] - t) - chain.spread[menu[0]][t] / (menu[0] - t)
        ) / scale[t]
        for k in menu:
            p = chain.spread[k][t]
            q = chain.legs[k]
            missing = not np.isfinite(ext[k][t])
            now["gap"] = 0.0 if missing else (p - ext[k][t]) / ((k - t) * scale[t])
            now["front_carry"] = (p / (k - t) - f7[t]) / scale[t]
            # One historical observation per eligible contract and day.
            # The cash target needs a full holding horizon. The term
            # target may end sooner if a roll becomes compulsory.
            rate = []
            value = []
            for h in HORIZONS:
                life = min(h, k - t - ROLL)
                v = u + life * 24
                valid = (
                    v < len(spot) and d.available[u] and d.available[v] and q.liquid[u] and q.liquid[v]
                )
                if valid:
                    c = cash[v] - cash[u]
                    bp = 1e4 / d.spot[u, OPEN]
                    sale = q.bars[u, OPEN] - d.perp[u, OPEN]
                    cover = q.bars[v, OPEN] - d.perp[v, OPEN]
                    rate.append(c * bp / life if life == h else np.nan)
                    value.append((sale - cover - c) * bp)
                else:
                    rate.append(np.nan)
                    value.append(np.nan)
            yield (
                asset,
                t,
                k,
                p,
                f28[t],
                scale[t],
                [now[x] for x in F_INPUTS],
                [now[x] for x in Q_INPUTS],
                missing,
                rate,
                value,
            )


def dataset(chains, feeds):
    rows = [
        obs for i, (c, f) in enumerate(zip(chains, feeds, strict=True)) for obs in observations(c, f, i)
    ]
    frame = Frame(*(np.array(col) for col in zip(*rows, strict=True)))
    if not all(
        np.isfinite(x).all()
        for x in (frame.fund_x, frame.roll_x, frame.premium, frame.scale, frame.prior)
    ):
        raise ValueError("Non-finite input before scoring")
    return frame


def fit(x, y, w, new, centred=False):
    sc = StandardScaler(with_mean=centred).fit(x, sample_weight=w)
    lower, upper = np.quantile(y, [0.025, 0.975])
    z = np.clip(sc.transform(x), -3, 3)
    r = Ridge(alpha=0.5 * w.sum(), fit_intercept=centred).fit(
        z, np.clip(y, lower, upper), sample_weight=w
    )
    return r.predict(np.clip(sc.transform(new), -3, 3))


def estimate(x, columns, frame, y, normaliser, end, days, name, audit):
    stored = {k: np.full(len(y), np.nan) for k in (MODEL, HOME, "centred")}
    home = np.array([col not in EXTERNAL for col in columns])
    for (a, b), log in zip(windows(days), audit, strict=True):
        train = (end + 2 <= a) & np.isfinite(y)
        test = (frame.day >= a) & (frame.day < b)
        if train.sum() < 200:
            raise ValueError("Short fitting history")
        log[name] = dict(
            latest=str(calendar(end[train].max())), train=int(train.sum()), score=int(test.sum())
        )
        if not test.any():
            continue
        w = 2.0 ** ((end[train] - a) / 365)
        target = y[train] / normaliser[train]
        for key, output in stored.items():
            data = x[:, home] if key == HOME else x
            output[test] = normaliser[test] * fit(data[train], target, w, data[test], key == "centred")
    return stored


def accuracy(y, scored, estimates):
    valid = scored & np.isfinite(y)
    return {
        "n": int(valid.sum()),
        "mae": {k: round(float(np.mean(abs(y[valid] - v[valid]))), 6) for k, v in estimates.items()},
    }


def project(obs, days):
    audit = [dict(asof=str(calendar(a))) for a, _ in windows(days)]
    scored = obs.day >= days[0]
    t = obs.tenor
    spread = obs.premium - t * obs.prior
    terms = {k: [] for k in CONTRASTS}
    quality = {"matched": int((scored & ~obs.missing).sum()), "opportunities": int(scored.sum())}
    for i, h in enumerate(HORIZONS):
        life = np.minimum(h, t - ROLL)
        end = obs.day + life
        scale = np.sqrt(life * (t + 28) * obs.scale)
        anchor = spread * life / t
        rate = obs.future_rate[:, i]
        value = obs.future_value[:, i]
        f = estimate(
            obs.fund_x, F_INPUTS, obs, rate - obs.prior, obs.scale, end, days, f"rate_{h}", audit
        )
        v = estimate(obs.roll_x, Q_INPUTS, obs, value - anchor, scale, end, days, f"value_{h}", audit)
        base = (spread + anchor) * 0.5
        for name in (MODEL, HOME, "centred"):
            terms[name].append(base + 0.5 * (v[name] - f[name] * t))
        terms[PLAIN].append(base)
        terms["funding_only"].append(base - 0.5 * f[MODEL] * t)
        terms["roll_only"].append(base + 0.5 * v[MODEL])
        quality[f"rate_{h}"] = accuracy(
            rate, scored, {PLAIN: obs.prior, MODEL: obs.prior + f[MODEL], HOME: obs.prior + f[HOME]}
        )
        quality[f"value_{h}"] = accuracy(
            value, scored, {PLAIN: anchor, MODEL: anchor + v[MODEL], HOME: anchor + v[HOME]}
        )
    scores = {k: np.mean(v, axis=0) for k, v in terms.items()}
    return scores, audit, quality


def build(chains, feeds, start):
    if tuple(c.d.symbol for c in chains) != SYMBOLS or len({c.d.n for c in chains}) != 1:
        raise ValueError("Unexpected instrument panel")
    days = np.arange(offset(start), chains[0].d.n)
    obs = dataset(chains, feeds)
    with threadpool_limits(limits=1):
        scores, audit, quality = project(obs, days)
    table = {}
    indices = np.flatnonzero(obs.day >= days[0])
    for tag, vec in scores.items():
        if not np.isfinite(vec[indices]).all():
            raise ArithmeticError("Missing forecast")
        result = [[{} for _ in days] for _ in chains]
        for j in indices:
            result[obs.asset[j]][obs.day[j] - days[0]][int(obs.k[j])] = float(vec[j])
        table[tag] = result
    return Signals(days, table, audit, quality)
