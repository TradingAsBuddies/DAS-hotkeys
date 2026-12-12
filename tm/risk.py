"""ASET: the risk unit for one ticket. Stop = mult × ATR at the trigger bar (I-16); shares =
floor(R ÷ stop), capped by buying power. No ATR, no entry (constitution §1.4). R comes from
the caller's config, never a literal here."""
from __future__ import annotations

import math
from dataclasses import dataclass


class RiskError(ValueError):
    pass


@dataclass(frozen=True)
class Bar:
    t: str  # "HH:MM" start of bar, exchange time
    o: float
    h: float
    l: float
    c: float
    v: float


def _mins(t: str) -> int:
    h, m = t.split(":")[:2]
    return int(h) * 60 + int(m)


def aggregate(bars: list[Bar], n: int) -> list[Bar]:
    """1-minute → n-minute, buckets aligned to the clock (09:45, 09:50 …)."""
    out: dict[int, list[Bar]] = {}
    for b in sorted(bars, key=lambda b: b.t):
        out.setdefault(_mins(b.t) // n * n, []).append(b)
    res = []
    for k in sorted(out):
        g = out[k]
        res.append(Bar(f"{k // 60:02d}:{k % 60:02d}", g[0].o, max(x.h for x in g), min(x.l for x in g), g[-1].c, sum(x.v for x in g)))
    return res


def atr(bars: list[Bar], length: int) -> float | None:
    if len(bars) < length:
        return None
    trs = []
    for i, b in enumerate(bars):
        pc = bars[i - 1].c if i else None
        trs.append(b.h - b.l if pc is None else max(b.h - b.l, abs(b.h - pc), abs(b.l - pc)))
    return sum(trs[-length:]) / length


@dataclass(frozen=True)
class Aset:
    atr: float
    stop_dist: float
    shares: int
    risk_r: float
    notional: float
    capped_by: str | None = None


def aset(atr_value: float | None, mult: float, r_dollars: float, min_shares: int, price: float,
         buying_power: float) -> Aset:
    if r_dollars is None or r_dollars <= 0:
        raise RiskError("R must be positive and come from config")
    if atr_value is None or atr_value <= 0:
        raise RiskError("no ATR, no entry")
    stop = round(mult * atr_value, 4)
    shares = math.floor(r_dollars / stop)
    capped = None
    if price > 0 and shares * price > buying_power:
        shares, capped = math.floor(buying_power / price), "buying_power"
    if shares < min_shares:
        raise RiskError(f"{shares} shares < minimum {min_shares}: 1R cannot express this stop")
    return Aset(atr_value, stop, shares, shares * stop / r_dollars, round(shares * price, 2), capped)
