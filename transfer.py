"""Fetch the paired ETH transfer panel independently of the BTC design panel."""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from acquire import ROOT, download, files
from sweeps import PINS, TRANSFER


def inputs():
    return [k.replace("BTCUSDT", "ETHUSDT") for k in files(TRANSFER)]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=ROOT / "local")
    p.add_argument("--jobs", type=int, choices=range(1, 5), default=3)
    p.add_argument("--initial", action="store_true", help="Create a new input manifest only once")
    args = p.parse_args()
    if args.initial and PINS.exists():
        p.error("Cannot overwrite an existing manifest")
    items = inputs()
    pins = {} if args.initial else json.loads(PINS.read_text(encoding="utf8"))
    if not args.initial and set(items) != set(pins):
        p.error("Unexpected transfer panel")
    records = {}
    with ThreadPoolExecutor(args.jobs) as pool:
        tasks = {pool.submit(download, args.cache, k, pins.get(k)): k for k in items}
        for job in as_completed(tasks):
            k = tasks[job]
            records[k] = job.result()
            if len(records) % 6 == 0:
                print(len(records), "of", len(items), "verified", flush=True)
    if args.initial:
        with PINS.open("x", encoding="utf8", newline="\n") as f:
            json.dump(records, f, indent=2, sort_keys=True)
            f.write("\n")
    print(f"{len(records)} files, {sum(r['bytes'] for r in records.values()):,} compressed bytes")


if __name__ == "__main__":
    main()
