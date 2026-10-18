"""Collect Binance linear delivery histories without crossing the research cutoff."""

from __future__ import annotations

import argparse
import json
import time
from calendar import monthrange
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from hashlib import sha256
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZipFile

from acquire import ROOT
from archives import DEV, MINUTE, SUBSETS, SYMBOLS, TEST, URL, input_path

BARS = ("klines", "markPriceKlines")


def maturity(year, month):
    if month not in (3, 6, 9, 12):
        raise ValueError("Not a quarter end")
    last = monthrange(year, month)[1]
    return date(year, month, last - (date(year, month, last).weekday() - 4) % 7)


def candidates(y, m):
    # Cover current and next quarter. At a roll, the next far contract can
    # already have history in the last days of the delivery month.
    k = y * 12 + m - 1
    for n in range(k, k + 7):
        yy, mm = n // 12, n % 12 + 1
        if not mm % 3:
            yield maturity(yy, mm)


def key(sym, expiry, kind, month, bar="1h"):
    name = f"{sym}_{expiry:%y%m%d}"
    return f"futures/um/monthly/{kind}/{name}/{bar}/{name}-{bar}-{month}.zip"


def universe(subset):
    if subset == MINUTE:
        return [
            x.replace("/1h/", "/1m/").replace("-1h-", "-1m-")
            for x in sorted(pins(TEST))
            if "/klines/" in x
        ]
    start, end = SUBSETS[subset]
    return [
        key(sym, exp, k, f"{i // 12}-{i % 12 + 1:02d}")
        for i in range(start.year * 12 + start.month - 1, end.year * 12 + end.month - 1)
        for sym in SYMBOLS
        for exp in candidates(i // 12, i % 12 + 1)
        for k in BARS
    ]


def registry(subset):
    return ROOT / "evidence" / f"delivery_{subset}_files.json"


def pins(subset):
    data = json.loads(registry(subset).read_text(encoding="utf8"))
    if set(data) != set(universe(subset)):
        raise ValueError("Delivery archive inventory differs")
    return {k: v for k, v in data.items() if v is not None}


def fetch(root, name, pin, *, optional=False):
    out = input_path(root, name)
    if out.is_file():
        data = out.read_bytes()
    else:
        cap = 8_000_000 if "/1m/" in name else 1_000_000
        for n in range(4):
            try:
                with urlopen(
                    Request(URL + name, headers={"User-Agent": "market-research/1.0"}), timeout=45
                ) as r:
                    data = r.read(cap + 1)
                    if r.status != 200 or len(data) > cap or not data.startswith(b"PK"):
                        raise ValueError(f"Invalid zip for {name}")
                break
            except OSError as exc:
                if optional and isinstance(exc, HTTPError) and exc.code == 404:
                    return None
                if n == 3:
                    raise
                time.sleep(1 + n)
    record = {"bytes": len(data), "sha256": sha256(data).hexdigest()}
    if pin is not None and record != pin:
        raise ValueError(f"Changed archive {name}")
    if not out.is_file():
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".part")
        tmp.write_bytes(data)
        with ZipFile(tmp) as z:
            if z.testzip():
                raise ValueError(f"Corrupt input {name}")
        tmp.replace(out)
    return record


def collect(root, paths, stored, jobs, initial, allow_absent=False):
    existing = None if initial else json.loads(stored.read_text(encoding="utf8"))
    if initial and stored.exists():
        raise FileExistsError(stored)
    if existing is not None and set(existing) != set(paths):
        raise ValueError("Source universe changed")
    got = {}
    errors = []
    with ThreadPoolExecutor(jobs) as pool:
        tasks = {}
        for name in paths:
            if existing is not None and existing[name] is None:
                got[name] = None
                continue
            tasks[
                pool.submit(
                    fetch,
                    root,
                    name,
                    None if initial else existing[name],
                    optional=initial and allow_absent,
                )
            ] = name
        for n, job in enumerate(as_completed(tasks), 1):
            name = tasks[job]
            try:
                got[name] = job.result()
            except Exception as exc:
                errors.append(name)
                print(f"Failed {name} {str(exc)[:110]}", flush=True)
            if n % 64 == 0:
                print(n, "of", len(tasks), "checked", flush=True)
    if errors:
        raise ValueError(f"{len(errors)} downloads incomplete")
    if initial:
        with stored.open("x", encoding="utf8", newline="\n") as f:
            json.dump(got, f, sort_keys=True, indent=2)
            f.write("\n")
    present = [v["bytes"] for v in got.values() if v]
    print(len(present), "present of", len(got), "total keys,", sum(present), "bytes")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cache", type=Path, default=ROOT / "local")
    ap.add_argument("--jobs", type=int, default=4, choices=range(1, 7))
    ap.add_argument("--subset", choices=(DEV, TEST, MINUTE), default=DEV)
    ap.add_argument("--initial", action="store_true")
    o = ap.parse_args()
    collect(o.cache, universe(o.subset), registry(o.subset), o.jobs, o.initial, o.subset != MINUTE)


if __name__ == "__main__":
    main()
