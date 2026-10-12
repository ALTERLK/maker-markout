"""Point-in-time book, flow and derivatives features for a one-second decision grid."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.csv as csv

from acquire import KINDS, key, sha

US = 1_000_000
AGE = 2 * US
DECISION_SECONDS = np.arange(60, 86_390, dtype=np.int64)
PX = 1_000_000
QTY = 100_000_000
LOT_BTC = 0.002
SPECS = {
    "quotes": ("bid_price", "ask_price", "bid_amount", "ask_amount"),
    "trades": ("price", "amount", "side"),
    "derivative_ticker": ("funding_timestamp", "funding_rate", "mark_price", "index_price"),
}


def grid(day: str) -> np.ndarray:
    day0 = (date.fromisoformat(day) - date(1970, 1, 1)).days * 86_400 * US
    return day0 + DECISION_SECONDS * US


def read_day(root: Path, day: str, venue: str, pins, *, symbol="BTCUSDT"):
    """Read only required columns. Side is the aggressor. Never use a trade ID as a feature."""
    feeds = {}
    audit = {}
    for kind in KINDS:
        if symbol not in ("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT"):
            raise ValueError("Unsupported symbol")
        k = key(day, venue, kind).replace("BTCUSDT", symbol)
        path = root / "raw" / k
        digest = sha(path)
        if pins is not None and digest != pins[k]["sha256"]:
            raise ValueError(f"Input hash mismatch for {k}")
        names = ["timestamp", "local_timestamp", *SPECS[kind]]
        types = {n: pa.int64() if n.endswith("timestamp") else pa.float64() for n in names}
        if kind == "trades":
            types["side"] = pa.string()
        table = csv.read_csv(
            path,
            read_options=csv.ReadOptions(block_size=8 << 20, use_threads=False),
            convert_options=csv.ConvertOptions(include_columns=names, column_types=types),
        )
        x = {c: table[c].to_numpy() for c in names if c != "side"}
        if kind == "trades":
            import pyarrow.compute as pc

            x["direction"] = pc.if_else(
                pc.equal(table["side"], "buy"), 1, pc.if_else(pc.equal(table["side"], "sell"), -1, 0)
            ).to_numpy()
        valid = (x["timestamp"] > 0) & (x["local_timestamp"] > 0)
        if kind == "quotes":
            for n in SPECS[kind]:
                valid &= np.isfinite(x[n]) & (x[n] > 0)
            valid &= x["bid_price"] < x["ask_price"]
        elif kind == "trades":
            valid &= np.isfinite(x["price"]) & (x["price"] > 0)
            valid &= np.isfinite(x["amount"]) & (x["amount"] > 0)
            valid &= np.isin(x["direction"], (-1, 1))
        else:
            for n in SPECS[kind]:
                valid &= np.isfinite(x[n])
            valid &= (x["index_price"] > 0) & (x["mark_price"] > 0)
        if not valid.any():
            raise ValueError(f"No usable events for {k}")
        if not valid.all():
            x = {n: col[valid] for n, col in x.items()}
        x["seen"] = np.maximum(x["timestamp"], x["local_timestamp"])
        audit[kind] = {
            "rows": table.num_rows,
            "excluded": int(table.num_rows - valid.sum()),
            "exchange_reversals": int((np.diff(x["timestamp"]) < 0).sum()),
            "receipt_reversals": int((np.diff(x["seen"]) < 0).sum()),
            "negative_lag_rows": int((x["local_timestamp"] < x["timestamp"]).sum()),
            "median_receipt_gap_us": float(np.median(x["local_timestamp"] - x["timestamp"])),
            "sha256": digest,
        }
        feeds[kind] = x
    return feeds, audit


def ordered(feed, clock):
    """Preserve the original message order at tied timestamps."""
    ts = feed[clock]
    if np.all(ts[1:] >= ts[:-1]):
        return feed
    idx = np.argsort(ts, kind="stable")
    return {k: col[idx] for k, col in feed.items()}


def previous(ts, at, age=AGE, *, inclusive=False):
    """Indices are safe to gather even before the first observation. Always apply valid."""
    i = np.searchsorted(ts, at, side="right" if inclusive else "left") - 1
    j = np.maximum(i, 0)
    return j, (i >= 0) & (at - ts[j] <= age)


def delta_sum(ts, values, at, seconds):
    p = np.empty(len(ts) + 1, dtype=np.float64)
    p[0] = 0
    np.cumsum(values, out=p[1:])
    return p[np.searchsorted(ts, at)] - p[np.searchsorted(ts, at - seconds * US)]


def rolling_sum(values, length):
    p = np.r_[0.0, np.cumsum(values)]
    return p[length:] - p[:-length]


def mids_at(q, times):
    i, valid = previous(q["seen"], times)
    return 0.5 * (q["bid_price"][i] + q["ask_price"][i]), valid


def book_flow(q):
    """Signed changes at the best bid and ask, including changes in the best price."""
    db = np.diff(q["bid_price"])
    da = np.diff(q["ask_price"])
    qb, qa = q["bid_amount"], q["ask_amount"]
    move = (db >= 0) * qb[1:] - (db <= 0) * qb[:-1] - (da <= 0) * qa[1:] + (da >= 0) * qa[:-1]
    return np.r_[0.0, move]


def visible_features(feeds, t):
    """All features, including peer data, use seen < decision. No execution fields enter."""
    q, r, d = (ordered(feeds[k], "seen") for k in KINDS)
    i, good = previous(q["seen"], t)
    bid, ask = q["bid_price"][i], q["ask_price"][i]
    bq, aq = q["bid_amount"][i], q["ask_amount"][i]
    mid = (bid + ask) / 2
    x = {
        "spread": 1e4 * (ask - bid) / mid,
        "imbalance": (bq - aq) / (bq + aq),
        "log_depth": np.log1p(bq + aq),
        "age_ms": np.minimum(2_000, (t - q["seen"][i]) / 1_000),
    }
    for name, lag in (("ret250ms", 250_000), ("ret1s", US), ("ret5s", 5 * US), ("ret30s", 30 * US)):
        last, fresh = mids_at(q, t - lag)
        x[name] = np.where(fresh, 1e4 * (mid / last - 1), 0)
    before = np.arange(t[0] - 30 * US, t[0], US, dtype=np.int64)
    trail, ok = mids_at(q, np.r_[before, t])
    ret = np.where(ok[:-1] & ok[1:], np.diff(np.log(trail)) * 1e4, 0)
    x["rv30"] = np.sqrt(np.maximum(rolling_sum(ret**2, 30), 0))
    x["book_flow"] = np.arcsinh(delta_sum(q["seen"], book_flow(q), t, 1) / (bq + aq))
    x["book_events"] = np.log1p(np.searchsorted(q["seen"], t) - np.searchsorted(q["seen"], t - US))
    for seconds in (1, 5, 30):
        vol = np.maximum(0, delta_sum(r["seen"], r["amount"], t, seconds))
        flow = delta_sum(r["seen"], r["amount"] * r["direction"], t, seconds)
        x[f"flow{seconds}"] = np.clip(flow / np.maximum(0.001, vol), -1, 1)
        x[f"size{seconds}"] = np.log1p(vol)
    x["count1"] = np.log1p(np.searchsorted(r["seen"], t) - np.searchsorted(r["seen"], t - US))
    j, fresh = previous(d["seen"], t, 10 * US)
    remaining = d["funding_timestamp"][j] - t
    known = fresh & (remaining >= 0)
    x.update(
        {
            "funding": np.where(known, 1e4 * d["funding_rate"][j], 0),
            "to_funding": np.where(known, remaining / (3_600 * US), 0),
            "mark_gap": np.where(fresh, 1e4 * (mid / d["mark_price"][j] - 1), 0),
            "basis": np.where(fresh, 1e4 * (mid / d["index_price"][j] - 1), 0),
            "funding_known": known.astype(float),
        }
    )
    # Neutral values prevent even a stale peer with no previous tick from leaking a future price.
    return {
        "x": {k: np.where(good, z, 0.0) for k, z in x.items()},
        "limit": np.where(good[:, None], np.column_stack([bid, ask]), 0.0),
        "mid": np.where(good, mid, 0.0),
        "ok": good,
    }


PEER = (
    "imbalance",
    "book_flow",
    "ret250ms",
    "ret1s",
    "ret5s",
    "flow1",
    "size1",
    "rv30",
    "age_ms",
    "funding",
)
SIGNED = {
    "imbalance",
    "book_flow",
    "ret250ms",
    "ret1s",
    "ret5s",
    "ret30s",
    "flow1",
    "flow5",
    "flow30",
    "funding",
    "mark_gap",
    "basis",
    "gap",
}
SIMPLE = ("imbalance", "flow1", "spread", "rv30", "venue", "side")


def combine(own, peer, venue):
    x = dict(own["x"])
    x["venue"] = np.full(len(own["mid"]), float(venue == "bybit"))
    x.update({"peer_" + k: peer["x"][k] for k in PEER})
    x["peer_fresh"] = peer["ok"].astype(float)
    x["gap"] = np.where(
        own["ok"] & peer["ok"], 1e4 * (own["mid"] / np.maximum(peer["mid"], 1.0) - 1), 0.0
    )
    values = np.column_stack(list(x.values())).astype(np.float32)
    if not np.isfinite(values).all():
        raise ValueError("Non-finite model inputs")
    return values, list(x)


def side_features(values, names, flat_rows):
    """Expand just the chosen quote sides. Bid is +1, ask is -1."""
    side = np.where(flat_rows % 2 == 0, 1, -1).astype(np.float32)
    both = np.column_stack([values[flat_rows // 2], side])
    signed = [i for i, key in enumerate(names) if key.removeprefix("peer_") in SIGNED]
    both[:, signed] *= side[:, None]
    return both
