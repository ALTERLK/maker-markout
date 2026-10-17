"""Point-in-time features and matched spot/perpetual forward labels."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np

from acquire import sha
from archives import (
    DEV,
    END,
    FEEDS,
    LOCK_DATE,
    START,
    SYMBOLS,
    TEST,
    input_path,
    manifest,
    records,
)

HORIZON = 28
WARMUP = 56
VALID = date(2023, 1, 1)
EPOCH = date(1970, 1, 1)
OPEN, HIGH, LOW, CLOSE, VOLUME, FLOW = range(6)


def offset(d):
    return (d - START).days


def calendar(i):
    return START + timedelta(days=int(i))


def utc_ms(t):
    # Spot files switch precision in 2025.
    t = int(t)
    return t // 1000 if t >= 10**14 else t


def read_feed(names, cache, n, kind, *, exclude_ms=()):
    funding = kind == "funding"
    block = np.full((n, 1 if funding else 6), np.nan)
    base = (START - EPOCH).days * 86_400_000
    previous = -1
    for key, pin in sorted(names.items()):
        path = input_path(cache, key)
        if path.stat().st_size != pin["bytes"] or sha(path) != pin["sha256"]:
            raise ValueError(f"Unexpected source file {key}")
        for r in records(path):
            i, late = divmod(utc_ms(r[0]) - base, 3_600_000)
            if i <= previous or i >= n or late > (60_000 if funding else 0):
                raise ValueError(f"Outside expected grid in {key} at {r[0]}")
            previous = i
            if not funding and utc_ms(r[0]) in exclude_ms:
                continue
            if funding:
                if i % 8 or int(r[1]) != 8 or not abs(float(r[2])) < 1:
                    raise ValueError("Unexpected funding schedule or value")
                block[i, 0] = float(r[2])
            else:
                short = base + (i + 1) * 3_600_000 - 1 - utc_ms(r[6])
                if not 0 <= short < 3_600_000:
                    raise ValueError(f"Unexpected interval in {key} at {r[0]}")
                if short:
                    continue
                a, b, c, d, v = map(float, r[1:6])
                flow = float(r[9])
                if not (0 < c <= min(a, d) <= max(a, d) <= b and 0 <= flow <= v + 1e-8):
                    raise ValueError(f"Malformed values in {key} at {r[0]}")
                block[i] = (a, b, c, d, v, 2 * flow - v)
    if funding:
        if not np.all(np.isfinite(block[::8])):
            raise ValueError("Missing settlement")
        return np.nan_to_num(block[:, 0])
    return block


def clean_legs(rows):
    """Carry the last price for accounting only. An empty hour can never fill."""
    ok = np.isfinite(rows[:, OPEN]) & (rows[:, VOLUME] > 0)
    if not ok[0]:
        raise ValueError("No initial trade")
    last = np.maximum.accumulate(np.where(ok, np.arange(len(ok)), 0))
    out = rows.copy()
    out[~ok, :4] = rows[last[~ok], CLOSE, None]
    out[~ok, 4:] = 0.0
    return out, ok


@dataclass
class Instrument:
    symbol: str
    spot: np.ndarray
    perp: np.ndarray
    mark: np.ndarray
    rates: np.ndarray
    cashflow: np.ndarray
    available: np.ndarray
    proxy: np.ndarray
    audit: dict

    @property
    def n(self):
        return len(self.rates) // 24


def load(cache, symbol, evaluation=False):
    end = END if evaluation else LOCK_DATE
    pins = manifest(DEV)
    if evaluation:
        pins.update(manifest(TEST))
    n = 24 * offset(end)
    from archives import FEED_PATHS

    parts = {
        kind: read_feed(
            {k: v for k, v in pins.items() if k.startswith(f"{FEED_PATHS[kind]}/{symbol}/")},
            cache,
            n,
            kind,
        )
        for kind in FEEDS
    }
    s, sv = clean_legs(parts["spot"])
    p, pv = clean_legs(parts["perp"])
    m = parts["mark"]
    missing = ~np.isfinite(m[:, OPEN])
    m[missing] = p[missing]
    rates = parts["funding"]
    audit = {}
    for name, a, b in ((DEV, 0, 24 * offset(LOCK_DATE)), (TEST, 24 * offset(LOCK_DATE), n)):
        if a >= b:
            continue
        h = slice(a, b)
        audit[name] = dict(
            hours=b - a,
            spot_unavailable=int((~sv[h]).sum()),
            perp_unavailable=int((~pv[h]).sum()),
            missing_marks=int(missing[h].sum()),
            settlements=(b - a) // 8,
            settlement_proxies=int(missing[a:b:8].sum()),
        )
    return Instrument(symbol, s, p, m, rates, m[:, OPEN] * rates, sv & pv, missing, audit)


def features(d):
    """Each row has an exclusive cutoff at midnight. No same-hour funding or candle."""
    h = np.arange(WARMUP, d.n) * 24
    s, p = d.spot, d.perp
    spread = (p[:, CLOSE] / s[:, CLOSE] - 1) * 1e4
    hourly = np.diff(np.log(s[:, CLOSE]), prepend=np.log(s[0, CLOSE]))

    def window(a, days):
        c = np.r_[0.0, np.cumsum(a, dtype=float)]
        return c[h] - c[h - 24 * days]

    out = {"eth": np.full(len(h), float(d.symbol == SYMBOLS[1])), "basis": spread[h - 1]}
    for days in (1, 7, 28, 56):
        hours = days * 24
        fund = window(d.rates, days) * 1e4 * HORIZON / days
        mean = window(spread, days) / hours
        out[f"carry_{days}"] = fund
        out[f"negative_{days}"] = window(d.rates < 0, days) / (days * 3)
        out[f"basis_{days}"] = mean
        out[f"basis_sd_{days}"] = np.sqrt(np.maximum(0, window(spread**2, days) / hours - mean**2))
        out[f"drift_{days}"] = window(hourly, days)
        out[f"rv_{days}"] = np.sqrt(window(hourly**2, days) / days)
        for label, leg in (("spot", s), ("perp", p)):
            volume = window(leg[:, VOLUME], days)
            out[f"{label}_imbalance_{days}"] = window(leg[:, FLOW], days) / np.maximum(1.0, volume)
        out[f"perp_spot_{days}"] = np.log(
            (1 + window(p[:, VOLUME], days)) / (1 + window(s[:, VOLUME], days))
        )
    values = np.column_stack(list(out.values()))
    if not np.isfinite(values).all():
        raise ValueError("Features contain non-finite observations")
    return np.arange(WARMUP, d.n), values, tuple(out)


def forward(d, days):
    """28-day paired P&L per unit of entry spot, in bp. Use only matured labels."""
    a = days * 24 + 1
    b = a + 24 * HORIZON
    result = np.full(len(days), np.nan)
    rows = np.flatnonzero(b < len(d.rates))
    rows = rows[d.available[a[rows]] & d.available[b[rows]]]
    prem = d.perp[:, OPEN] - d.spot[:, OPEN]
    cash = np.cumsum(d.cashflow)
    u, v = a[rows], b[rows]
    result[rows] = (prem[u] - prem[v] + cash[v] - cash[u]) / d.spot[u, OPEN] * 1e4
    return result
