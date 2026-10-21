"""Public source inventory for the eight non-BTC/ETH June 2025 inverse listings."""

from __future__ import annotations

import argparse
import json
import time
from datetime import date
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from acquire import ROOT
from archives import DEV, END, LOCK_DATE, TEST, input_path
from delivery_archives import BARS, candidates, collect
from delivery_design import save

ASSETS = ("BNB", "ADA", "LINK", "BCH", "XRP", "DOT", "LTC", "SOL")
FIRST = date(2022, 1, 1)
TRANSFER = "transfer"
TARGETS = ("BTC", "ETH")
SOURCE = {DEV: (FIRST, LOCK_DATE), TEST: (LOCK_DATE, END), TRANSFER: (FIRST, END)}


def universe(subset):
    return TARGETS if subset == TRANSFER else ASSETS


ORIGIN = date(1970, 1, 1)
HOUR = 3600000
URL = "https://dapi.binance.com/dapi/v1/fundingRate"


def index(day):
    return 12 * day.year + day.month - 1


def period(i):
    return date(i // 12, i % 12 + 1, 1)


def files(subset):
    start, end = SOURCE[subset]
    for i in range(index(start), index(end)):
        month = f"{period(i):%Y-%m}"
        for asset in universe(subset):
            spot = f"{asset}USDT"
            yield f"spot/monthly/klines/{spot}/1h/{spot}-1h-{month}.zip"
            suffixes = ["PERP"] + [f"{dt:%y%m%d}" for dt in candidates(i // 12, i % 12 + 1)]
            for suf in suffixes:
                symbol = f"{asset}USD_{suf}"
                for bar in BARS:
                    yield f"futures/cm/monthly/{bar}/{symbol}/1h/{symbol}-1h-{month}.zip"


def registry(subset, suffix):
    return ROOT / "evidence" / f"inverse_{subset}_{suffix}.json"


def gap_files(subset=DEV):
    for s in universe(subset):
        for suffix in ("PERP", "230929", "231229"):
            symbol = s + "USD_" + suffix
            for bar in BARS:
                for d in range(28, 32):
                    yield f"futures/cm/daily/{bar}/{symbol}/1h/{symbol}-1h-2023-08-{d}.zip"


def inventory(subset):
    entries = json.loads(registry(subset, "files").read_text(encoding="utf8"))
    if set(entries) != set(files(subset)):
        raise ValueError("Wrong input inventory")
    if subset in (DEV, TRANSFER):
        gap = json.loads(registry(subset, "gap").read_text(encoding="utf8"))
        if set(gap) != set(gap_files(subset)):
            raise ValueError("Unexpected supplement")
        entries.update(gap)
    return {k: r for k, r in entries.items() if r}


def requests(subset):
    start, end = SOURCE[subset]
    for i in range(index(start), index(end), 3):
        t1 = period(i)
        t2 = min(period(i + 3), end)
        for s in universe(subset):
            yield (s, t1, t2)


def source(s, t1, t2):
    k = f"{s}USD_PERP"
    a = (t1 - ORIGIN).days * 24 * HOUR
    b = (t2 - ORIGIN).days * 24 * HOUR
    query = urlencode({"symbol": k, "startTime": a, "endTime": b - 1, "limit": 1000})
    return f"futures/cm/settlements/{k}-{t1}-{t2}.json", URL + "?" + query


def normalise(s, t1, t2, payload):
    a = (t1 - ORIGIN).days * 24 * HOUR
    b = (t2 - ORIGIN).days * 24 * HOUR
    rows = []
    last = a - 1
    for item in json.loads(payload):
        t = int(item["fundingTime"])
        rate = float(item["fundingRate"])
        if (
            item["symbol"] != f"{s}USD_PERP"
            or not last < t < b
            or not abs(rate) < 1.0
            or t % HOUR > 60000
        ):
            raise ValueError(f"Bad settlement {s} {t1} {t}")
        rows.append([t, format(rate, ".10f")])
        last = t
    if len(rows) >= 1000:
        raise ValueError("Settlement request may be truncated")
    return json.dumps(rows, separators=(",", ":"), allow_nan=False).encode("ascii")


def settlement(cache, s, t1, t2, fetch=False):
    key, url = source(s, t1, t2)
    path = input_path(cache, key)
    if not path.is_file() and fetch:
        for attempt in range(4):
            try:
                with urlopen(
                    Request(url, headers={"User-Agent": "market-research/1.0"}), timeout=36
                ) as r:
                    data = r.read(250000)
                normalise(s, t1, t2, data)
                break
            except OSError:
                if attempt >= 3:
                    raise
                time.sleep(2**attempt)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    pairs = normalise(s, t1, t2, path.read_bytes())
    return key, dict(sha256=sha256(pairs).hexdigest(), count=len(json.loads(pairs))), json.loads(pairs)


def pull_rates(cache, subset, initial):
    details = {}
    for x in requests(subset):
        k, info, _ = settlement(cache, *x, fetch=True)
        details[k] = info
    save(registry(subset, "rates"), details, initial)
    print(
        "Verified",
        sum(d["count"] for d in details.values()),
        "funding events in",
        len(details),
        "intervals",
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cache", type=Path, default=ROOT / "local")
    ap.add_argument("--initial", action="store_true")
    ap.add_argument("--jobs", type=int, choices=range(1, 7), default=4)
    ap.add_argument("--subset", choices=(DEV, TEST, TRANSFER), default=DEV)
    ap.add_argument("--part", choices=("files", "rates", "gap", "both"), default="both")
    o = ap.parse_args()
    if o.part in ("files", "both"):
        collect(o.cache, list(files(o.subset)), registry(o.subset, "files"), o.jobs, o.initial, True)
    if o.subset in (DEV, TRANSFER) and o.part in ("gap", "both"):
        collect(o.cache, list(gap_files(o.subset)), registry(o.subset, "gap"), o.jobs, o.initial, True)
    if o.part in ("rates", "both"):
        pull_rates(o.cache, o.subset, o.initial)


if __name__ == "__main__":
    main()
