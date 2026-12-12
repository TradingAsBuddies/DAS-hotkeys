"""CMD API strings and status-line parsing for the trade manager.

Syntax from DAS's own sample client (docs/CMDAPI_PYTHON.zip) and the repo's order tools:
  NEWORDER <token> <B|S|SS> <SYM> <ROUTE> <qty> <price|MKT|STOPMKT px> [TIF]
  CANCEL <orderId> · REPLACE <orderId> <qty> STOPMKT <px>
Status layouts (das_session_capture.py, das_flat_check.py):
  %ORDER id token symb b/s type… qty lvqty cxlqty price route status time origoid account trader
  %TRADE id symb b/s qty price route time orderId   (%ITRADE inserts the account at field 1)
  %POS symb type qty avgcost …   (type 3 = short)
UNVERIFIED until the SIM order test: whether DAS echoes our token in %ORDER field 2
(das_flat_check.py says yes, das_scheduled_order.py says no), so correlation falls back to
symbol/side/qty/price.
"""
from __future__ import annotations

from dataclasses import dataclass

TIF = "DAY+"


def _px(p: float) -> str:
    return f"{p:.2f}"


def new_order(token: int, side: str, sym: str, route: str, qty: int, price: float, tif: str = TIF) -> str:
    return f"NEWORDER {token} {side} {sym} {route} {qty} {_px(price)} {tif}"


def stop_order(token: int, side: str, sym: str, route: str, qty: int, stop: float, tif: str = TIF) -> str:
    return f"NEWORDER {token} {side} {sym} {route} {qty} STOPMKT {_px(stop)} {tif}"


def cancel(order_id: str) -> str:
    return f"CANCEL {order_id}"


def replace_stop(order_id: str, qty: int, stop: float) -> str:
    return f"REPLACE {order_id} {qty} STOPMKT {_px(stop)}"


def replace_limit(order_id: str, qty: int, price: float) -> str:
    return f"REPLACE {order_id} {qty} {_px(price)}"


@dataclass(frozen=True)
class OrderLine:
    order_id: str
    token: str
    symbol: str
    side: str
    qty: int
    leaves: int
    canceled: int
    price: float
    route: str
    status: str
    time: str
    account: str


@dataclass(frozen=True)
class TradeLine:
    trade_id: str
    symbol: str
    side: str
    qty: int
    price: float
    route: str
    time: str
    order_id: str


def parse_order(line: str) -> OrderLine | None:
    f = line.split()
    if not f or f[0] not in ("%ORDER", "%IORDER") or len(f) < 12:
        return None
    q = 5
    while q < len(f) and not f[q].isdigit():
        q += 1
    if q + 6 >= len(f):
        return None
    try:
        return OrderLine(f[1], f[2], f[3], f[4], int(f[q]), int(f[q + 1]), int(f[q + 2]), float(f[q + 3]),
                         f[q + 4], f[q + 5], f[q + 6], f[q + 8] if len(f) > q + 8 else "?")
    except ValueError:
        return None


def parse_trade(line: str) -> TradeLine | None:
    f = line.split()
    if not f or f[0] not in ("%TRADE", "%ITRADE"):
        return None
    o = 1 if f[0] == "%ITRADE" else 0
    if len(f) < 9 + o:
        return None
    try:
        return TradeLine(f[1 + o], f[2 + o], f[3 + o], int(f[4 + o]), float(f[5 + o]), f[6 + o], f[7 + o], f[8 + o])
    except ValueError:
        return None


def parse_pos(line: str) -> tuple[str, int, float] | None:
    f = line.split()
    if not f or f[0] not in ("%POS", "%IPOS"):
        return None
    o = 1 if f[0] == "%IPOS" else 0
    if len(f) < 5 + o:
        return None
    try:
        q = int(float(f[3 + o]))
        return f[1 + o], (-q if f[2 + o] == "3" else q), float(f[4 + o])
    except ValueError:
        return None


class Correlator:
    """Binds DAS order ids to the engine's tags (entry, stop, target1 …, flatten)."""

    def __init__(self) -> None:
        self._expect: dict[str, dict] = {}
        self._by_id: dict[str, str] = {}

    def expect(self, tag: str, token: str, symbol: str, side: str, qty: int, price: float) -> None:
        self._expect[tag] = dict(token=str(token), symbol=symbol, side=side, qty=qty, price=price)

    def match(self, o: OrderLine | None) -> str | None:
        if o is None:
            return None
        if o.order_id in self._by_id:
            return self._by_id[o.order_id]
        bound = set(self._by_id.values())
        for tag, e in self._expect.items():
            if tag not in bound and o.token == e["token"]:
                self._by_id[o.order_id] = tag
                return tag
        for tag, e in self._expect.items():
            if tag in bound:
                continue
            if (o.symbol, o.side, o.qty) == (e["symbol"], e["side"], e["qty"]) and abs(o.price - e["price"]) < 0.005:
                self._by_id[o.order_id] = tag
                return tag
        return None

    def tag_of(self, order_id: str) -> str | None:
        return self._by_id.get(order_id)

    def order_id(self, tag: str) -> str | None:
        for oid, t in self._by_id.items():
            if t == tag:
                return oid
        return None
