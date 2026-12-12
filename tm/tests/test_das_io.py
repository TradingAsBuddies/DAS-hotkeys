"""CMD API strings and status-line parsing. Layouts follow das_session_capture.py and
das_flat_check.py: %ORDER id token symb b/s type… qty lvqty cxlqty price route status time
origoid account; the type can span several tokens on stop orders."""
from tm.das_io import Correlator, cancel, new_order, parse_order, parse_pos, parse_trade, replace_stop, stop_order


def test_new_order_limit_string() -> None:
    assert new_order(101, "B", "NVDA", "REB25", 30, 158.60) == "NEWORDER 101 B NVDA REB25 30 158.60 DAY+"


def test_stop_order_string() -> None:
    assert stop_order(102, "S", "NVDA", "REB25", 30, 157.76) == "NEWORDER 102 S NVDA REB25 30 STOPMKT 157.76 DAY+"


def test_cancel_and_replace_strings() -> None:
    assert cancel("5501") == "CANCEL 5501"
    assert replace_stop("5501", 20, 158.10) == "REPLACE 5501 20 STOPMKT 158.10"


def test_parse_plain_order() -> None:
    o = parse_order("%ORDER 59029 101 NVDA B L 30 0 0 158.60 REB25 Executed 10:00:45 0 TR4425 CLR0001")
    assert (o.order_id, o.token, o.symbol, o.side, o.qty, o.leaves, o.price, o.route, o.status, o.account) == \
        ("59029", "101", "NVDA", "B", 30, 0, 158.60, "REB25", "Executed", "TR4425")


def test_parse_stop_order_with_multi_token_type() -> None:
    o = parse_order("%ORDER 60001 102 NVDA S STOP P:157.76 30 30 0 157.76 REB25 Accepted 10:00:47 0 TR4425 CLR0001")
    assert (o.qty, o.leaves, o.status, o.account) == (30, 30, "Accepted", "TR4425")


def test_parse_iorder_same_layout() -> None:
    o = parse_order("%IORDER 7 9 AMD SS L 10 10 0 500.00 SMAT Accepted 09:31:00 0 TR4425 CLR0001")
    assert o and o.side == "SS" and o.status == "Accepted"


def test_parse_trade() -> None:
    t = parse_trade("%TRADE 85003 NVDA B 30 158.55 REB25 10:00:45 59029")
    assert (t.trade_id, t.symbol, t.side, t.qty, t.price, t.order_id) == ("85003", "NVDA", "B", 30, 158.55, "59029")


def test_parse_pos_short_is_negative() -> None:
    assert parse_pos("%POS XOM 3 300 162.56 300 162.56 468 2026/09/24-13:35:25 0") == ("XOM", -300, 162.56)
    assert parse_pos("%POS META 2 101 768.71 101 768.71 963.54 2026/09/24-11:38:48 -0") == ("META", 101, 768.71)


def test_garbage_lines_parse_to_none() -> None:
    assert parse_order("%ORDER") is None and parse_trade("hello") is None and parse_pos("%POS X") is None


def test_correlator_prefers_token_then_falls_back_to_shape() -> None:
    c = Correlator()
    c.expect("entry", token="101", symbol="NVDA", side="B", qty=30, price=158.60)
    c.expect("stop", token="102", symbol="NVDA", side="S", qty=30, price=157.76)
    o1 = parse_order("%ORDER 59029 101 NVDA B L 30 30 0 158.60 REB25 Accepted 10:00:45 0 TR4425 CB")
    assert c.match(o1) == "entry"
    # DAS's own ref in field 2 (token not echoed) — fall back to symbol/side/qty/price
    o2 = parse_order("%ORDER 60001 77777 NVDA S STOP P:157.76 30 30 0 157.76 REB25 Accepted 10:00:47 0 TR4425 CB")
    assert c.match(o2) == "stop"
    assert c.tag_of("60001") == "stop" and c.order_id("entry") == "59029"


def test_correlator_ignores_foreign_orders() -> None:
    c = Correlator()
    c.expect("entry", token="101", symbol="NVDA", side="B", qty=30, price=158.60)
    assert c.match(parse_order("%ORDER 1 999 AMD B L 5 5 0 500.0 SMAT Accepted 10:00:00 0 TR4425 CB")) is None
