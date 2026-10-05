"""Normalise public BTCUSDT feeds and retain a bounded, in-memory feature window."""

from __future__ import annotations

import json
import time
from collections import Counter, deque
from threading import Lock

import numpy as np
import websocket

from acquire import KINDS, VENUES
from features import SPECS, US, combine, side_features, visible_features

CHANNELS = {
    "binance_book": "wss://fstream.binance.com/public/stream?streams=btcusdt@depth5@100ms",
    "binance_market": "wss://fstream.binance.com/market/stream?streams=btcusdt@aggTrade/btcusdt@markPrice@1s",
    "bybit": "wss://stream.bybit.com/v5/public/linear",
}
TOPICS = ["orderbook.1.BTCUSDT", "publicTrade.BTCUSDT", "tickers.BTCUSDT"]
FIELDS = {**SPECS, "trades": ("price", "amount", "direction")}
MAX_AGE = {"quotes": 2, "trades": 30, "derivative_ticker": 10}
TICKER = ("nextFundingTime", "fundingRate", "markPrice", "indexPrice")
HISTORY = 65


def quote(ts, row):
    bid, bq = map(float, row["b"][0])
    ask, aq = map(float, row["a"][0])
    if not (0 < bid < ask and bq > 0 and aq > 0):
        raise ValueError("Crossed or empty book")
    return "quotes", ts, bid, ask, bq, aq


def parse(channel, msg, ticker):
    """Yield (kind, exchange ms, fields...). Bybit ticker updates are incremental."""
    if channel == "bybit":
        if msg.get("success") is False:
            raise ValueError("Subscription rejected")
        topic = msg.get("topic")
        if topic == TOPICS[0]:
            yield quote(msg.get("cts", msg["ts"]), msg["data"])
        elif topic == TOPICS[1]:
            for row in msg["data"]:
                yield (
                    "trades",
                    row["T"],
                    float(row["p"]),
                    float(row["v"]),
                    {"Buy": 1, "Sell": -1}[row["S"]],
                )
        elif topic == TOPICS[2]:
            if msg["type"] == "snapshot":
                ticker.clear()
            ticker.update(msg["data"])
            if all(ticker.get(name) for name in TICKER):
                t, r, p, i = (ticker[k] for k in TICKER)
                yield "derivative_ticker", msg["ts"], 1_000 * int(t), float(r), float(p), float(i)
        return
    row = msg["data"]
    if channel == "binance_book":
        yield quote(row["T"], row)
    elif row["e"] == "aggTrade":
        yield "trades", row["T"], float(row["p"]), float(row["q"]), -1 if row["m"] else 1
    elif row["e"] == "markPriceUpdate":
        # E is the publication time. T is the next funding event.
        yield (
            "derivative_ticker",
            row["E"],
            1_000 * int(row["T"]),
            float(row["r"]),
            float(row["p"]),
            float(row["i"]),
        )


def now():
    return time.time_ns() // 1_000


class Hold(Exception):
    """No decision if any feed fails a readiness check."""


class Window:
    def __init__(self):
        self.lock = Lock()
        self.tapes = {(v, k): deque(maxlen=200_000) for v in VENUES for k in KINDS}
        self.online = {}
        self.events = Counter()
        self.failures = Counter()

    def reset(self, channel, reason):
        with self.lock:
            self.online.pop(channel, None)
            self.failures[(channel, reason)] += 1
            for (v, k), tape in self.tapes.items():
                source = (
                    "bybit" if v == "bybit" else ("binance_book" if k == "quotes" else "binance_market")
                )
                if source == channel:
                    tape.clear()

    def push(self, channel, rows, received):
        venue = "bybit" if channel == "bybit" else "binance-futures"
        with self.lock:
            for kind, ts, *values in rows:
                q = self.tapes[venue, kind]
                while q and q[0][0] < received - HISTORY * US:
                    q.popleft()
                if len(q) == q.maxlen:
                    raise OverflowError("Stream buffer full")
                q.append((received, int(ts) * 1000, *values))
                self.events[f"{venue}/{kind}"] += 1
                self.online.setdefault(channel, received)

    def snapshot(self, cutoff):
        with self.lock:
            if set(self.online) != set(CHANNELS):
                raise Hold("disconnected")
            if max(self.online.values()) > cutoff - 60 * US:
                raise Hold("warming_up")
            blocks = {k: list(tape) for k, tape in self.tapes.items()}
        result = {}
        for venue in VENUES:
            feeds = {}
            for kind in KINDS:
                rows = blocks[venue, kind]
                if not rows:
                    raise Hold("missing_" + kind)
                received, exchange, *values = np.asarray(rows, dtype=np.float64).T
                seen = np.maximum(received, exchange).astype(np.int64)
                mask = seen < cutoff
                if not mask.any() or np.max(seen[mask]) < cutoff - MAX_AGE[kind] * US:
                    raise Hold("stale_" + kind)
                feeds[kind] = {k: x[mask] for k, x in zip(FIELDS[kind], values, strict=True)}
                feeds[kind]["seen"] = seen[mask]
            result[venue] = visible_features(feeds, np.array([cutoff], dtype=np.int64))
        return result

    def features(self, cutoff, expected):
        states = self.snapshot(cutoff)
        sides = []
        for v, other in zip(VENUES, reversed(VENUES)):
            x, names = combine(states[v], states[other], v)
            if names + ["side"] != expected:
                raise ValueError("Model feature order mismatch")
            sides.append(side_features(x, names, np.arange(2)))
        return np.vstack(sides)


def listen(channel, window, stop):
    """Subscribe only to public data. Drop stale state and warm up again after reconnect."""
    while not stop.is_set():
        ws, ticker = None, {}
        try:
            ws = websocket.create_connection(CHANNELS[channel], timeout=10, suppress_origin=True)
            if channel == "bybit":
                ws.send(json.dumps({"op": "subscribe", "args": TOPICS}))
            ping = time.monotonic()
            while not stop.is_set():
                raw = ws.recv()
                received = now()
                rows = list(parse(channel, json.loads(raw), ticker))
                window.push(channel, rows, received)
                if channel == "bybit" and time.monotonic() - ping > 15:
                    ws.send('{"op":"ping"}')
                    ping = time.monotonic()
        except (
            websocket.WebSocketException,
            OSError,
            ValueError,
            KeyError,
            IndexError,
            OverflowError,
            TypeError,
        ) as exc:
            if not stop.is_set():
                window.reset(channel, type(exc).__name__)
                stop.wait(2)
        finally:
            if ws is not None:
                ws.close(timeout=1)
