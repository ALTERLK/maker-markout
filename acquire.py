"""Acquire only the public first-of-month BTCUSDT files used by this study."""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from hashlib import file_digest, sha256
from pathlib import Path
from time import sleep
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
LOCK = ROOT / "evidence" / "inputs.json"
VENUES = ("binance-futures", "bybit")
KINDS = ("quotes", "trades", "derivative_ticker")
SYMBOL = "BTCUSDT"
DAYS = tuple(f"{n // 12}-{n % 12 + 1:02d}-01" for n in range(2023 * 12 + 11, 2026 * 12 + 11))
HOLDOUT = "2026-12-01"
BASE = "https://datasets.tardis.dev/v1"
LIMIT = 512 * 1024 * 1024


def key(day, venue, kind):
    if day not in (*DAYS, HOLDOUT) or venue not in VENUES or kind not in KINDS:
        raise ValueError("Unknown input")
    return f"{venue}/{kind}/{day.replace('-', '/')}/{SYMBOL}.csv.gz"


def sha(path):
    with path.open("rb") as f:
        return file_digest(f, "sha256").hexdigest()


def files(days=DAYS):
    return [key(d, v, k) for d in days for v in VENUES for k in KINDS]


def pinned(holdout=False):
    path = LOCK.with_name("holdout_inputs.json") if holdout else LOCK
    pins = json.loads(path.read_text(encoding="utf-8"))
    if set(pins) != set(files([HOLDOUT]) if holdout else files()):
        raise ValueError("Input manifest does not cover the specified panel")
    return pins


def download(root, item, pin):
    dst = root / "raw" / item
    dst.parent.mkdir(exist_ok=True, parents=True)
    if dst.exists():
        checksum = sha(dst)
        if not pin or checksum == pin["sha256"]:
            return {"sha256": checksum, "bytes": dst.stat().st_size}
        raise ValueError(f"Local hash mismatch for {item}. Check the file before replacing it.")
    tmp = dst.with_suffix(".part")
    url = f"{BASE}/{item}"
    for attempt in range(4):
        hasher = sha256()
        size = 0
        try:
            req = Request(url, headers={"User-Agent": "maker-markout/1.0"})
            with urlopen(req, timeout=75) as response, tmp.open("wb") as dest:
                if response.status != 200:
                    raise OSError(f"Unexpected status {response.status}")
                while block := response.read(1 << 20):
                    if not size and not block.startswith(b"\x1f\x8b"):
                        raise ValueError("Expected gzip")
                    size += len(block)
                    if size > LIMIT:
                        raise ValueError("Unexpected input size")
                    hasher.update(block)
                    dest.write(block)
                if size == 0 or size != int(response.headers.get("Content-Length", size)):
                    raise OSError("Short download")
            record = {"sha256": hasher.hexdigest(), "bytes": size}
            if pin and record != pin:
                raise ValueError(f"Upstream file changed for {item}. Do not mix vintages.")
            tmp.replace(dst)
            return record
        except OSError as exc:
            if attempt == 3:
                raise
            print(f"Retry {item} after {type(exc).__name__}", file=sys.stderr, flush=True)
            sleep(2 ** (attempt + 1))
        finally:
            tmp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=ROOT / "local")
    parser.add_argument("--jobs", type=int, default=3, choices=range(1, 5))
    parser.add_argument("--day", choices=DAYS)
    parser.add_argument(
        "--holdout", action="store_true", help="Fetch only the separate December 2026 check"
    )
    parser.add_argument(
        "--initial-manifest", action="store_true", help="Only for the original data snapshot"
    )
    args = parser.parse_args()
    manifest = LOCK.with_name("holdout_inputs.json") if args.holdout else LOCK
    if args.holdout and args.day:
        parser.error("The independent check has a fixed date")
    if args.initial_manifest and (manifest.exists() or args.day):
        parser.error("Initial capture requires all inputs and a new manifest")
    items = files([HOLDOUT]) if args.holdout else files([args.day]) if args.day else files()
    pins = {} if args.initial_manifest else pinned(holdout=args.holdout)
    records = {}
    errors = []
    with ThreadPoolExecutor(args.jobs) as pool:
        jobs = {pool.submit(download, args.cache, k, pins.get(k)): k for k in items}
        for job in as_completed(jobs):
            k = jobs[job]
            try:
                records[k] = job.result()
                print(f"{len(records):03d}/{len(items)} {k} {records[k]['bytes']:,}", flush=True)
            except Exception as exc:
                errors.append(k)
                print("Failed", k, str(exc)[:140], file=sys.stderr, flush=True)
    if errors:
        raise SystemExit(f"{len(errors)} incomplete files. Re-run to retry.")
    if args.initial_manifest:
        manifest.parent.mkdir(exist_ok=True, parents=True)
        with manifest.open("x", encoding="utf8", newline="\n") as f:
            json.dump(records, f, indent=2, sort_keys=True)
            f.write("\n")
    print(f"{len(records)} files, {sum(r['bytes'] for r in records.values()):,} compressed bytes")


if __name__ == "__main__":
    main()
