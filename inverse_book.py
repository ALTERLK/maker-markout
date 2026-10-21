"""Coin collateral, matched inverse rolls and conversion of funding receipts."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from carry_book import BOOK, drawdown
from delivery_model import ROLL, WINDOW, choose
from inverse_panel import (
    ASSETS,
    CLOSE,
    FACE,
    MARK,
    PERP,
    SPOT,
    START_MARK,
    VOL,
    VWAP,
    clock,
    multiplier,
)

CAPITAL = BOOK / len(ASSETS)
LOTS = int(CAPITAL * 0.30 / FACE)
SWEEP = 20.0
MIN_OPEN = 5


class Incomplete(RuntimeError):
    """The volume budget was insufficient to exit on time."""


@dataclass(frozen=True)
class Scenario:
    cap: float = 0.05
    lag: int = 1
    fee_scale: float = 1.0
    slip_scale: float = 1.0

    def fee(self, k):
        return (10 if k == SPOT else 5) * self.fee_scale

    def slip(self, k):
        return (2 if k == SPOT else 3 if k == PERP else 7) * self.slip_scale

    def one_way(self, k):
        return self.fee(k) + self.slip(k)


BASE = Scenario()
STRESS = Scenario(lag=2, fee_scale=2, slip_scale=2)


@dataclass
class Account:
    initial: float
    value: np.ndarray
    payments: float = 0.0
    fees: float = 0.0
    slippage: float = 0.0
    volume: float = 0.0
    min_cover: float = 1.0
    spot_trades: int = 0
    changes: int = 0
    clips: int = 0
    dated: float = 0.0
    served: float = 0.0
    peak_futures: float = 0.0
    peak_spot: float = 0.0
    partial_hours: int = 0
    net_coin: float = 0.0

    @property
    def pnl(self):
        return np.diff(self.value[23::24], prepend=self.initial)


def inverse_trade(k, n, ref, spot, costs, unit=FACE):
    """Positive n increases the short. Negative coin flow buys required collateral."""
    face = n * unit
    px = ref * (1 - np.sign(n) * costs.slip(k) * 0.0001)
    coin_fee = abs(face) * costs.fee(k) * 0.0001 / px
    drag = face * (1 / px - 1 / ref)
    return -face / px - coin_fee, coin_fee * spot, drag * spot


def convert(wallet, vwap, cost):
    # A positive wallet surplus is sold for quote currency.
    price = vwap * (1 - np.sign(wallet) * cost.slip(SPOT) * 0.0001)
    fee = abs(wallet) * price * cost.fee(SPOT) * 0.0001
    slip = wallet * (vwap - price)
    return wallet * price - fee, fee, slip


def capacity(tape, cap):
    return int(tape[VOL] * cap + 1e-8)


def request(c, day, old, rule):
    if not isinstance(rule, tuple):
        return choose(c, day, old, rule, BASE.one_way)
    policy, rate, scores = rule
    if policy == "discount":
        return choose(c, day, old, {k: 0.5 * v for k, v in scores.items()}, BASE.one_way)
    if policy not in ("protect", "reserve", "protection_only"):
        raise ValueError("Unknown policy")
    start = old is None or (old and old - day <= ROLL)
    hurdle = 2 * (BASE.one_way(PERP) + BASE.one_way(SPOT))
    if policy == "protection_only" and old and old - day > ROLL:
        return old
    if policy == "reserve":
        # Exit or re-enter only if the absolute 56-day carry case pays for
        # the spot and futures round trip. Once in cash, demand positive carry.
        best = rate * WINDOW + max([0.0] + list(scores.values()))
        if (old is not None and best < -hurdle) or (old is None and best < hurdle):
            return None
    if (start or old == PERP) and rate >= 0:
        return PERP
    return choose(c, day, old, scores, BASE.one_way)


def play(c, days, rules, cost=BASE, capital=CAPITAL):
    if len(days) != len(rules) or len(days) <= ROLL or not np.all(np.diff(days) == 1):
        raise ValueError("Calendar error")
    if not 0 < cost.cap <= 1 or cost.lag not in (1, 2) or min(cost.fee_scale, cost.slip_scale) < 0:
        raise ValueError("Bad cost parameters")
    pos = {}
    target = None
    wallet = 0.0
    cash = capital
    unit = multiplier(c.asset)
    limit = int(capital * 0.30 / unit)
    size = len(days) * 24
    b = Account(capital, np.zeros(size))
    s = c.legs[SPOT].data
    p = c.legs[PERP].data
    exit_hour = 24 * (int(days[-1]) + 1 - ROLL) + cost.lag
    first = int(days[0]) * 24
    for i, day in enumerate(days):
        day = int(day)
        if day * 24 + cost.lag >= exit_hour:
            instruction = None
        elif target is not None and pos.get(target, 0) < limit and (not target or target - day > ROLL):
            instruction = target
        else:
            instruction = request(c, day, target, rules[i])
        for j in range(24):
            h = day * 24 + j
            if j == cost.lag:
                b.changes += int(
                    target != instruction and target is not None and instruction is not None
                )
                target = instruction
            if any(k > 0 and h >= k * 24 + 8 for k in pos):
                raise Incomplete(f"Missed pre-delivery exit for {c.asset} on {clock(day)}")
            amount = pos.get(PERP, 0) * unit * c.rates[h] / p[h, START_MARK]
            wallet += amount
            b.payments += amount * s[h, CLOSE]
            stock = s[h, VWAP]
            before = s[h - 1, CLOSE]
            outstanding = limit if target is not None else 0
            want = outstanding - pos.get(target, 0)
            old = [k for k in pos if k != target]
            if s[h, VOL] and (old or want):
                remaining = {
                    k: capacity(c.legs[k].row(h), cost.cap)
                    for k in set(pos) | ({target} if target is not None else set())
                }
                # Limit potential coin purchases as well as futures turnover.
                budget = max(0.0, s[h, VOL] * cost.cap - abs(wallet))

                def allocate(k, n):
                    nonlocal wallet, budget
                    r = c.legs[k].row(h)
                    move, fee, drag = inverse_trade(k, n, r[VWAP], stock, cost, unit)
                    wallet += move
                    budget -= abs(move)
                    b.fees += fee
                    b.slippage += drag
                    b.volume += abs(n) * unit
                    b.clips += 1
                    pos[k] = pos.get(k, 0) + n
                    if not pos[k]:
                        del pos[k]
                    remaining[k] -= abs(n)
                    b.peak_futures = max(b.peak_futures, (capacity(r, cost.cap) - remaining[k]) / r[VOL])

                for k in sorted(old):
                    lots = min(pos[k], remaining[k])
                    if target is not None:
                        lots = min(lots, remaining[target])
                    if not lots:
                        continue
                    per_lot = 1.01 * unit / c.legs[k].row(h)[VWAP]
                    if target is not None:
                        per_lot += 1.01 * unit / c.legs[target].row(h)[VWAP]
                    lots = min(lots, int(budget / per_lot))
                    if lots:
                        allocate(k, -lots)
                        if target is not None:
                            allocate(target, lots)
                extra = outstanding - sum(pos.values())
                if target is not None and extra and remaining[target]:
                    lots = min(
                        extra,
                        remaining[target],
                        int(budget * c.legs[target].row(h)[VWAP] / (1.01 * unit)),
                    )
                    # Do not open a tiny partial short whose paired spot buy
                    # could fall under the wallet conversion minimum.
                    if lots > 0 and (pos or lots >= MIN_OPEN):
                        allocate(target, lots)
            if any(v <= 0 for v in pos.values()) or sum(pos.values()) > limit:
                raise ArithmeticError("Exposure outside limit")
            if pos.get(target, 0) != outstanding or (target is None and pos):
                b.partial_hours += 1
            if wallet and (abs(wallet) * before >= SWEEP or not pos) and s[h, VOL]:
                trade = np.sign(wallet) * min(abs(wallet), s[h, VOL] * cost.cap)
                adj, fee, drag = convert(trade, stock, cost)
                b.spot_trades += 1
                b.fees += fee
                b.slippage += drag
                b.peak_spot = max(b.peak_spot, abs(trade) / s[h, VOL])
                b.volume += abs(trade * stock)
                cash += adj
                wallet -= trade
            # The marked coin balance includes the inverse short's unrealised P&L.
            base = sum(q * unit / c.legs[k].row(h)[MARK] for k, q in pos.items())
            if pos:
                b.min_cover = min(b.min_cover, (wallet + base) / base)
            b.net_coin = max(b.net_coin, abs(wallet) * s[h, CLOSE])
            b.dated += (sum(pos.values()) - pos.get(PERP, 0)) / limit
            b.served += sum(pos.values()) / limit
            b.value[h - first] = cash + (base + wallet) * s[h, CLOSE]
            if b.min_cover < 0.1 or cash < 0 or not np.isfinite(b.value[h - first]):
                raise ArithmeticError(
                    f"Collateral constraint on {clock(day)} {j} for {c.asset}, cover {b.min_cover}, quote {cash}, wallet {wallet}, base {base}, pos {pos}"
                )
    if pos or abs(wallet) > 1e-9:
        raise Incomplete(f"Open inventory at deadline for {c.asset}")
    if max(b.peak_futures, b.peak_spot) > cost.cap + 1e-8:
        raise ArithmeticError("Excess participation")
    return b


def aggregate(accounts):
    result = Account(sum(b.initial for b in accounts), sum(b.value for b in accounts))
    result.min_cover = min(b.min_cover for b in accounts)
    for col in ("peak_spot", "peak_futures", "net_coin"):
        setattr(result, col, max(getattr(b, col) for b in accounts))
    for col in (
        "fees",
        "slippage",
        "payments",
        "volume",
        "changes",
        "clips",
        "spot_trades",
        "partial_hours",
    ):
        setattr(result, col, sum(getattr(b, col) for b in accounts))
    for col in ("dated", "served"):
        setattr(result, col, float(np.mean([getattr(b, col) for b in accounts])))
    return result


def describe(b):
    def rnd(x):
        return round(float(x), 6)

    net = b.value[-1] - b.initial
    return dict(
        capital=b.initial,
        net=rnd(net),
        return_pct=rnd(100 * net / b.initial),
        mark_dd_pct=rnd(drawdown(b.value, b.initial)),
        dated_pct=rnd(100 * b.dated / len(b.value)),
        deployed_pct=rnd(100 * b.served / len(b.value)),
        peak_futures_pct=rnd(100 * b.peak_futures),
        peak_spot_pct=rnd(100 * b.peak_spot),
        basis_and_fx=rnd(net - b.payments + b.fees + b.slippage),
        **{
            k: rnd(getattr(b, k))
            for k in ("payments", "fees", "slippage", "volume", "min_cover", "net_coin")
        },
        **{k: int(getattr(b, k)) for k in ("changes", "clips", "spot_trades", "partial_hours")},
    )


def simulate(panel, f, method, cost=BASE):
    sleeves = []
    for i, c in enumerate(panel):
        if "/" in method:
            policy, model = method.split("/")
            choices = [
                (policy, rate, scores)
                for rate, scores in zip(f.funding[model][i], f.actions[model][i], strict=True)
            ]
        else:
            choices = f.actions[method][i] if method in f.actions else [method] * len(f.days)
        sleeves.append(play(c, f.days, choices, cost, BOOK / len(panel)))
    return aggregate(sleeves), sleeves
