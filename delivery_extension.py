"""Independent date extension. Fetch the first 20 UTC days after the monthly sample."""

from __future__ import annotations

import argparse
import json
import time
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import numpy as np

from acquire import ROOT
from archives import END, FEED_PATHS, LOCK_DATE, SYMBOLS
from carry_data import EPOCH, OPEN, Instrument, clean_legs, offset, read_feed
from delivery_archives import BARS, candidates, collect
from delivery_book import report, run_all
from delivery_design import PRIMARY, RESULT, build, save
from delivery_evaluate import locked, pct
from delivery_panel import PERP, SPOT, Contract, clean, curve, load_chain

COUNT = 20
THROUGH = END + timedelta(days=COUNT)
FILES = ROOT / "evidence" / "delivery_extension_files.json"
RATES = ROOT / "evidence" / "delivery_extension_rates.json"
OUTPUT = ROOT / "evidence" / "delivery_extension.json"
BASE_MS = (END - EPOCH).days * 86400000
URL = "https://fapi.binance.com/fapi/v1/fundingRate"


def paths():
    for dx in range(COUNT):
        day = END + timedelta(days=dx)
        for s in SYMBOLS:
            for tag in ("spot", "perp", "mark"):
                folder = FEED_PATHS[tag].replace("/monthly/", "/daily/")
                yield f"{folder}/{s}/1h/{s}-1h-{day}.zip"
            for dt in candidates(day.year, day.month):
                # Only demand quarters already in the preceding delivery cycle.
                if dt > day and dt <= date(2027, 3, 31):
                    code = f"{s}_{dt:%y%m%d}"
                    for kind in BARS:
                        yield f"futures/um/daily/{kind}/{code}/1h/{code}-1h-{day}.zip"


def canonical_rates(rows, s):
    pairs = []
    for row in rows:
        if row["symbol"] != s:
            raise ValueError("Contract mismatch")
        stamp = int(row["fundingTime"])
        lag = stamp - BASE_MS - len(pairs) * 8 * 3600000
        r = float(row["fundingRate"])
        if not 0 <= lag < 60000 or not abs(r) < 1:
            raise ValueError("Unexpected funding record")
        pairs.append([stamp, format(r, ".10f")])
    if len(pairs) != COUNT * 3:
        raise ValueError("Incomplete settlement grid")
    return json.dumps(pairs, separators=(",", ":"), allow_nan=False).encode("ascii")


def funding(cache, s):
    dest = cache / "binance" / "settlements" / f"{s}-2026-12-01_20.json"
    if not dest.is_file():
        query = urlencode(
            {"symbol": s, "startTime": BASE_MS, "endTime": BASE_MS + COUNT * 86400000 - 1, "limit": 100}
        )
        for trial in range(3):
            try:
                req = Request(URL + "?" + query, headers={"User-Agent": "market-research/1.0"})
                with urlopen(req, timeout=30) as f:
                    response = f.read(50000)
                canonical_rates(json.loads(response), s)
                break
            except OSError:
                if trial == 2:
                    raise
                time.sleep(1 + trial)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(response)
    data = canonical_rates(json.loads(dest.read_bytes()), s)
    vector = np.zeros(COUNT * 24)
    vector[::8] = [float(r) for t, r in json.loads(data)]
    return vector, dict(settlements=COUNT * 3, sha256=sha256(data).hexdigest())


def extend(cache, s, pins, rates):
    p = load_chain(cache, s, True)
    old = p.d
    n = offset(THROUGH) * 24
    h = old.n * 24

    def block(location, code):
        subset = {k: v for k, v in pins.items() if k.startswith(f"{location}/{code}/")}
        a = read_feed(subset, cache, n, "bars")
        if len(subset) != COUNT or np.isfinite(a[:h, OPEN]).any():
            raise ValueError("Daily coverage mismatch")
        return a[h:]

    def join(tag, arr):
        return np.vstack([arr, block(FEED_PATHS[tag].replace("/monthly/", "/daily/"), s)])

    spot, sv = clean_legs(join("spot", old.spot))
    perp, pv = clean_legs(join("perp", old.perp))
    mark = join("mark", old.mark)
    proxy = ~np.isfinite(mark[:, OPEN])
    mark[proxy] = perp[proxy]
    proxy[:h] = old.proxy
    avail = sv & pv
    avail[:h] = old.available
    rate = np.r_[old.rates, rates]
    d = Instrument(s, spot, perp, mark, rate, mark[:, OPEN] * rate, avail, proxy, {})
    legs = {
        SPOT: Contract(spot, spot, avail, np.zeros(n, bool)),
        PERP: Contract(perp, mark, avail, proxy),
    }
    for k, prev in p.legs.items():
        if k <= 0:
            continue
        a, b = [np.full((COUNT * 24, 6), np.nan) for _ in BARS]
        if k >= old.n:
            a, b = [block("futures/um/daily/" + folder, p.code(k)) for folder in BARS]
        bars = np.vstack([prev.bars, a])
        marks = np.vstack([prev.marks, b])
        leg = clean(bars, marks, k)
        leg.proxy[:h] = prev.proxy
        legs[k] = leg
    return curve(d, legs)


def extension(panel):
    name = locked()
    ref = json.loads(RESULT.read_text(encoding="utf8"))
    methods = (name, PRIMARY, "near", "far", "longest", "average_trailing28")
    full = build(panel, LOCK_DATE)
    live = run_all(panel, full, methods)
    reset = run_all(panel, build(panel, END), methods)
    out = {}
    for tag in methods:
        b = live[tag][0]
        original = ref["summary"][tag]
        # Before forced closure, extending the input must not change a decision.
        interim = b.equity[-24 * COUNT - 1] - b.initial
        close_pnl = b.daily[-COUNT:].sum()
        out[tag] = dict(
            full=report(b),
            restart=report(reset[tag][0]),
            through_nov_open_inventory=round(float(interim), 6),
            last_20_net=round(float(close_pnl), 6),
            last_20_pct=pct(close_pnl),
            net_vs_nov_close=round(float(b.daily.sum() - original["net"]), 6),
            switches_20=int(b.switches[-COUNT:].sum()),
        )
    return dict(
        first=str(END),
        last=str(THROUGH - timedelta(days=1)),
        days=COUNT,
        continuous_days=len(full.days),
        strategies=out,
        selected=name,
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cache", type=Path, default=ROOT / "local")
    ap.add_argument("--initial", action="store_true")
    ap.add_argument("--jobs", type=int, default=4, choices=range(1, 7))
    ap.add_argument("--fetch", action="store_true")
    o = ap.parse_args()
    rates = {s: funding(o.cache, s) for s in SYMBOLS}
    save(RATES, {s: r[1] for s, r in rates.items()}, o.initial and o.fetch)
    if o.fetch:
        collect(o.cache, list(paths()), FILES, o.jobs, o.initial)
        return
    pins = json.loads(FILES.read_text(encoding="utf8"))
    if set(pins) != set(paths()):
        raise ValueError("Daily file set changed")
    result = extension([extend(o.cache, s, pins, rates[s][0]) for s in SYMBOLS])
    save(OUTPUT, result, o.initial)
    print({k: (r["last_20_pct"], r["restart"]["return_pct"]) for k, r in result["strategies"].items()})


if __name__ == "__main__":
    main()
