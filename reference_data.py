"""Canonical hourly, public cross-venue history. Prices here are never assumed executable."""

from __future__ import annotations

import argparse
import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from acquire import ROOT
from archives import DEV, END, LOCK_DATE, START, TEST
from delivery_archives import maturity
from delivery_design import save

HOUR = 3600000
URL = "https://www.deribit.com/api/v2/public/"
BOUNDS = {DEV: (START, LOCK_DATE), TEST: (LOCK_DATE, END)}
ASSETS = ("BTC", "ETH")
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")


def utc(d):
    return (d - date(1970, 1, 1)).days * 86400000


def label(d):
    return f"{d.day}{MONTHS[d.month - 1]}{d.year % 100:02}"


@dataclass(frozen=True)
class Chunk:
    asset: str
    expiry: date | None
    kind: str
    start: date
    stop: date

    @property
    def code(self):
        return self.asset + "-" + (label(self.expiry) if self.expiry else "PERPETUAL")

    @property
    def file(self):
        return f"{self.code}_{self.kind}_{self.start}_{self.stop}.json"

    @property
    def url(self):
        params = {
            "instrument_name": self.code,
            "start_timestamp": utc(self.start),
            "end_timestamp": utc(self.stop) - 1,
        }
        if self.kind == "bars":
            params["resolution"] = 60
            method = "get_tradingview_chart_data"
        else:
            method = "get_funding_rate_history"
            # The endpoint excludes the first hour. Request one more and
            # keep only the canonical half-open interval in canonical().
            params["start_timestamp"] -= HOUR
        return URL + method + "?" + urlencode(params)


def blocks(asset, expiry, kind, left, right):
    while left < right:
        nxt = min(right, left + timedelta(days=30 if kind == "rates" else 182))
        yield Chunk(asset, expiry, kind, left, nxt)
        left = nxt


def inventory(subset):
    a, b = BOUNDS[subset]
    for s in ASSETS:
        for kind in ("bars", "rates"):
            yield from blocks(s, None, kind, a, b)
        for year in range(a.year, b.year + 2):
            for m in (3, 6, 9, 12):
                d = maturity(year, m)
                yield from blocks(s, d, "bars", max(a, d - timedelta(days=364)), min(b, d))


def canonical(block, r):
    if block.kind == "rates":
        rows = [(int(v["timestamp"]), float(v["interest_1h"]), float(v["index_price"])) for v in r]
    elif r["status"] == "no_data":
        rows = []
    else:
        if r["status"] != "ok":
            raise ValueError("Unexpected chart response")
        rows = [
            (int(h), float(c), float(v), float(cost))
            for h, c, v, cost in zip(r["ticks"], r["close"], r["volume"], r["cost"], strict=True)
            if float(v) > 0
        ]
    a, b = utc(block.start), utc(block.stop)
    rows = [v for v in rows if a <= v[0] < b]
    if any(not all(map(math.isfinite, v)) or v[0] % HOUR or v[-1] <= 0 for v in rows):
        raise ValueError("Malformed historical data")
    if any(u[0] >= v[0] for u, v in zip(rows, rows[1:])):
        raise ValueError("Reversed or repeated hour")
    if block.kind == "bars" and any(v[1] <= 0 for v in rows):
        raise ValueError("Invalid futures price")
    if block.kind == "rates" and (len(rows) != (b - a) // HOUR or any(abs(v[1]) >= 0.1 for v in rows)):
        raise ValueError(
            f"Incomplete rate history, {len(rows)} rows for {(b - a) // HOUR} required hours"
        )
    return json.dumps(rows, separators=(",", ":"), allow_nan=False).encode()


def fetch(block):
    for j in range(5):
        try:
            time.sleep(0.36)
            with urlopen(
                Request(block.url, headers={"User-Agent": "historical-markets/1.0"}), timeout=35
            ) as res:
                doc = json.loads(res.read(3500000))
            if "error" in doc:
                msg = doc["error"]
                if msg.get("code") == 10028:
                    raise OSError("Slow down")
                raise ValueError(str(msg)[:160])
            return canonical(block, doc["result"])
        except (OSError, json.JSONDecodeError):
            if j == 4:
                raise
            time.sleep(2**j)


def location(cache, b):
    return cache / "term_reference" / b.file


def registry(subset):
    return ROOT / "evidence" / f"reference_{subset}_files.json"


def digest(payload):
    return sha256(payload).hexdigest()


def read(cache, b, pins):
    data = location(cache, b).read_bytes()
    if digest(data) != pins[b.file]:
        raise ValueError(f"Changed history for {b.file}")
    return json.loads(data)


def collect(cache, subset, initial):
    pins = {} if initial else json.loads(registry(subset).read_text(encoding="utf8"))
    blocks = list(inventory(subset))

    def run(b):
        dst = location(cache, b)
        try:
            raw = dst.read_bytes() if dst.is_file() else fetch(b)
            if not initial and digest(raw) != pins[b.file]:
                raise ValueError("Changed source")
            if not dst.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                with dst.open("xb") as f:
                    f.write(raw)
            return b.file, digest(raw)
        except (ValueError, OSError, KeyError) as e:
            print("Unavailable", b.file, str(e)[:140], flush=True)
            return b.file, None

    outcomes = {}
    with ThreadPoolExecutor(3) as pool:
        for i, (k, v) in enumerate(pool.map(run, blocks), 1):
            outcomes[k] = v
            if i % 32 == 0:
                print(i, "of", len(blocks), flush=True)
    if any(v is None for v in outcomes.values()):
        raise ValueError("Incomplete reference collection")
    save(registry(subset), outcomes, initial)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=ROOT / "local")
    p.add_argument("--initial", action="store_true")
    p.add_argument("subset", choices=BOUNDS)
    a = p.parse_args()
    collect(a.cache, a.subset, a.initial)


if __name__ == "__main__":
    main()
