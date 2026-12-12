"""Supervisor with a fake socket: socket lines in, CMD API strings out. No DAS."""
from tm.config import Config
from tm.runner import Supervisor
from tm.tests.test_engine import TICKET
from tm.ticket import load_text


def make():
    t = load_text(TICKET.format(side="LONG", edge="high", level=158.12, block="TREND-DOWN", t2=160.0))
    sent: list[str] = []
    clock = [0.0]
    sup = Supervisor(sent.append, [t], Config(r={"SIM": 75.0, "LIVE": 20.0}), 500000.0,
                     sleep=lambda s: clock.__setitem__(0, clock[0] + s), monotonic=lambda: clock[0])
    return sup, sent


def bar(t, o, h, l, c, v=1000):
    return f"$Bar NVDA 2026/11/17-{t} {h} {l} {o} {c} {v}"


def mins(start, n):
    h, m = map(int, start.split(":"))
    return [f"{(h * 60 + m + i) // 60:02d}:{(h * 60 + m + i) % 60:02d}" for i in range(n)]


def feed_to_trigger(sup, halt=False):
    sup.tick("09:00:00", halt, "MIXED", set())
    sup.on_lines(["$Quote NVDA A:158.45 B:158.40 L:158.42 T:09:44:59"])
    lines = [bar(t, 157.5, 157.75, 157.25, 157.6 if i % 2 else 157.4) for i, t in enumerate(mins("08:00", 105))]
    lines += [bar(t, 158.4, 158.6, 158.3, 158.5, 5000) for t in mins("09:45", 6)]   # 09:50 = forming
    sup.on_lines(lines)


def test_trigger_sends_one_marketable_limit_entry() -> None:
    sup, sent = make()
    feed_to_trigger(sup)
    entries = [c for c in sent if c.startswith("NEWORDER")]
    assert len(entries) == 1
    f = entries[0].split()
    assert f[2:5] == ["B", "NVDA", "REB25"] and f[6] == "158.60" and f[7] == "DAY+"


def test_fill_produces_stopmkt_for_filled_qty() -> None:
    sup, sent = make()
    feed_to_trigger(sup)
    tok, qty = sent[-1].split()[1], sent[-1].split()[5]
    sup.on_lines([f"%ORDER 59029 {tok} NVDA B L {qty} 0 0 158.60 REB25 Executed 09:50:02 0 TR4425 CB",
                  f"%TRADE 85003 NVDA B {qty} 158.55 REB25 09:50:02 59029"])
    stop = sent[-1].split()
    assert stop[0] == "NEWORDER" and stop[2] == "S" and stop[5] == qty and stop[6] == "STOPMKT"


def test_rate_limit_one_send_per_second() -> None:
    sup, sent = make()
    t0 = sup.mono()
    sup.send("A")
    sup.send("B")
    assert sup.mono() - t0 >= 1.0


def test_halt_file_blocks_entries() -> None:
    sup, sent = make()
    feed_to_trigger(sup, halt=True)
    sup.tick("09:50:00", True, "MIXED", set())
    assert not [c for c in sent if c.startswith("NEWORDER")]


def test_foreign_account_fills_are_ignored() -> None:
    sup, sent = make()
    feed_to_trigger(sup)
    tok, qty = sent[-1].split()[1], sent[-1].split()[5]
    n = len(sent)
    sup.on_lines([f"%ORDER 59029 {tok} NVDA B L {qty} 0 0 158.60 REB25 Executed 09:50:02 0 LIVE0001 CB",
                  f"%TRADE 85003 NVDA B {qty} 158.55 REB25 09:50:02 59029"])
    assert len(sent) == n          # no stop sent off a LIVE-account line
