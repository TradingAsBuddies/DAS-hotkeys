"""Config (R from the PREFERENCES table, never a literal) and the socket-line router."""
import pytest

from tm.config import ConfigError, r_from_preferences
from tm.engine import Fill, OrderUpdate, OtherQuote, Quote
from tm.das_io import Correlator
from tm.router import Router, parse_bar

PREFS = """
| Account | 1R (`R_VALUE`) | `DAILY_MAX_R` (−3R) | `PER_SYMBOL_MAX_R` (1R) | Basis | Effective |
|---|---|---|---|---|---|
| **LIVE (LIVE0001)** | **$20** | −$60 | $20 | example value | (unchanged) |
| **SIM (TR4425)** | **$75** | −$225 | $75 | operator-set | **2026-07-24** |
"""


def test_r_values_come_from_the_preferences_table() -> None:
    assert r_from_preferences(PREFS) == {"LIVE": 20.0, "SIM": 75.0}


def test_missing_r_table_is_a_hard_failure() -> None:
    with pytest.raises(ConfigError):
        r_from_preferences("nothing here")


def test_parse_bar_line() -> None:
    b = parse_bar("$Bar NVDA 2026/11/17-09:31 158.6 158.2 158.3 158.5 120000")
    assert (b.t, b.h, b.l, b.o, b.c, b.v) == ("09:31", 158.6, 158.2, 158.3, 158.5, 120000.0)
    assert parse_bar("$Bar NVDA junk") is None


def test_router_quotes_orders_and_fills() -> None:
    c = Correlator()
    c.expect("entry", token="101", symbol="NVDA", side="B", qty=30, price=158.60)
    r = Router("NVDA", {"SPY"}, c)
    q = r.route("$Quote NVDA A:158.45 Asz:3 B:158.40 Bsz:2 V:100 L:158.42 Hi:158.9 Lo:157.1 op:157.5 ycl:156.14 VWAP:157.9 T:09:50:01")
    assert q == [Quote(158.40, 158.45, 158.42, "09:50:01")]
    assert r.route("$Quote SPY A:740.1 B:740.0 L:740.05 T:09:50:01") == [OtherQuote("SPY", 740.05)]
    o = r.route("%ORDER 59029 101 NVDA B L 30 0 0 158.60 REB25 Executed 09:50:02 0 TR4425 CLR0001")
    assert o == [OrderUpdate("entry", "Executed", 0)]
    f = r.route("%TRADE 85003 NVDA B 30 158.55 REB25 09:50:02 59029")
    assert f == [Fill("entry", 30, 158.55)]


def test_router_drops_duplicate_trades_and_foreign_orders() -> None:
    c = Correlator()
    c.expect("entry", token="101", symbol="NVDA", side="B", qty=30, price=158.60)
    r = Router("NVDA", set(), c)
    r.route("%ORDER 59029 101 NVDA B L 30 0 0 158.60 REB25 Executed 09:50:02 0 TR4425 CLR0001")
    line = "%TRADE 85003 NVDA B 30 158.55 REB25 09:50:02 59029"
    assert r.route(line) and r.route(line) == []          # DAS can resend; count a fill once
    assert r.route("%ORDER 1 999 AMD B L 5 5 0 500.0 SMAT Accepted 10:00:00 0 TR4425 CB") == []


def test_router_refuses_foreign_account_lines() -> None:
    c = Correlator()
    c.expect("entry", token="101", symbol="NVDA", side="B", qty=30, price=158.60)
    r = Router("NVDA", set(), c, account="TR4425")
    assert r.route("%ORDER 59029 101 NVDA B L 30 0 0 158.60 REB25 Executed 09:50:02 0 LIVE0001 CB") == []
