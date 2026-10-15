"""Reconcile the published carry and cross-instrument summaries offline."""

from __future__ import annotations

import json
import math
import re
from datetime import date, timedelta

from acquire import DAYS, ROOT, files
from archives import DEV, END, LOCK_DATE, START, TEST, manifest

E = ROOT / "evidence"


def require(value, what):
    if not value:
        raise ValueError(what)


def near(x, y, note, tol=0.00003):
    require(math.isclose(x, y, abs_tol=tol, rel_tol=1e-10), f"{note} {x} vs {y}")


def read(name):
    return json.loads((E / f"{name}.json").read_text(encoding="utf8"))


def fingerprints(data):
    for k, v in data.items():
        require(
            set(v) == {"bytes", "sha256"}
            and v["bytes"] > 0
            and re.fullmatch("[0-9a-f]{64}", v["sha256"]),
            f"Bad fingerprint {k}",
        )


def matched(v):
    near(v["net"], v["funding"] + v["basis"] - v["fees"] - v["slip"], "Carry net")
    near(v["return_pct"], 100 * v["net"] / v["capital"], "Capital denominator")
    require(v["opens"] == v["closes"], "Open inventory")
    require(
        all(v[k] >= 0 for k in ("volume", "fees", "slip", "proxies", "nocross", "resizes")),
        "Negative cost",
    )
    require(100 >= v["hourly_dd_pct"] >= v["daily_dd_pct"] >= 0, "Drawdowns")
    require(v["min_margin_ratio"] is None or v["min_margin_ratio"] >= 0.1, "Collateral guard")


def chronology(spec, start, stop):
    require(spec["period"] == [str(start), str(stop - timedelta(days=1))], "Calendar mismatch")
    prev = start
    for fold in spec["windows"]:
        first, last, ready = map(
            date.fromisoformat, (fold["first"], fold["last"], fold["last_label_end"])
        )
        require(prev == first and first.day == 1 and ready + timedelta(days=2) <= first, "Refit leakage")
        prev = last + timedelta(days=1)
        require(fold["scored_n"] == 2 * (prev - first).days, "Missing predictions")
        require(900 <= fold["train_n"] <= 2 * ((first - START).days - 28), "Training count")
    require(prev == stop, "Incomplete period")


def carry():
    for label in (DEV, TEST):
        fingerprints(manifest(label))
    spec = read("carry_design")
    data = read("carry")
    chronology(spec, date(2023, 1, 1), LOCK_DATE)
    chronology(data, LOCK_DATE, END)
    pool = []
    for r in spec["leaderboard"]:
        m = r["metrics"]
        matched(m)
        near(r["objective"], m["return_pct"] - 0.5 * m["hourly_dd_pct"], "Design score")
        if r["model"] in {"trees", "boost", "ridge"}:
            pool.append(r)
    require(len(pool) == 9, "Incomplete design grid")
    winner = max(pool, key=lambda r: r["objective"])
    require(
        data["selected"] == spec["selected"] == {k: winner[k] for k in ("entry", "exit", "model")},
        "Rule drift",
    )
    require(len(data["monthly"]) == len(data["windows"]) == 23, "Missing months")
    require(
        sum(m["days"] for m in data["monthly"]) == data["days"] == (END - LOCK_DATE).days, "Test days"
    )
    b = data["aggregate"]
    require(b["capital"] == 100000.0, "Capital drift")
    for v in [b, *data["sleeves"].values(), *data["controls"].values()]:
        matched(v)
    for k in ("net", "funding", "basis", "fees", "slip", "volume"):
        near(b[k], sum(v[k] for v in data["sleeves"].values()), f"Sleeves {k}")
        near(b[k], sum(v[k] for v in data["monthly"]), f"Monthly {k}")
    for k, v in data["controls"].items():
        near(v["net"], sum(m[k] for m in data["monthly"]), f"Control {k}")
    require(data["stress"]["base"] == dict(ml=b, always=data["controls"]["always"]), "Changed base")
    for k, c in data["stress"].items():
        slip = {"both_legs_5bp": 5, "both_legs_10bp": 10, "joint": 5}.get(k, 2)
        for v in c.values():
            matched(v)
            near(v["slip"], v["volume"] * slip / 1e4, "Slippage rate")
    for row, window in zip(data["monthly"], data["windows"], strict=True):
        require(
            row["month"] == window["first"][:7] and row["days"] * 2 == window["scored_n"],
            "Month boundary",
        )
        near(row["net"], row["funding"] + row["basis"] - row["fees"] - row["slip"], "Monthly identity")
    print(f"Carry reconciled over {data['days']} days and {len(data['stress'])} cost scenarios.")


def quotes():
    from acquire import KINDS

    original = sum(row[k]["rows"] for row in read("coverage") for k in KINDS)
    transfers = sum(read("wide_" + sym)["source_rows"] for sym in ("eth", "sol", "xrp"))
    require(original == 294_368_067 and original + transfers == 812_942_389, "Source row totals")
    pins = read("transfer_files")
    fingerprints(pins)
    expected = {k.replace("BTCUSDT", "ETHUSDT") for k in files(DAYS[12:])}
    require(set(pins) == expected, "ETH source grid")
    for sym in ("btc", "eth", "sol", "xrp"):
        extra = sym in ("sol", "xrp")
        if extra:
            extra_files = read(f"transfer_{sym}_files")
            fingerprints(extra_files)
            require(
                set(extra_files)
                == {k.replace("BTCUSDT", sym.upper() + "USDT") for k in files(DAYS[12:])},
                "Source grid",
            )
        r = read("wide_" + sym)
        require(r["symbol"] == sym.upper() + "USDT" and r["dates"] == list(DAYS[12:]), "Transfer dates")
        require(sum(map(sum, r["counts"])) == r["source_rows"], "Row count")
        require(len(r["refits"]) == 6, "Missing vintage")
        for i, fold in enumerate(r["refits"]):
            j = 12 + i * 4
            require(fold["last_train"] == DAYS[j - 1] < fold["first"] == DAYS[j], "Future BTC included")
            require(fold["last"] == DAYS[j + 3] and fold["training_examples"] > 0, "Transfer block")
        require(
            len(r["results"]) == (8 if extra else 18)
            and r["primary"] == ("24_100_positive" if extra else "12_100_positive"),
            "Setting change",
        )
        for group in r["results"].values():
            for setting, drag, slip in (("summary", 0.5, 1.0), ("high_cost", 1.0, 3.0)):
                x = group[setting]
                maker, taker = x["maker_value"], x["taker_value"]
                near(x["fees"], (2 * maker + 5 * taker) / 1e4, "Quote fee")
                near(
                    x["slip_and_drag"],
                    (drag * maker + slip * taker) / 1e4 + x["stale_cost"],
                    "Exit costs",
                )
                near(x["net"], x["gross"] - x["fees"] - x["slip_and_drag"], "Net on quotes")
                if x["entry_value"]:
                    near(x["bp_per_entry"], x["net"] / x["entry_value"] * 1e4, "Quote denominator")
                else:
                    require(x["bp_per_entry"] is None and x["round_trips"] == 0, "Empty policy")
            require(group["high_cost"]["net"] <= group["summary"]["net"], "Stress increases profit")
        chosen = r["results"][r["primary"]]
        require([z["day"] for z in r["daily"]] == r["dates"], "Date aggregation")
        for field in ("net", "fees", "slip_and_drag", "round_trips", "gross", "entry_value"):
            near(sum(z[field] for z in r["daily"]), chosen["summary"][field], f"Daily {field}")
        require(chosen["active_dates"] == sum(z["round_trips"] > 0 for z in r["daily"]), "Active dates")
        require(chosen["positive_dates"] == sum(z["net"] > 0 for z in r["daily"]), "Positive dates")
    print("Reconciled the four quote ledgers and all 52 reported settings.")


def minute_sensitivity():
    from archives import MINUTE

    fingerprints(manifest(MINUTE))
    single = read("minute_stress")
    multi = read("slicing")
    ref = read("carry")
    for name, bench in (("ml", ref["aggregate"]), ("always", ref["controls"]["always"])):
        require(
            set(single[name]) == {"hour_open", "vwap", "late_spot", "late_perp", "worst_print"},
            "Minute settings",
        )
        require(set(multi[name]) == {"vwap", "worst_print"}, "Slice settings")
        for key in ("funding", "basis", "net", "fees", "slip"):
            near(single[name]["hour_open"][key], bench[key], f"Minute reference {key}")
        trades = bench["opens"] + bench["resizes"] + bench["closes"]
        for g, count in ((single[name], trades), (multi[name], 5 * trades)):
            for row in g.values():
                require(row["pairs"] == count, "Order schedule changed")
                near(row["funding"], bench["funding"], "Settlement change")
                near(
                    row["net"],
                    row["basis"] + row["funding"] - row["fees"] - row["slip"],
                    "Minute cost identity",
                )
                near(row["net"] / 1000, row["return_pct"], "Reference capital")
                for v in row["volume_share_pct"].values():
                    require(0 <= v["median"] <= v["p95"] <= v["max"], "Volume quantiles")
    print("Checked minute references, staggered legs and matched child orders.")


def follow_up():
    from replication import from_evidence

    observed = from_evidence()
    require(observed == read("replication"), "Paired replication summary drifted")
    for sym, val in zip(("sol", "xrp"), observed["net_bp"], strict=True):
        d = read("wide_" + sym)
        near(val, d["results"][d["primary"]]["summary"]["bp_per_entry"], "Primary estimate")
    print("Rebuilt the equally weighted estimates and paired date interval.")


def main():
    carry()
    minute_sensitivity()
    quotes()
    follow_up()


if __name__ == "__main__":
    main()
