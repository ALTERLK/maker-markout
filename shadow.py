"""Read-only forward integration check. No account, order entry, virtual fills or P&L."""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from threading import Event, Thread

import numpy as np

from acquire import ROOT, VENUES, sha
from bridge import scorer
from features import US
from streams import CHANNELS, Hold, Window, listen, now

BUDGET_MS = 100


def predict(proc, x):
    proc.stdin.write(x.astype("<f4", copy=False).tobytes())
    proc.stdin.flush()
    prob = np.frombuffer(proc.stdout.read(len(x) * 8), dtype="<f8")
    if len(prob) != len(x) or not ((prob >= 0) & (prob <= 1)).all():
        raise RuntimeError("Invalid probability packet")
    return prob


def stats(values):
    if not values:
        return {}
    return {f"p{p}": round(float(np.percentile(values, p)), 3) for p in (50, 95, 99, 100)}


def utc(us):
    return datetime.fromtimestamp(us / US, timezone.utc).isoformat(timespec="seconds")


def observe(root, seconds):
    folder = root / "scores"
    model = folder / "model-5.bin"
    config = json.loads((folder / "fold-5.json").read_text(encoding="utf-8"))
    cut = np.repeat([config["thresholds"][v]["full"] for v in VENUES], 2)
    digest = sha(model)
    stop, window = Event(), Window()
    workers = [Thread(target=listen, args=(c, window, stop), daemon=True) for c in CHANNELS]
    held = Counter()
    elapsed, costs = [], []
    flagged = 0
    for worker in workers:
        worker.start()
    try:
        with subprocess.Popen(
            [str(scorer()), str(model), "--interactive"], stdin=subprocess.PIPE, stdout=subprocess.PIPE
        ) as proc:
            try:
                # Allow 10 seconds for feed connection plus 60 seconds of feature history.
                first = (now() // US + 71) * US
                print("Starting observation at", utc(first), flush=True)
                for i in range(seconds):
                    cutoff = first + i * US
                    time.sleep(max(0.0, (cutoff - now()) / US))
                    start = time.perf_counter_ns()
                    try:
                        if now() - cutoff > BUDGET_MS * 1_000:
                            raise Hold("late_start")
                        x = window.features(cutoff, config["features"])
                        prob = predict(proc, x)
                        rejected = int(np.sum(prob > cut))
                        cost = (time.perf_counter_ns() - start) / 1e6
                        delay = (now() - cutoff) / 1e3
                        costs.append(cost)
                        elapsed.append(delay)
                        if not 0 <= delay <= BUDGET_MS:
                            raise Hold("deadline")
                        flagged += rejected
                    except Hold as exc:
                        held[str(exc)] += 1
                    if (i + 1) % 60 == 0 or i == 0:
                        print(i + 1, "ticks,", dict(held), "suppressed,", stats(elapsed), flush=True)
            finally:
                proc.stdin.close()
                proc.wait(timeout=5)
    finally:
        stop.set()
        for worker in workers:
            worker.join(12)
    if proc.returncode or any(w.is_alive() for w in workers):
        raise RuntimeError("Integration check did not terminate cleanly")
    if sha(model) != digest:
        raise RuntimeError("Model changed during observation")
    return dict(
        first_utc=utc(first),
        last_utc=utc(cutoff),
        training_through=config["train_last"],
        model_sha256=digest,
        deadline_ms=BUDGET_MS,
        scheduled_ticks=seconds,
        scored_ticks=len(costs),
        on_time_ticks=seconds - held.total(),
        suppressed=dict(held),
        scores_per_tick=4,
        sides_filtered_on_time=flagged,
        processing_ms=stats(costs),
        from_cutoff_ms=stats(elapsed),
        events_including_warmup=dict(window.events),
        connection_errors={f"{k}/{e}": n for (k, e), n in window.failures.items()},
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=ROOT / "local")
    p.add_argument("--seconds", type=int, default=600)
    args = p.parse_args()
    if not 1 <= args.seconds <= 1800:
        p.error("Use between 1 and 1800 seconds")
    result = observe(args.cache, args.seconds)
    out = json.dumps(result, sort_keys=True, indent=2)
    print(out)
    (args.cache / "shadow.json").write_text(out + "\n", encoding="utf-8")
    if not result["on_time_ticks"]:
        raise SystemExit("No timely evaluations. Check connectivity and feed compatibility.")


if __name__ == "__main__":
    main()
