"""Build one local observation panel per paired venue-day. No raw files are published."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from acquire import DAYS, ROOT, VENUES, pinned
from features import (
    PX,
    QTY,
    US,
    combine,
    grid,
    ordered,
    previous,
    read_day,
    visible_features,
)

CASES = ("base", "fast", "slow", "queue")
HORIZON = 5 * US


def matcher():
    target = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target"))
    binary = target / "release" / ("match-orders.exe" if os.name == "nt" else "match-orders")
    if not binary.is_file():
        raise FileNotFoundError("Build the replay engine with cargo build --release --locked")
    return binary.resolve()


def fixed(column, scale):
    scaled = column * scale
    if not np.isfinite(scaled).all() or np.max(np.abs(scaled - np.rint(scaled))) > 0.001:
        raise ValueError("Unrepresentable price or size")
    if np.max(np.abs(scaled)) >= 2**62:
        raise OverflowError("Value outside supported range")
    return np.rint(scaled).astype(np.int64)


def run_engine(q, tape, ts, limits, temp):
    with TemporaryDirectory(dir=temp) as sub:
        folder = Path(sub)
        paths = [folder / n for n in ("quotes.bin", "trades.bin", "decisions.bin", "fills.bin")]
        np.column_stack(
            [
                q["timestamp"],
                fixed(q["bid_price"], PX),
                fixed(q["ask_price"], PX),
                fixed(q["bid_amount"], QTY),
                fixed(q["ask_amount"], QTY),
            ]
        ).astype("<i8", copy=False).tofile(paths[0])
        np.column_stack(
            [tape["timestamp"], fixed(tape["price"], PX), fixed(tape["amount"], QTY) * tape["direction"]]
        ).astype("<i8", copy=False).tofile(paths[1])
        np.column_stack([ts, fixed(limits, PX)]).astype("<i8", copy=False).tofile(paths[2])
        subprocess.run([str(matcher()), *map(str, paths)], check=True)
        result = np.fromfile(paths[3], dtype="<i8").reshape(len(ts), len(CASES), 2)
    if np.any((result > 0) & (result <= ts[:, None, None])):
        raise ValueError("Fill occurred before the decision")
    return result


def markouts(q, fills, limits):
    """Exchange-clock mid at or before f + 5s. Missing future prices do not erase fills."""
    marked = np.full(fills.shape, np.nan, dtype=np.float32)
    i, c, side = np.nonzero(fills > 0)
    when = fills[i, c, side] + HORIZON
    j, good = previous(q["timestamp"], when, inclusive=True)
    mid = (q["bid_price"][j] + q["ask_price"][j]) * 0.5
    sign = 1 - 2 * side
    value = 1e4 * sign * (mid / limits[i, side] - 1)
    marked[i[good], c[good], side[good]] = value[good]
    return marked


def carry(d, ts):
    """Last observable rate and mark for the upcoming boundary. No future settlement data."""
    d = ordered(d, "seen")
    charge = np.zeros(len(ts), dtype=np.float64)
    used, missing = [], []
    for deadline in np.unique(d["funding_timestamp"]):
        if deadline <= ts[0] or deadline > ts[-1]:
            continue
        index = np.flatnonzero((d["funding_timestamp"] == deadline) & (d["seen"] < deadline))
        if not len(index) or deadline - d["seen"][index[-1]] > 30 * US:
            missing.append(int(deadline))
            continue
        j = index[-1]
        slot = np.searchsorted(ts, deadline)
        if ts[slot] != deadline:
            raise ValueError("Non-integral funding boundary")
        charge[slot] = d["funding_rate"][j] * d["mark_price"][j]
        used.append(int(deadline))
    return charge, used, missing


def build_venue(root, day, venue, pins):
    ts = grid(day)
    feeds, quality = read_day(root, day, venue, pins)
    own = visible_features(feeds, ts)
    q = ordered(feeds["quotes"], "timestamp")
    trades = ordered(feeds["trades"], "timestamp")
    fills = run_engine(q, trades, ts, own["limit"], root)
    marks = markouts(q, fills, own["limit"])
    # Equity is marked on the exchange clock immediately before each decision.
    i, priced = previous(q["timestamp"], ts)
    if not priced[0]:
        raise ValueError(f"No opening mark for {day}/{venue}")
    mid = (q["bid_price"][i] + q["ask_price"][i]) * 0.5
    end, good = previous(q["timestamp"], np.array([ts[-1] + US]), inclusive=True)
    if not good[0]:
        raise ValueError(f"Stale closing market for {day}/{venue}")
    closing = np.array([q["bid_price"][end[0]], q["ask_price"][end[0]]])
    funding, events, missing = carry(feeds["derivative_ticker"], ts)
    quality.update(
        {
            "symbol": "BTCUSDT",
            "day": day,
            "venue": venue,
            "decisions": len(ts),
            "eligible": int(own["ok"].sum() * 2),
            "stale_equity_marks": int((~priced).sum()),
            "funding_windows": len(events),
            "missing_funding_windows": len(missing),
            "match_audit": {
                name: {
                    "stale": int((fills[:, k] == -2).sum()),
                    "post_only_reject": int((fills[:, k] == -1).sum()),
                    "unfilled": int((fills[:, k] == 0).sum()),
                    "filled": int((fills[:, k] > 0).sum()),
                    "labelled": int(np.isfinite(marks[:, k]).sum()),
                }
                for k, name in enumerate(CASES)
            },
        }
    )
    return (
        own,
        dict(limit=own["limit"], fills=fills, marks=marks, mid=mid, close=closing, funding=funding),
        quality,
    )


def stem(root, day, venue):
    return root / "panel" / f"{day}-{venue}"


def build_pair(root, day, pins):
    states = {v: build_venue(root, day, v, pins) for v in VENUES}
    for v, peer in zip(VENUES, reversed(VENUES)):
        own, outcomes, audit = states[v]
        features, names = combine(own, states[peer][0], v)
        name = stem(root, day, v)
        name.parent.mkdir(exist_ok=True, parents=True)
        tmp = name.with_suffix(".part")
        with tmp.open("wb") as file:
            np.savez(file, x=features, names=np.array(names), **outcomes)
        tmp.replace(name.with_suffix(".npz"))
        name.with_suffix(".json").write_text(
            json.dumps(audit, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        print(day, v, "processed", audit["eligible"], "eligible sides", flush=True)


def check_panel(root):
    pins = pinned()
    audits = []
    for day in DAYS:
        for v in VENUES:
            p = stem(root, day, v)
            record = json.loads(p.with_suffix(".json").read_text(encoding="utf-8"))
            if not p.with_suffix(".npz").exists() or record["day"] != day or record["venue"] != v:
                raise ValueError("Incomplete panel")
            from acquire import KINDS, key

            if any(record[k]["sha256"] != pins[key(day, v, k)]["sha256"] for k in KINDS):
                raise ValueError("Mixed market data vintages")
            audits.append(record)
    return audits


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=ROOT / "local")
    p.add_argument("--day", choices=DAYS)
    p.add_argument(
        "--resume", action="store_true", help="Only for an interrupted build with identical code"
    )
    args = p.parse_args()
    pins = pinned()
    start = time.monotonic()
    for day in [args.day] if args.day else DAYS:
        if args.resume and all(
            stem(args.cache, day, v).with_suffix(ext).exists()
            for v in VENUES
            for ext in (".json", ".npz")
        ):
            continue
        build_pair(args.cache, day, pins)
    if not args.day:
        check_panel(args.cache)
    print(f"Build complete in {time.monotonic() - start:.1f} s")


if __name__ == "__main__":
    main()
