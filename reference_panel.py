"""Lagged, same-expiry futures comparisons. The reference exchange is a signal source only."""

from __future__ import annotations

import json
from dataclasses import dataclass

import numpy as np

from archives import DEV, END, LOCK_DATE, START, TEST
from carry_data import offset
from reference_data import ASSETS, HOUR, inventory, read, registry, utc


@dataclass
class Feed:
    rate: np.ndarray
    closes: dict[int, np.ndarray]


def load_reference(cache, evaluation=False):
    size = 24 * offset(END if evaluation else LOCK_DATE)
    feeds = [Feed(np.full(size, np.nan), {}) for _ in ASSETS]
    for part in (DEV, TEST) if evaluation else (DEV,):
        pins = json.loads(registry(part).read_text(encoding="utf8"))
        for chunk in inventory(part):
            rows = np.array(read(cache, chunk, pins))
            if not len(rows):
                continue
            feed = feeds[ASSETS.index(chunk.asset)]
            indices = (rows[:, 0].astype(np.int64) - utc(START)) // HOUR
            if indices.min() < 0 or indices.max() >= size:
                raise ValueError("Observation outside study period")
            if chunk.kind == "rates":
                dest = feed.rate
            else:
                k = offset(chunk.expiry) if chunk.expiry else 0
                if k not in feed.closes:
                    feed.closes[k] = np.full(size, np.nan)
                dest = feed.closes[k]
            if np.isfinite(dest[indices]).any():
                raise ValueError("Overlapping observations")
            dest[indices] = rows[:, 1]
    if any(not np.isfinite(feed.rate).all() or 0 not in feed.closes for feed in feeds):
        raise ValueError("Incomplete reference")
    return feeds


def prior_sum(v, n, lag=0):
    """At midnight d use [d*24 - lag - n*24, d*24 - lag)."""
    if len(v) % 24 or n < 1 or lag < 0:
        raise ValueError("Invalid lookback")
    end = 24 * np.arange(len(v) // 24) - lag
    ix = end >= 24 * n
    x = np.full(len(end), np.nan)
    total = np.r_[0.0, np.cumsum(v, dtype=float)]
    x[ix] = total[end[ix]] - total[end[ix] - 24 * n]
    return x


def medians(v, hours, stop, minimum):
    j = 24 * np.arange(len(v) // 24) - stop
    m = np.full(len(j), np.nan)
    ind = np.flatnonzero((j >= hours) & (j <= len(v)))
    g = v[j[ind, None] - np.arange(1, hours + 1)]
    keep = np.isfinite(g).sum(axis=1) >= minimum
    m[ind[keep]] = np.nanmedian(g[keep], axis=1)
    return m


def reference_spreads(chain, feed):
    if len(feed.rate) != 24 * chain.d.n:
        raise ValueError("Inconsistent feed calendars")
    terms = {}
    for k in chain.active:
        # Chart timestamps refer to the start of the hour. Leave one
        # extra hour unused here and in reference funding inputs.
        if k in feed.closes:
            z = 1e4 * (feed.closes[k] / feed.closes[0] - 1)
            terms[k] = medians(z, 24, 1, 6)
        else:
            terms[k] = np.full(chain.d.n, np.nan)
    return terms
