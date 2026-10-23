"""Offline integrity checks for published linear and inverse carry tables."""

from __future__ import annotations

import hashlib
import json
import math
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent / "evidence"


def read(stem):
    return json.loads((ROOT / f"{stem}.json").read_text(encoding="utf8"))


def require(test, label):
    if not test:
        raise ValueError(label)


def close(a, b, tag, atol=2e-5):
    if not math.isclose(a, b, abs_tol=atol, rel_tol=1e-10):
        raise ValueError(f"{tag} differs: {a} versus {b}")


def check_months(rows, books):
    require(len(rows) == 23 and sum(r["days"] for r in rows) == 699, "Wrong date span")
    require(
        [r["month"] for r in rows] == [f"{2025 + i // 12}-{i % 12 + 1:02d}" for i in range(23)],
        "Wrong months",
    )
    for tag, book in books.items():
        close(sum(v["pnl"][tag] for v in rows), book["net"], tag)
        close(book["net"] / 1000, book["return_pct"], tag)


def ledger(book):
    if "payments" in book:
        gross = book["payments"] + book["basis_and_fx"]
        drag = book["fees"] + book["slippage"]
        require(
            book["min_cover"] >= 0.1 and book["dated_pct"] <= book["deployed_pct"] <= 100,
            "Coverage error",
        )
    else:
        gross = book["funding"] + book["basis"]
        drag = book["fees"] + book["slip"]
    close(gross - drag, book["net"], "Gross and net P&L")
    require(book["fees"] >= 0 and drag >= book["fees"], "Negative friction")


def inputs(tag):
    source = read(tag)
    for row in source.values():
        if row is None:
            continue
        require(
            len(bytes.fromhex(row["sha256"])) == 32
            and row.get("bytes", row.get("count", row.get("settlements", 0))) > 0,
            "Bad source digest",
        )


def design(kind):
    src = read(kind + "_design")
    out = read(kind)
    digest = hashlib.sha256((ROOT / f"{kind}_design.json").read_bytes()).hexdigest()
    require(digest == out["design_sha"], "Stale decision file")
    require(src["selected"] == out["selected"] and out["days"] == 699, "Selection changed")
    return src, out


def linear():
    setup, d = design("delivery")
    name = d["selected"]
    require(
        max(setup["screens"], key=setup["screens"].get) == name == "average_ridge", "Linear selection"
    )
    require(len(setup["comparison"]) == 33, "Incomplete development table")
    for k, v in setup["screens"].items():
        x = setup["comparison"][k]
        risk = x["base"]["mark_dd_pct"] - setup["comparison"]["perpetual"]["base"]["mark_dd_pct"]
        close(v, min(x["base"]["excess"], x["adverse"]["excess"]) - 500 * max(0, risk), "Selection rank")
    base = d["summary"]
    check_months(d["monthly"], base)
    close(base["perpetual"]["net"], read("carry")["controls"]["always"]["net"], "Original control")
    for tag, book in base.items():
        ledger(book)
        close(sum(row[tag]["net"] for row in d["sleeves"].values()), book["net"], tag)
        if tag == name:
            continue
        pair = d["comparisons"][tag]
        close(base[name]["return_pct"] - book["return_pct"], pair["excess_pp"], tag)
        close(sum(pair["by_year_pp"].values()), pair["excess_pp"], "Annual gap")
        diffs = [(r["pnl"][name] - r["pnl"][tag]) / 1000 for r in d["monthly"]]
        close(sum(diffs) - max(diffs), pair["ex_top_month_pp"], "Largest month")
    for row in d["vintages"]:
        gap = date.fromisoformat(row["first"]) - date.fromisoformat(row["last_label_end"])
        require(gap.days >= 2 and row["spread_min_gap"] >= 2, "Label overlap")
    for x in d["stress"].values():
        close(x[name]["return_pct"] - x["perpetual"]["return_pct"], x["excess_pp"], "Scenario gap")
        for row in x.values():
            if isinstance(row, dict):
                ledger(row)
    expected = d["stress"]["base"]["excess_pp"] >= 0.50 and d["stress"]["adverse"]["excess_pp"] > 0
    require(expected == d["clears_threshold"], "Criterion")
    audit = read("delivery_checks")
    require(
        audit["audit"]["hourly_pairs"] == 699 * 24 * 2 * (len(base) + 5 * (len(d["stress"]) - 1)),
        "Ledger count",
    )
    require(
        audit["append"]["contract_scores"] == sum(w["spread_scored_n"] for w in d["vintages"]),
        "Append check",
    )
    require(len(audit["origins"]) == 23, "Missing alternate starts")
    for o in audit["origins"]:
        close(o["returns_pct"][name] - o["returns_pct"]["perpetual"], o["excess_pp"], "Alternate start")
    extension = read("delivery_extension")
    for tag, v in extension["strategies"].items():
        ledger(v["full"])
        ledger(v["restart"])
        close(v["full"]["net"], v["last_20_net"] + v["through_nov_open_inventory"], "20-day P&L")
        close(v["full"]["net"] - base[tag]["net"], v["net_vs_nov_close"], "Extension")
    minute = read("delivery_minutes")
    require(
        minute["minute_archives"]
        == len(read("delivery_execution_files")) + len(read("carry_execution_files")),
        "Minutes",
    )
    for case, variants in minute["sensitivity"].items():
        cap = {"ten_pct": 10, "one_pct": 1}.get(case, 5)
        for row in variants.values():
            if row["complete"]:
                ledger(row)
                require(
                    row["peak_share_pct"] <= cap and row["paired_fills"] >= row["parents"],
                    "Participation",
                )
            else:
                require("return_pct" not in row, "Unclosed book")
    print("Verified matched hedge, monthly cash flows, entry dates, extension and execution capacity.")


def inverse():
    spec, out = design("inverse")
    name = out["selected"]
    require(max(spec["rank"], key=spec["rank"].get) == name == "reserve/anchored", "Wallet selection")
    for k, v in spec["rank"].items():
        a = spec["comparison"][k]["base"]
        b = spec["comparison"][k]["joint"]
        close(
            v,
            (a["net"] + b["net"]) / 2
            - 1000 * a["mark_dd_pct"]
            - 0.5 * max(0, *a["by_asset_excess"].values()),
            "Wallet rank",
        )
    require(len(spec["comparison"]) == 24, "Missing development cases")
    check_months(out["monthly"], out["cases"]["base"])
    require(
        out["clears_threshold"]
        == (
            out["cases"]["base"][name]["excess_pp"] >= 0.50
            and out["cases"]["joint"][name]["excess_pp"] > 0
        ),
        "Inverse hurdle",
    )
    for k, row in out["cases"].items():
        for b in row.values():
            if isinstance(b, dict):
                ledger(b)
    for key in ("inverse_controls", "inverse_transfer"):
        d = read(key)
        if key == "inverse_transfer":
            require(set(d["training_assets"]).isdisjoint(d["scored_assets"]), "Target training labels")
        require(len(d["training_assets"]) == 8 and len(d["windows"]) == 23, "Transfer history")
        for a, b in zip(d["windows"], out["windows"], strict=True):
            for t in ("term", "fund"):
                require(
                    a[t]["train_n"] == b[t]["train_n"] and a[t]["latest_label"] == b[t]["latest_label"],
                    "Refit mismatch",
                )
                require(
                    (date.fromisoformat(a["asof"]) - date.fromisoformat(a[t]["latest_label"])).days >= 2,
                    "Window",
                )
        check_months(d["monthly"], d["cases"]["base"]["complete"])
        for label, state in d["cases"].items():
            s = state["complete"]
            require(set(s).isdisjoint(state["incomplete"]), "Failed policy counted")
            for k, b in s.items():
                ledger(b)
                close(b["return_pct"] - s["perpetual"]["return_pct"], b["excess_pp"], "Net difference")
                close(sum(b["by_year_pp"].values()), b["excess_pp"], "Subperiod difference")
                close(sum(b["by_asset_excess"].values()) / 1000, b["excess_pp"], "Asset attribution")
                cap = 1.0 if label == "thin" else 5.0
                require(max(b["peak_spot_pct"], b["peak_futures_pct"]) <= cap, "Volume budget")
                if label == "base" and key == "inverse_controls":
                    require(b == out["cases"]["base"][k], "Control changed")
    print(
        "Verified inverse rolls, funding identities, cross-contract training isolation and sensitivity tables."
    )


def main():
    for k in (
        "delivery_development_files",
        "delivery_evaluation_files",
        "delivery_execution_files",
        "delivery_extension_files",
        "delivery_extension_rates",
        "inverse_development_files",
        "inverse_development_gap",
        "inverse_development_rates",
        "inverse_evaluation_files",
        "inverse_evaluation_rates",
        "inverse_transfer_files",
        "inverse_transfer_rates",
        "inverse_transfer_gap",
    ):
        inputs(k)
    linear()
    inverse()


if __name__ == "__main__":
    main()
