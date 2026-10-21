"""Inverse futures panel. Use dollar face for volume and a coin wallet for P&L."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import numpy as np

from acquire import sha
from archives import DEV, END, LOCK_DATE, TEST, input_path, records
from carry_data import utc_ms
from delivery_model import ROLL
from delivery_panel import PERP, SPOT
from inverse_archives import (
    ASSETS,
    FIRST,
    HOUR,
    ORIGIN,
    TARGETS,
    TRANSFER,
    inventory,
    registry,
    requests,
    settlement,
)

FACE = 10.0
BASE_MS = (FIRST - ORIGIN).days * 24 * HOUR
CLOSE, VOL, VWAP, FLOW, MARK, START_MARK = range(6)


def clock(i):
    return FIRST + timedelta(days=int(i))


def index(day):
    return (day - FIRST).days


@dataclass
class Tape:
    start: int
    data: np.ndarray

    def row(self, h):
        if not self.start <= h < self.start + len(self.data):
            raise ValueError(f"Observation outside contract life {clock(h // 24)}")
        return self.data[h - self.start]


@dataclass
class Panel:
    asset: str
    n: int
    legs: dict
    rates: np.ndarray
    spread: dict
    active: dict
    audit: dict

    def menu(self, t):
        return [k for k in sorted(self.active) if k - t > ROLL and self.active[k][t]]


def bars(cache, files, n, is_spot=False, is_mark=False, face=FACE):
    rows = np.full((n * 24, 4), np.nan)
    seen = np.zeros(len(rows), dtype=bool)
    for k, val in sorted(files.items(), key=lambda item: ("/daily/" in item[0], item[0])):
        prev = -1
        path = input_path(cache, k)
        if path.stat().st_size != val["bytes"] or sha(path) != val["sha256"]:
            raise ValueError(f"Archive changed {k}")
        for row in records(path):
            ms = utc_ms(row[0])
            h, late = divmod(ms - BASE_MS, HOUR)
            if not prev < h < len(rows) or late:
                raise ValueError(f"Bad timestamp {k} {ms}")
            prev = h
            if utc_ms(row[6]) != ms + HOUR - 1:
                continue
            if seen[h]:
                if "/daily/" in k:
                    continue
                raise ValueError("Repeated monthly row")
            seen[h] = True
            op, high, low, cl, vol = map(float, row[1:6])
            if is_mark:
                if op > 0 and cl > 0:
                    rows[h, :2] = cl, op
                continue
            if not vol:
                continue
            base = float(row[7])
            buy = float(row[9])
            vwap = base / vol if is_spot else vol * face / base
            if not 0 <= buy <= vol + 1e-7 or not 0 < low <= min(op, cl) <= max(op, cl) <= high:
                raise ValueError(f"Invalid bar {k} {ms}")
            # Inverse archives round aggregate coin turnover to eight decimals.
            if not low * 0.9999 <= vwap <= high * 1.0001:
                raise ValueError(f"VWAP outside range for {k} {ms} {vwap} {low} {high}")
            rows[h] = cl, vol, vwap, 2 * buy - vol
    return rows


def tape(b, marks, end):
    tradable = np.isfinite(b[:, CLOSE])
    if end > 0:
        tradable[end * 24 + 8 :] = False
    if not tradable.any():
        return None, 0
    first = int(np.flatnonzero(tradable)[0])
    stop = len(b) if end <= 0 else min(end * 24 + 8, len(b))
    if end <= 0 and first:
        raise ValueError("Missing first observation")
    use = tradable[first:stop]
    x = b[first:stop].copy()
    prev = np.maximum.accumulate(np.where(use, np.arange(len(use)), 0))
    x[~use, CLOSE] = x[prev[~use], CLOSE]
    x[~use, 1:] = 0.0
    if marks is None:
        r = np.repeat(x[:, CLOSE, None], 2, axis=1)
        missing = 0
    else:
        r = marks[first:stop, :2].copy()
        absent = ~np.isfinite(r[:, 0])
        missing = int(absent.sum())
        # Missing mark opens use a strictly preceding price when possible.
        r[absent, 0] = x[absent, CLOSE]
        r[absent, 1] = x[np.maximum(0, np.flatnonzero(absent) - 1), CLOSE]
    return Tape(first, np.column_stack([x, r])), missing


# https://www.binance.com/en-TR/support/announcement/detail/98a53406e1ef489fae140ae15106afca
CANCELLED = index(date(2026, 6, 30)) * 24 + 8


def validate_anchors(hits):
    expected = np.ones_like(hits[::8])
    if CANCELLED < len(hits):
        expected[CANCELLED // 8] = False
    if not np.array_equal(hits[::8], expected):
        raise ValueError("Settlement grid differs from the published funding schedule")


def settlements(cache, s, subsets, n):
    rates = np.zeros(n * 24)
    hits = np.zeros(n * 24, dtype=bool)
    for part in subsets:
        checks = json.loads(registry(part, "rates").read_text(encoding="utf8"))
        for args in requests(part):
            if args[0] != s:
                continue
            key, pin, events = settlement(cache, *args)
            if pin != checks[key]:
                raise ValueError(f"Settlement record changed {key}")
            for t, r in events:
                h = (t - BASE_MS) // HOUR
                if not 0 <= h < len(hits) or hits[h]:
                    raise ValueError(f"Overlapping payment for {s}")
                rates[h] = float(r)
                hits[h] = True
    validate_anchors(hits)
    return rates, int(hits.sum())


def multiplier(asset):
    return 100.0 if asset == "BTC" else FACE


def load(cache, s, evaluation=False):
    subsets = (DEV, TEST) if evaluation else (DEV,)
    if s in TARGETS:
        if not evaluation:
            raise ValueError("Transfer contracts are test-only")
        subsets = (TRANSFER,)
    n = index(END if evaluation else LOCK_DATE)
    files = {}
    for part in subsets:
        files.update(inventory(part))
    rates, events = settlements(cache, s, subsets, n)

    def read(prefix, **kw):
        return bars(
            cache,
            {k: v for k, v in files.items() if k.replace("/daily/", "/monthly/").startswith(prefix)},
            n,
            face=multiplier(s),
            **kw,
        )

    sp = read(f"spot/monthly/klines/{s}USDT/", is_spot=True)
    spot, _ = tape(sp, None, SPOT)
    legs = {SPOT: spot}
    codes = sorted({k.split("/")[4] for k in files if f"/klines/{s}USD_" in k})
    absent = 0
    mark_gaps = 0
    for name in codes:
        key = PERP if name.endswith("_PERP") else index(datetime.strptime(name[-6:], "%y%m%d").date())
        data = read(f"futures/cm/monthly/klines/{name}/")
        marks = read(f"futures/cm/monthly/markPriceKlines/{name}/", is_mark=True)
        leg, gap = tape(data, marks, key)
        if leg is not None:
            legs[key] = leg
            mark_gaps += gap
            if key == PERP:
                absent = int((~np.isfinite(marks[:, 0]) & (rates != 0)).sum())
    if not all(k in legs and legs[k] is not None for k in (SPOT, PERP)):
        raise ValueError(f"Missing continuous contract for {s}")
    perp = legs[PERP].data
    a, z = {}, {}
    for k, q in legs.items():
        if k <= 0:
            continue
        x = np.zeros(n * 24)
        rel = np.full(n * 24, np.nan)
        ix = slice(q.start, q.start + len(q.data))
        x[ix] = q.data[:, VOL] * multiplier(s)
        rel[ix] = 1e4 * sp[ix, CLOSE] * (1 / perp[ix, CLOSE] - 1 / q.data[:, CLOSE])
        t = x.reshape(-1, 24)
        ok = (t.sum(axis=1) >= 1_000_000) & ((t > 0).sum(axis=1) >= 18) & (t[:, -1] > 0)
        a[k] = np.r_[False, ok[:-1]]
        v = np.full(n, np.nan)
        good = np.flatnonzero(ok[:-1])
        if len(good):
            v[good + 1] = np.nanmedian(np.where(t[good] > 0, rel.reshape(-1, 24)[good], np.nan), axis=1)
        z[k] = v
        if not np.isfinite(v[a[k]]).all():
            raise ArithmeticError("Missing inverse premium")
    audit = dict(
        events=events,
        off_cycle=events - n * 3 + int(CANCELLED < n * 24),
        expiries=len(a),
        proxy_hours=mark_gaps,
        funding_proxies=absent,
        spot_empty=int((spot.data[:, VOL] == 0).sum()),
        perp_empty=int((perp[:, VOL] == 0).sum()),
    )
    panel = Panel(s, n, legs, rates, z, a, audit)
    audit["menu_days"] = int(sum(bool(panel.menu(t)) for t in range(n)))
    return panel


def load_all(cache, evaluation=False):
    return [load(cache, s, evaluation) for s in ASSETS]
