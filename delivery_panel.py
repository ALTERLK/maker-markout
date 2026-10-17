"""Point-in-time inventory and term spreads for linear BTC and ETH contracts."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np

from archives import DEV, TEST
from carry_data import (
    CLOSE,
    OPEN,
    VOLUME,
    Instrument,
    calendar,
    load,
    offset,
    read_feed,
)
from delivery_archives import pins

PERP = 0
SPOT = -1
ROLL = 5
# Listing hour has a close above the reported high. Blacklist the single
# malformed bar, including for valuation. Never replace it with a future price.
EXCLUSIONS = {("BTCUSDT_210326", "klines"): (1612339200000,)}


@dataclass
class Contract:
    bars: np.ndarray
    marks: np.ndarray
    liquid: np.ndarray
    proxy: np.ndarray


@dataclass
class Chain:
    d: Instrument
    legs: dict[int, Contract]
    # Map expiry day index -> arrays of point-in-time values, NaN before listing.
    spread: dict[int, np.ndarray]
    active: dict[int, np.ndarray]

    def menu(self, day):
        return [k for k, v in sorted(self.active.items()) if v[day] and k - day > ROLL]

    def code(self, k):
        return {SPOT: "spot", PERP: "perp"}.get(k, f"{self.d.symbol}_{calendar(k):%y%m%d}")


def clean(bars, marks, expiry):
    h = np.arange(len(bars))
    before = h < expiry * 24 + 8
    valid = before & np.isfinite(bars[:, OPEN]) & (bars[:, VOLUME] > 0)
    # Last-trade close is a valuation fallback, never an execution price.
    last = np.maximum.accumulate(np.where(valid, h, -1))
    blank = (last < 0) | ~before
    x = bars.copy()
    x[~valid, :4] = bars[last[~valid], CLOSE, None]
    x[~valid, 4:] = 0
    x[blank, :4] = np.nan
    proxy = ~np.isfinite(marks[:, OPEN])
    m = marks.copy()
    m[proxy] = x[proxy]
    m[blank, :4] = np.nan
    return Contract(x, m, valid, proxy)


def curve(d, legs):
    spread, active = {}, {}
    h = np.arange(d.n) * 24
    spot = d.spot[:, CLOSE]
    for k, q in legs.items():
        if k <= 0:
            continue
        # Last 24 completed hours only. Require active trading in 18 of
        # them, including the last hour, plus 1m USDT daily volume.
        volume = np.nan_to_num(q.bars[:, VOLUME] * q.bars[:, CLOSE])
        ok = q.liquid.reshape(-1, 24)
        prior = (ok.sum(axis=1) >= 18) & ok[:, -1] & (volume.reshape(-1, 24).sum(axis=1) >= 1_000_000)
        active[k] = np.r_[False, prior[:-1]]
        # Smooth contract trades against the perpetual (bp of spot).
        x = (q.bars[:, CLOSE] - d.perp[:, CLOSE]) * 1e4 / spot
        z = np.full(d.n, np.nan)
        idx = np.flatnonzero(active[k])
        ix = h[idx, None] - np.arange(1, 25)
        z[idx] = np.nanmedian(np.where(q.liquid[ix], x[ix], np.nan), axis=1)
        spread[k] = z
        if not np.isfinite(z[active[k]]).all():
            raise ValueError("Missing term basis")
    return Chain(d, legs, spread, active)


def load_chain(cache: Path, symbol: str, evaluation=False):
    d = load(cache, symbol, evaluation)
    files = pins(DEV)
    if evaluation:
        files.update(pins(TEST))
    names = sorted({x.split("/")[4] for x in files if f"/{symbol}_" in x and "/klines/" in x})
    legs = {
        SPOT: Contract(d.spot, d.spot, d.available, np.zeros(len(d.spot), bool)),
        PERP: Contract(d.perp, d.mark, d.available, d.proxy),
    }
    for code in names:
        end = offset(datetime.strptime(code.split("_")[1], "%y%m%d").date())

        def read(kind):
            subset = {x: v for x, v in files.items() if f"/{kind}/{code}/" in x}
            return read_feed(subset, cache, d.n * 24, kind, exclude_ms=EXCLUSIONS.get((code, kind), ()))

        legs[end] = clean(read("klines"), read("markPriceKlines"), end)
    return curve(d, legs)
