"""Replay paired price-level quotes and planned exits on historical perpetual data."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from acquire import DAYS, KINDS, ROOT, VENUES, pinned
from features import (
    US,
    combine,
    grid,
    ordered,
    previous,
    read_day,
    side_features,
    visible_features,
)
from panel import fixed

DEPTHS = (6, 12, 24)
DELAYS = (100, 250)
LIVE_US = 750_000
TIMEOUT = 60
TICK = 0.10
LOTS = {"BTCUSDT": 0.002, "ETHUSDT": 0.05, "SOLUSDT": 1.0, "XRPUSDT": 50.0}
FOLLOWUP = {"SOLUSDT": 0.01, "XRPUSDT": 0.0001}
PINS = ROOT / "evidence" / "transfer_files.json"
TRANSFER = DAYS[12:]


def pin_file(symbol):
    if symbol in FOLLOWUP:
        return PINS.with_name(f"transfer_{symbol[:3].lower()}_files.json")
    if symbol != "ETHUSDT":
        raise ValueError("Unknown transfer market")
    return PINS


def trade_units(amounts, qty):
    # SOL and XRP use larger native amounts. Guard the coarser integer grid
    # by converting every quantity back to its original parsed value.
    scale = 10_000 if qty >= 1 else 100_000_000
    values = fixed(amounts, scale)
    target = int(round(scale * qty))
    if target / scale != qty or not np.array_equal(values / scale, amounts):
        raise ValueError("Quantity precision loss")
    return values, target


def first_executions(trades, ts, limit, sign, delay, qty):
    """Opposite prints must strictly penetrate the price and total at least one lot."""
    times = trades["timestamp"]
    row = np.searchsorted(ts, times - delay, side="left") - 1
    j = np.maximum(row, 0)
    since = times - ts[j] - delay
    hit = (
        (row >= 0)
        & (since > 0)
        & (since < LIVE_US)
        & (trades["direction"] == -sign)
        & (sign * (trades["price"] - limit[j]) < -1e-7)
    )
    k = row[hit]
    if len(k) == 0:
        return np.empty(0, dtype=np.int64), np.empty(0, dtype=np.int64)
    units, lot = trade_units(trades["amount"][hit], qty)
    spent = np.r_[0, np.cumsum(units)]
    if (np.diff(spent) < 0).any():
        raise ArithmeticError("Cumulative trade quantity overflow")
    begin = np.r_[0, np.flatnonzero(np.diff(k)) + 1]
    stops = np.r_[begin[1:], len(k)]
    end = np.searchsorted(spent, spent[begin] + lot) - 1
    found = end[end < stops]
    return k[found], times[hit][found]


def flatten(q, tape, ts, sign, target, delay, qty):
    """One second after submission, try to exit at the old touch. Cross after a minute."""
    arrival = ts + US + delay
    stop = arrival + TIMEOUT * US
    top, fresh = previous(q["timestamp"], arrival, inclusive=True)
    end, timely = previous(q["timestamp"], stop, inclusive=True)
    side = "bid_price" if sign == 1 else "ask_price"
    touch = q[side][top]
    timeout_price = q[side][end]
    marketable = fresh & (sign * (touch - target) >= -1e-7)
    # A stale arrival cannot claim a passive rebate. If needed, charge a late close.
    price = np.where(marketable, touch, timeout_price)
    exit_time = np.where(marketable, arrival, stop)
    passive = np.zeros(len(ts), dtype=bool)
    good = marketable | timely
    matching = tape["direction"] == sign
    stamps = tape["timestamp"][matching]
    amounts, lot = trade_units(tape["amount"][matching], qty)
    prices = tape["price"][matching]
    start = np.searchsorted(stamps, arrival, side="right")
    finish = np.searchsorted(stamps, stop, side="left")
    for i in np.flatnonzero(~marketable & fresh):
        sl = slice(start[i], finish[i])
        penetrating = np.flatnonzero(sign * (prices[sl] - target[i]) > 1e-7)
        if not len(penetrating):
            continue
        hit = np.searchsorted(np.cumsum(amounts[sl][penetrating]), lot)
        if hit < len(penetrating):
            price[i] = target[i]
            exit_time[i] = stamps[start[i] + penetrating[hit]]
            good[i] = True
            passive[i] = True
    # Residual positions always pay the exit cost, including during feed gaps.
    return price, exit_time, passive, ~good


def outcomes(feeds, observed, ts, qty, tick=TICK, depths=DEPTHS):
    q = ordered(feeds["quotes"], "timestamp")
    trades = ordered(feeds["trades"], "timestamp")
    sec = ts // US % 86400
    # Do not carry inventory over the boundary, or beyond the sampled day.
    valid = observed["ok"] & (sec % 28800 < 28800 - TIMEOUT - 3) & (sec % 28800 >= 2)
    chunks = []
    for ms in DELAYS:
        latency = ms * 1000
        arrival = ts + latency
        j, fresh = previous(q["timestamp"], arrival, inclusive=True)
        for sign, opp in ((1, "ask_price"), (-1, "bid_price")):
            home = observed["limit"][:, int(sign < 0)]
            for depth in depths:
                raw = home * (1 - sign * depth / 1e4)
                limit = np.floor(sign * raw / tick + 1e-8) * sign * tick
                live = valid & fresh & (sign * (q[opp][j] - limit) > 1e-7)
                rows, stamp = first_executions(trades, ts, limit, sign, latency, qty)
                legal = live[rows]
                rows, stamp = rows[legal], stamp[legal]
                if not len(rows):
                    continue
                target = home[rows]
                price, done, maker, stale = flatten(q, trades, ts[rows], sign, target, latency, qty)
                chunks.append(
                    dict(
                        row=rows,
                        sign=np.full(len(rows), sign),
                        depth=np.full(len(rows), depth),
                        ms=np.full(len(rows), ms),
                        entry=limit[rows],
                        exit=price,
                        time_in=stamp,
                        time_out=done,
                        passive=maker,
                        stale=stale,
                    )
                )
    return chunks


def build(root, symbol, day, pins):
    ts = grid(day)
    states = {}
    for venue in VENUES:
        feeds, audit = read_day(root, day, venue, pins, symbol=symbol)
        own = visible_features(feeds, ts)
        depths = (12, 24) if symbol in FOLLOWUP else DEPTHS
        states[venue] = (
            own,
            outcomes(feeds, own, ts, LOTS[symbol], FOLLOWUP.get(symbol, TICK), depths),
            audit,
        )
        del feeds
    result = []
    for venue, other in zip(VENUES, reversed(VENUES)):
        own, parts, audit = states[venue]
        x, names = combine(own, states[other][0], venue)
        for p in parts:
            p["x"] = side_features(x, names, 2 * p["row"] + (p["sign"] < 0))
            p["venue"] = np.full(len(p["row"]), VENUES.index(venue))
        result.extend(parts)
    if not result:
        raise ValueError("No historical executions for paired date")
    arrays = {k: np.concatenate([p[k] for p in result]) for k in result[0]}
    arrays["names"] = np.array(names + ["side"])
    arrays["counts"] = np.array([[states[v][2][k]["rows"] for k in KINDS] for v in VENUES])
    dest = root / "sweeps" / symbol
    dest.mkdir(exist_ok=True, parents=True)
    part = dest / f"{day}.part"
    with part.open("wb") as f:
        np.savez(f, **arrays)
    part.replace(dest / f"{day}.npz")
    print(symbol, day, len(arrays["row"]), "candidate fills across replay settings", flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=ROOT / "local")
    p.add_argument("--symbol", choices=LOTS, default="BTCUSDT")
    p.add_argument(
        "--resume", action="store_true", help="Use only for an interrupted run with the same code"
    )
    args = p.parse_args()
    symbol = args.symbol
    pins = pinned() if symbol == "BTCUSDT" else json.loads(pin_file(symbol).read_text(encoding="utf8"))
    days = DAYS if symbol == "BTCUSDT" else TRANSFER
    for day in days:
        dest = args.cache / "sweeps" / symbol / f"{day}.npz"
        if not args.resume or not dest.exists():
            build(args.cache, symbol, day, pins)


if __name__ == "__main__":
    main()
