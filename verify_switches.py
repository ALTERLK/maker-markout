"""Reconcile paired hedge reports without a network or numerical dependencies."""

from __future__ import annotations

import hashlib
from datetime import date

from verify_hedges import ROOT, check_months, close, ledger, read, require

BENCH = "average_trailing28"


def digest(stem):
    return hashlib.sha256((ROOT / f"{stem}.json").read_bytes()).hexdigest()


def time_audit(rows, first, size):
    require(len(rows) == size, "Monthly refit count")
    for i, row in enumerate(rows):
        when = date.fromisoformat(row["asof"])
        require(when == date(first + i // 12, i % 12 + 1, 1), "Calendar changed")
        for col, data in row.items():
            if col == "asof":
                continue
            gap = (when - date.fromisoformat(data["latest"])).days
            require(gap >= 2 and data["score"] >= 0 and data["train"] >= 200, "Immature training label")


def daily(stem, chosen, untrained, names):
    dev = read(stem + "_design")
    bulk = read(stem)
    execution = read(stem + "_checks")
    require(bulk["chosen"] == chosen == dev["chosen"], "Different model")
    require(bulk["days"] == 699 and bulk["hurdle_pp"] == 0.50, "Study period or hurdle")
    require(bulk.get("reference", bulk.get("benchmark")) == BENCH, "Wrong benchmark")
    require(
        bulk.get("spec_digest", bulk.get("design_digest")) == digest(stem + "_design"), "Design checksum"
    )
    time_audit(dev["windows"], 2022, 36)
    time_audit(bulk["windows"], 2025, 23)
    b = bulk["cases"]["base"]
    m = bulk["monthly"]
    check_months(m, b)
    for key, v in read("delivery")["summary"].items():
        if key in b:
            require(all(b[key].get(k) == val for k, val in v.items()), "Legacy hedge mismatch")
    for name, book in b.items():
        for year in ("2025", "2026"):
            y = sum(v["pnl"][name] for v in m if v["month"].startswith(year)) / 1000
            ref = sum(v["pnl"][BENCH] for v in m if v["month"].startswith(year)) / 1000
            close(y - ref, book["year_pp"][year], "Year gap")
            if "contributions_pp" in bulk:
                close(y, bulk["contributions_pp"][name][year], "Calendar attribution")
            elif year == "2026":
                close(y, bulk["contribution_2026_pp"][name], "Calendar attribution")
    for key in ("funding", "basis", "fees", "slip"):
        close(sum(v[key] for v in m), b[chosen][key], "Monthly components", 0.0001)
    for table in bulk["cases"].values():
        for name, book in table.items():
            ledger(book)
            require(book["capital"] == 100000, "Wrong capital")
            close(book["return_pct"], book["net"] / 1000, "Fixed denominator")
            diff = book["return_pct"] - table[BENCH]["return_pct"]
            close(diff, book["vs_28_pp"], "28-day comparison")
            close(diff, sum(book["sleeve_pp"].values()), "Attribution by market")
            close(diff, sum(book["year_pp"].values()), "Attribution by year")
            if "vs_no_fit_pp" in book:
                close(
                    book["return_pct"] - table[untrained]["return_pct"], book["vs_no_fit_pp"], "Ablation"
                )
    for name, comp in bulk["comparisons"].items():
        delta = [v["pnl"][chosen] - v["pnl"][name] for v in m]
        close(sum(delta) / 1000, comp["excess_pp"], "Total comparison")
        for year in ("2025", "2026"):
            value = sum(x for v, x in zip(m, delta, strict=True) if v["month"].startswith(year)) / 1000
            close(value, comp["by_year_pp"][year], "Calendar comparison")
        close((sum(delta) - max(delta)) / 1000, comp["ex_top_month_pp"], "Month concentration")
        for lo, hi in comp["paired_bands_pp"].values():
            require(lo <= hi, "Interval endpoints")
    hurdle = bulk["comparisons"][BENCH]
    passed = (
        hurdle["excess_pp"] >= bulk["hurdle_pp"]
        and hurdle["by_year_pp"]["2026"] > 0
        and bulk["comparisons"][untrained]["excess_pp"] > 0
        and bulk["cases"]["adverse"][chosen]["vs_28_pp"] > 0
    )
    require(passed == bulk["passed"], "Inconsistent decision")
    require(execution["hourly_pairs"] == len(names) * 2 * 24 * 699, "Incomplete mark audit")
    require(len(execution["restarts"]) == 23, "Missing starts")
    for ix in (0, 12):
        case = "base" if ix == 0 else "restart_2026"
        close(execution["restarts"][ix]["gap_pp"], bulk["cases"][case][chosen]["vs_28_pp"], "Restart")
    for case, table in execution["minute"].items():
        cap = {"ten_pct": 10.0, "one_pct": 1.0}.get(case, 5.0)
        require(set(table) == set(names), "Wrong minute methods")
        for r in table.values():
            if r["complete"]:
                ledger(r)
                require(0 < r["peak_share_pct"] <= cap, "Participation")
                close(r["return_pct"], r["net"] / 1000, "Minute return")
            else:
                require(
                    r["unfinished_sleeves"] > 0 and "net" not in r, "Incomplete fill reported as return"
                )
    print(
        f"Verified {stem} against 28-day funding, {hurdle['excess_pp']:+.3f} pp overall, {hurdle['by_year_pp']['2026']:+.3f} pp in 2026."
    )


def main():
    shared = {BENCH, "fast", "longest", "perpetual"}
    daily("adaptive", "fast", "same_window28", shared | {"same_window28"})
    daily(
        "reference",
        "cross_venue",
        "no_fit",
        shared | {"single_venue", "average_trailing7", "no_fit", "cross_venue"},
    )
    daily(
        "positioning",
        "switch_value",
        "switch_prior",
        shared | {"switch_value", "switch_prior", "without_positioning", "average_trailing7"},
    )
    for key, n in (("development", 188), ("evaluation", 92)):
        part = "reference_" + key + "_files"
        pins = read(part)
        require(
            len(pins) == n and all(len(bytes.fromhex(v)) == 32 for v in pins.values()),
            "Feed fingerprints",
        )
        report = "reference_design" if key == "development" else "reference"
        require(digest(part) == read(report)["source_digest"], "Reference checksum")
    require(
        read("reference_checks")["minute"]["close_01"][BENCH]
        == read("adaptive_checks")["minute"]["close_01"][BENCH],
        "Volume benchmark",
    )


if __name__ == "__main__":
    main()
