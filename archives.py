"""Download public Binance monthly archives, with the evaluation window kept separate."""

from __future__ import annotations

import argparse
import csv
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from hashlib import sha256
from io import TextIOWrapper
from pathlib import Path
from urllib.request import Request, urlopen
from zipfile import ZipFile

from acquire import ROOT

URL = "https://data.binance.vision/data/"
SYMBOLS = ("BTCUSDT", "ETHUSDT")
FEEDS = ("spot", "perp", "mark", "funding")
START = date(2021, 1, 1)
LOCK_DATE = date(2025, 1, 1)
END = date(2026, 12, 1)
DEV = "development"
TEST = "evaluation"
MINUTE = "execution"
SUBSETS = {DEV: (START, LOCK_DATE), TEST: (LOCK_DATE, END), MINUTE: (LOCK_DATE, END)}
FEED_PATHS = {
    "spot": "spot/monthly/klines",
    "perp": "futures/um/monthly/klines",
    "mark": "futures/um/monthly/markPriceKlines",
    "funding": "futures/um/monthly/fundingRate",
}


def archive_name(venue, symbol, month):
    prefix = f"{FEED_PATHS[venue]}/{symbol}/"
    if venue == "funding":
        return f"{prefix}{symbol}-fundingRate-{month}.zip"
    return f"{prefix}1h/{symbol}-1h-{month}.zip"


def filenames(subset):
    if subset == MINUTE:
        return [
            k.replace("/1h/", "/1m/").replace("-1h-", "-1m-") for k in filenames(TEST) if "/klines/" in k
        ]
    a, b = SUBSETS[subset]
    return [
        archive_name(k, s, f"{m // 12:04d}-{m % 12 + 1:02d}")
        for m in range(a.year * 12 + a.month - 1, b.year * 12 + b.month - 1)
        for s in SYMBOLS
        for k in FEEDS
    ]


def manifest_name(subset):
    return ROOT / "evidence" / f"carry_{subset}_files.json"


def manifest(subset):
    data = json.loads(manifest_name(subset).read_text(encoding="utf8"))
    if set(data) != set(filenames(subset)):
        raise ValueError("Archive set has changed")
    return data


def input_path(cache, name):
    return cache / "binance" / name


def records(path):
    cap = 16_000_000 if "-1m-" in path.name else 4_000_000
    with ZipFile(path) as z:
        files = z.infolist()
        if len(files) != 1 or not files[0].filename.endswith(".csv") or files[0].file_size > cap:
            raise ValueError("Expected one candle or funding CSV")
        with z.open(files[0]) as f:
            for i, row in enumerate(csv.reader(TextIOWrapper(f, encoding="utf-8-sig"))):
                if not row:
                    continue
                if i == 0 and row[0].strip() in ("open_time", "calc_time", "Open time"):
                    continue
                if not row[0].isdigit():
                    raise ValueError(f"Bad timestamp at line {i + 1} of {path.name}")
                yield row


def fetch_payload(name):
    for attempt in range(4):
        try:
            req = Request(URL + name, headers={"User-Agent": "maker-markout/2.0"})
            with urlopen(req, timeout=40) as res:
                cap = 8_000_000 if "/1m/" in name else 1_000_000
                data = res.read(cap + 1)
                if res.status != 200 or len(data) > cap or not data.startswith(b"PK"):
                    raise ValueError("Invalid monthly archive")
                return data
        except OSError:
            if attempt == 3:
                raise
            time.sleep(2**attempt)


def download(cache, name, pin):
    dst = input_path(cache, name)
    dst.parent.mkdir(parents=True, exist_ok=True)
    data = dst.read_bytes() if dst.is_file() else fetch_payload(name)
    record = {"sha256": sha256(data).hexdigest(), "bytes": len(data)}
    if pin is not None and pin != record:
        raise ValueError(f"Archive changed {name}")
    if not dst.exists():
        tmp = dst.with_suffix(".part")
        tmp.write_bytes(data)
        with ZipFile(tmp) as z:
            if z.testzip() is not None:
                raise ValueError(f"Invalid archive {name}")
        tmp.replace(dst)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=ROOT / "local")
    parser.add_argument("--subset", choices=list(SUBSETS), default=DEV)
    parser.add_argument("--jobs", type=int, choices=range(1, 7), default=4)
    parser.add_argument(
        "--capture",
        action="store_true",
        help="Initial creation only. Never replace an existing manifest.",
    )
    args = parser.parse_args()
    lock = manifest_name(args.subset)
    if args.capture and lock.exists():
        parser.error("Existing manifest is immutable")
    pins = {} if args.capture else manifest(args.subset)
    jobs = filenames(args.subset)
    done = {}
    failed = []
    with ThreadPoolExecutor(args.jobs) as pool:
        futures = {pool.submit(download, args.cache, name, pins.get(name)): name for name in jobs}
        for job in as_completed(futures):
            name = futures[job]
            try:
                done[name] = job.result()
            except Exception as exc:
                print("Failed", name, str(exc)[:120], flush=True)
                failed.append(name)
            if (len(done) + len(failed)) % 32 == 0:
                print(len(done), "of", len(jobs), "verified", flush=True)
    if failed:
        raise SystemExit(f"{len(failed)} incomplete archives")
    if args.capture:
        with lock.open("x", encoding="utf8", newline="\n") as f:
            json.dump(done, f, sort_keys=True, indent=2)
            f.write("\n")
    print(f"{len(jobs)} files, {sum(v['bytes'] for v in done.values()):,} bytes")


if __name__ == "__main__":
    main()
