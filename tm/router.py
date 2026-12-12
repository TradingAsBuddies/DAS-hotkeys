"""Socket line → engine events. Pure: no socket, so it is unit-tested."""
from __future__ import annotations

from .das_io import Correlator, parse_order, parse_trade
from .engine import Fill, OrderUpdate, OtherQuote, Quote
from .risk import Bar


def parse_bar(line: str) -> Bar | None:
    """$Bar SYM YYYY/MM/DD-HH:MM H L O C V (note the order: H L O C)."""
    p = line.split()
    if len(p) < 8 or p[0] != "$Bar" or "-" not in p[2]:
        return None
    try:
        return Bar(p[2].split("-")[1][:5], float(p[5]), float(p[3]), float(p[4]), float(p[6]), float(p[7]))
    except ValueError:
        return None


def _quote_fields(p: list[str]) -> dict[str, str]:
    return {k: v for k, _, v in (tok.partition(":") for tok in p[2:]) if v}


class Router:
    def __init__(self, symbol: str, others: set[str], corr: Correlator, account: str | None = None):
        self.symbol, self.others, self.corr, self.account = symbol, others, corr, account
        self._seen_trades: set[str] = set()

    def route(self, line: str) -> list:
        if line.startswith("$Quote"):
            p = line.split()
            if len(p) < 3:
                return []
            f = _quote_fields(p)
            try:
                if p[1] == self.symbol and {"A", "B", "L", "T"} <= f.keys():
                    return [Quote(float(f["B"]), float(f["A"]), float(f["L"]), f["T"])]
                if p[1] in self.others and "L" in f:
                    return [OtherQuote(p[1], float(f["L"]))]
            except ValueError:
                return []
            return []
        if line.startswith(("%ORDER", "%IORDER")):
            o = parse_order(line)
            if o is None or o.symbol != self.symbol or (self.account and o.account != self.account):
                return []
            tag = self.corr.match(o)
            return [OrderUpdate(tag, o.status, o.leaves)] if tag else []
        if line.startswith(("%TRADE", "%ITRADE")):
            t = parse_trade(line)
            if t is None or t.symbol != self.symbol or t.trade_id in self._seen_trades:
                return []
            tag = self.corr.tag_of(t.order_id)
            if not tag:
                return []
            self._seen_trades.add(t.trade_id)
            return [Fill(tag, t.qty, t.price)]
        return []
