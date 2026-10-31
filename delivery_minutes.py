"""Post-lock turnover, participation and minute execution diagnostics."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from acquire import ROOT, sha
from archives import LOCK_DATE, MINUTE, SYMBOLS, input_path, manifest, records
from carry_data import VOLUME, utc_ms
from delivery_archives import pins
from delivery_book import BASE, Friction, run_all
from delivery_design import PRIMARY, RESULT, build, save
from delivery_evaluate import locked, pct
from delivery_panel import PERP, SPOT, load_chain
from minute_stress import START_MS

OUT = ROOT / "evidence" / "delivery_minutes.json"
DEADLINE = 120
TAGS = ("average_ridge", PRIMARY, "near", "far", "longest", "average_trailing28")
CASES = {
    "close_23": (0.05, 23, "vwap", BASE),
    "close_01": (0.05, 1, "vwap", BASE),
    "one_pct": (0.01, 1, "vwap", BASE),
    "ten_pct": (0.10, 1, "vwap", BASE),
    "worse_prints": (0.05, 1, "adverse", BASE),
    "higher_slip": (0.05, 1, "vwap", Friction(slip=5, delivery_slip=10)),
}


def parent_orders(book, close):
    final = book.days[-1] * 24 + 23
    if book.orders[-1][0] != final or close not in (1, 23):
        raise ValueError("Terminal schedule mismatch")
    batches = {}
    for h, order in book.orders:
        t = h if h != final else int(final - 23 + close)
        now = batches.setdefault(t, {})
        for k, qty in order.items():
            if abs(round(qty * 1000) - qty * 1000) > 1e-7:
                raise ValueError("Non-integral parent size")
            now[k] = now.get(k, 0) + round(qty * 1000)
    seq = [
        (t, {k: q for k, q in row.items() if q})
        for t, row in sorted(batches.items())
        if any(row.values())
    ]
    for i, (t, row) in enumerate(seq):
        if sum(row.values()):
            raise ValueError("Directional order")
        end = seq[i + 1][0] if i + 1 < len(seq) else int(final + 1)
        yield t, min(end, t + DEADLINE), row


def requested(chains, books, tags=TAGS):
    wanted = {}
    for tag in tags:
        for c, b in zip(chains, books[tag][1], strict=True):
            for close in (1, 23):
                for h, end, order in parent_orders(b, close):
                    for k in order:
                        if k > 0:
                            end_leg = min(end, k * 24 + 8)
                        else:
                            end_leg = end
                        wanted.setdefault((c.d.symbol, c.code(k)), set()).update(range(h, end_leg))
    return wanted


def tape_key(file):
    if file.startswith("spot/"):
        return file.split("/")[3], "spot"
    code = file.split("/")[4]
    return code.split("_")[0], code if "_" in code else "perp"


def read_minutes(cache, needed):
    keys = manifest(MINUTE) | pins(MINUTE)
    values = {}
    seen = {}
    for file, pin in sorted(keys.items()):
        path = input_path(cache, file)
        if path.stat().st_size != pin["bytes"] or sha(path) != pin["sha256"]:
            raise ValueError(f"Minute file changed {file}")
        key = tape_key(file)
        if key not in needed:
            continue
        block = values.setdefault(key, {})
        keep = needed[key]
        for r in records(path):
            start = utc_ms(r[0])
            h, within = divmod(start - START_MS, 3600000)
            if h not in keep:
                continue
            minute, rest = divmod(within, 60000)
            if rest or utc_ms(r[6]) != start + 59999:
                raise ValueError(f"Off the minute grid in {file}")
            if h not in block:
                block[h] = np.zeros((60, 4))
            if start <= seen.get(key, -1):
                raise ValueError("Duplicate or reversed minute")
            seen[key] = start
            size = float(r[5])
            if size < 0:
                raise ValueError("Negative volume")
            if not size:
                continue
            high, low = float(r[2]), float(r[3])
            vwap = float(r[7]) / size
            if not 0 < low - 1e-5 <= vwap <= high + 1e-5:
                raise ValueError(f"Invalid trade VWAP in {file}")
            block[h][minute] = (size, vwap, low, high)
    return values


def verify_volume(chains, books, minute, tags=TAGS):
    worst = {}
    for tag in tags:
        ratios = []
        for chain, b in zip(chains, books[tag][1], strict=True):
            for h, order in b.orders:
                for k, qty in order.items():
                    size = chain.legs[k].bars[h, VOLUME]
                    ref = minute[(chain.d.symbol, chain.code(k))][h][:, 0].sum()
                    if not np.isclose(size, ref, rtol=1e-7, atol=1e-6):
                        raise ValueError(f"Trade volume differs {tag} {chain.code(k)} {h}")
                    ratios.append(abs(qty) / size)
        worst[tag] = round(float(max(ratios)) * 100, 5)
    return worst


def match(lots, capacity):
    """Pair buys to sells without using the same liquidity twice in a minute."""
    left = {k: min(abs(n), capacity.get(k, 0)) for k, n in lots.items()}
    for buy in sorted(k for k, v in lots.items() if v > 0):
        for sell in sorted(k for k, v in lots.items() if v < 0):
            count = min(left[buy], left[sell])
            if count > 0:
                lots[buy] -= count
                lots[sell] += count
                left[buy] -= count
                left[sell] -= count
                yield buy, sell, count


def submit_and_match(lots, previous, current):
    """Submit against the last observed minute. Pair partial fills in the next minute."""
    capacity = current.copy()
    for buy, sell, sent in match(lots.copy(), previous):
        n = min(sent, capacity.get(buy, 0), capacity.get(sell, 0))
        if n <= 0:
            continue
        capacity[buy] -= n
        capacity[sell] -= n
        lots[buy] -= n
        lots[sell] += n
        yield buy, sell, n


def sweep(chain, book, minute, cap, close, style, cost, *, executions=None, lagged_size=False):
    """Unknown future volume can limit a fill, never change the parent decision."""
    if not 0 < cap <= 1 or style not in ("vwap", "adverse"):
        raise ValueError("Unknown scenario")
    source = {k: minute.get((chain.d.symbol, chain.code(k)), {}) for k in chain.legs}
    balance = {}
    funding = basis = fees = slip = 0.0
    peak = 0.0
    count = minutes = 0
    times = []
    cumulative = np.cumsum(chain.d.cashflow)
    endpoint = 24 * int(book.days[-1]) + 23
    # Funding is linear in inventory. Each unit earns the remaining settlements
    # strictly after its fill. Covering the short removes those future credits.
    for h, end, lots in parent_orders(book, close):
        last = 0
        previous = {}
        for when in range(h, end):
            if any(k > 0 and when >= k * 24 + 8 and q for k, q in lots.items()):
                break
            available = {k: source[k][when] for k, q in lots.items() if q and when in source[k]}
            for m in range(60):
                room = {k: int(v[m, 0] * cap * 1000 + 1e-9) for k, v in available.items()}
                used = {}
                deals = submit_and_match(lots, previous, room) if lagged_size else match(lots, room)
                for buy, sell, n in deals:
                    count += 1
                    for leg, inc in ((buy, n), (sell, -n)):
                        volume, avg, lo, hi = available[leg][m]
                        used[leg] = used.get(leg, 0) + n
                        peak = max(peak, used[leg] / (1000 * volume))
                        delta = inc / 1000
                        ref = avg if style == "vwap" else hi if inc > 0 else lo
                        fee, drag, _ = cost.fill(leg, delta, ref)
                        if executions is not None:
                            executions.append((when, m, leg, inc, ref))
                        balance[leg] = balance.get(leg, 0) + inc
                        if leg == PERP:
                            funding -= delta * (cumulative[endpoint] - cumulative[when])
                        basis -= delta * ref
                        slip += drag
                        fees += fee
                    if sum(balance.values()) or any(q > 0 for k, q in balance.items() if k != SPOT):
                        raise ArithmeticError("Unpaired fill")
                previous = room
                if used:
                    minutes += 1
                    last = (when - h) * 60 + m + 1
                if not any(lots.values()):
                    break
            if not any(lots.values()):
                break
        if any(lots.values()):
            return dict(complete=False, unfinished_lots=sum(abs(x) for x in lots.values()) // 2)
        times.append(last)
    if any(balance.values()) or peak > cap + 1e-8:
        raise ArithmeticError("Residual inventory or excessive participation")
    return dict(
        complete=True,
        funding=funding,
        basis=basis,
        fees=fees,
        slip=slip,
        peak=peak,
        children=count,
        minutes=minutes,
        elapsed=times,
    )


def combine(rows):
    if any(not x["complete"] for x in rows):
        return dict(complete=False, unfinished_sleeves=sum(not x["complete"] for x in rows))
    flows = {k: sum(x[k] for x in rows) for k in ("funding", "basis", "fees", "slip")}
    net = flows["funding"] + flows["basis"] - flows["fees"] - flows["slip"]
    elapsed = [v for x in rows for v in x["elapsed"]]
    return dict(
        complete=True,
        **{k: round(float(v), 6) for k, v in flows.items()},
        net=round(float(net), 6),
        return_pct=pct(net),
        paired_fills=sum(x["children"] for x in rows),
        peak_share_pct=round(float(max(x["peak"] for x in rows)) * 100, 6),
        parents=len(elapsed),
        median_minutes=float(np.median(elapsed)),
        max_minutes=int(max(elapsed)),
    )


def run(cache):
    name = locked()
    if name != TAGS[0]:
        raise ValueError("Mismatch")
    chains = [load_chain(cache, s, True) for s in SYMBOLS]
    f = build(chains, LOCK_DATE)
    books = run_all(chains, f, TAGS)
    published = json.loads(RESULT.read_text(encoding="utf8"))
    for tag, (b, _) in books.items():
        np.testing.assert_allclose(published["summary"][tag]["net"], b.daily.sum(), atol=1e-6, rtol=0)
    minute = read_minutes(cache, requested(chains, books))
    peak = verify_volume(chains, books, minute)
    results = {}
    for label, case in CASES.items():
        results[label] = {
            tag: combine(
                [sweep(c, b, minute, *case) for c, b in zip(chains, books[tag][1], strict=True)]
            )
            for tag in TAGS
        }
        print(label, {k: v.get("return_pct") for k, v in results[label].items()}, flush=True)
    return dict(
        selected=name,
        peak_hourly_share_pct=peak,
        sensitivity=results,
        minute_archives=len(pins(MINUTE)) + len(manifest(MINUTE)),
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=ROOT / "local")
    p.add_argument("--initial", action="store_true")
    o = p.parse_args()
    save(OUT, run(o.cache), o.initial)


if __name__ == "__main__":
    main()
