"""Engine scenario tapes. The engine is pure: events in, intended actions out. No socket."""
import math

import pytest

from tm.engine import Abort, Bar1, Cancel, Clock, Engine, Fill, Halt, OrderUpdate, Quote, Replace, Send, Vision
from tm.risk import aggregate, atr
from tm.ticket import load_text

TICKET = """
id = "T1"
date = "2026-11-17"
symbol = "NVDA"
side = "{side}"
account = "SIM"
window = {{ start = "09:45", kill = "11:00" }}
flat_by = "15:50"
[[when]]
type = "orb_break"
minutes = 15
edge = "{edge}"
[[when]]
type = "close_hold"
level = {level}
bar_minutes = 5
[[when]]
type = "vision_not"
verdicts = ["{block}"]
[risk]
atr_mult = 1.5
atr_bars = 5
atr_len = 14
[exit]
targets = ["2R", {t2}]
scale = [0.5, 0.5]
breakeven_after = "1R"
"""


def ticket(side="LONG"):
    if side == "LONG":
        return load_text(TICKET.format(side="LONG", edge="high", level=158.12, block="TREND-DOWN", t2=160.0))
    return load_text(TICKET.format(side="SHORT", edge="low", level=155.5, block="TREND-UP", t2=154.0))


def minutes(start: str, n: int):
    h, m = map(int, start.split(":"))
    for i in range(n):
        t = h * 60 + m + i
        yield f"{t // 60:02d}:{t % 60:02d}"


def premarket_and_orb(e: Engine, base=157.5):
    """08:00-09:44: alternating ±0.25 bars, ORB 09:30-09:44 high 157.75 / low 157.25."""
    out = []
    for i, t in enumerate(minutes("08:00", 105)):
        c = base + (0.1 if i % 2 else -0.1)
        out += e.on(Bar1(t, base, base + 0.25, base - 0.25, c, 1000))
    return out


def breakout(e: Engine, close=158.5, n=5):
    out = []
    for t in minutes("09:45", n):
        out += e.on(Bar1(t, close - 0.1, close + 0.1, close - 0.2, close, 5000))
    return out


def armed(side="LONG"):
    e = Engine(ticket(side), r_dollars=75.0, min_shares=3, buying_power=500000.0)
    e.on(Clock("09:00:00"))
    e.on(Vision("MIXED"))
    e.on(Quote(158.40, 158.45, 158.42, "09:44:59"))
    return e


def sends(acts, tag=None):
    return [a for a in acts if isinstance(a, Send) and (tag is None or a.tag == tag)]


# ---------------------------------------------------------------- trigger

def test_trigger_on_orb_break_plus_closed_5min_hold_sends_entry() -> None:
    e = armed()
    assert premarket_and_orb(e) == [] or not sends(premarket_and_orb(e))
    acts = breakout(e)
    entry = sends(acts, "entry")
    assert len(entry) == 1 and e.state == "ENTRY_SENT"
    a = entry[0]
    assert a.side == "B" and a.price == pytest.approx(158.45 + 0.15)
    five = aggregate(e.bars, 5)
    expected = math.floor(75.0 / (1.5 * atr(five[:-0 or None], 14)))
    assert a.qty == expected > 0


def test_no_trigger_before_the_5min_bar_closes() -> None:
    e = armed()
    premarket_and_orb(e)
    acts = breakout(e, n=4)          # 09:45-09:48: the 5-min bar is still forming
    assert sends(acts) == [] and e.state == "ARMED"


def test_vision_gate_blocks_trigger() -> None:
    e = armed()
    e.on(Vision("TREND-DOWN"))
    premarket_and_orb(e)
    assert sends(breakout(e)) == [] and e.state == "ARMED"


def test_missing_vision_blocks_by_default() -> None:
    e = Engine(ticket(), r_dollars=75.0, min_shares=3, buying_power=5e5)
    e.on(Quote(158.40, 158.45, 158.42, "09:44:59"))
    premarket_and_orb(e)
    assert sends(breakout(e)) == []


def test_halt_blocks_new_entries() -> None:
    e = armed()
    e.on(Halt(True))
    premarket_and_orb(e)
    assert sends(breakout(e)) == [] and e.state == "ARMED"


def test_kill_time_expires_armed_ticket() -> None:
    e = armed()
    e.on(Clock("11:00:00"))
    assert e.state == "EXPIRED"
    assert sends(breakout(e)) == []


def test_no_entry_without_quote() -> None:
    e = Engine(ticket(), r_dollars=75.0, min_shares=3, buying_power=5e5)
    e.on(Vision("MIXED"))
    premarket_and_orb(e)
    assert sends(breakout(e)) == [] and e.state == "ARMED"


def test_no_entry_without_atr_history() -> None:
    e = armed()
    for t in minutes("09:30", 15):     # ORB only, no premarket → under 14 five-minute bars
        e.on(Bar1(t, 157.5, 157.75, 157.25, 157.5, 1000))
    assert sends(breakout(e)) == [] and "ATR" in " ".join(e.notes)


# ---------------------------------------------------------------- fill and protection

def triggered(side="LONG"):
    e = armed(side)
    premarket_and_orb(e)
    if side == "LONG":
        acts = breakout(e)
    else:
        e.on(Quote(155.0, 155.05, 155.02, "09:44:59"))
        acts = breakout(e, close=155.0)
    entry = sends(acts, "entry")[0]
    e.on(OrderUpdate("entry", "Accepted", entry.qty))
    return e, entry


def test_fill_sends_stop_for_filled_qty_at_avg_minus_stop_dist() -> None:
    e, entry = triggered()
    acts = e.on(Fill("entry", entry.qty, 158.55))
    stop = sends(acts, "stop")[0]
    assert stop.kind == "stop" and stop.side == "S" and stop.qty == entry.qty
    assert stop.price == pytest.approx(158.55 - e.stop_dist, abs=0.01)
    assert e.state == "FILLED"


def test_partial_fills_resize_the_stop() -> None:
    e, entry = triggered()
    e.on(Fill("entry", 10, 158.50))
    e.on(OrderUpdate("stop", "Accepted", 10))
    acts = e.on(Fill("entry", entry.qty - 10, 158.60))
    rep = [a for a in acts if isinstance(a, Replace) and a.tag == "stop"]
    assert rep and rep[0].qty == entry.qty


def test_stop_accepted_makes_protected_and_sends_targets() -> None:
    e, entry = triggered()
    e.on(Fill("entry", entry.qty, 158.55))
    acts = e.on(OrderUpdate("stop", "Accepted", entry.qty))
    assert e.state == "PROTECTED"
    t = sends(acts)
    assert [a.tag for a in t] == ["target1", "target2"]
    assert t[0].qty + t[1].qty == entry.qty
    assert t[0].price == pytest.approx(158.55 + 2 * e.stop_dist, abs=0.01) and t[1].price == 160.0


def test_nostop_within_deadline_flattens() -> None:
    e, entry = triggered()
    e.on(Clock("09:50:00"))
    e.on(Fill("entry", entry.qty, 158.55))
    acts = e.on(Clock("09:50:30"))
    assert sends(acts, "flatten") and e.state == "FLATTENING" and "NOSTOP" in " ".join(e.notes)


def test_entry_rejected_without_fill() -> None:
    e, _ = triggered()
    e.on(OrderUpdate("entry", "Rejected", 0))
    assert e.state == "REJECTED"


def test_unfilled_entry_is_cancelled_after_timeout() -> None:
    e, _ = triggered()
    e.on(Clock("09:50:00"))
    acts = e.on(Clock("09:50:20"))
    assert any(isinstance(a, Cancel) and a.tag == "entry" for a in acts)
    e.on(OrderUpdate("entry", "Canceled", 0))
    assert e.state == "MISSED"


# ---------------------------------------------------------------- management and exits

def protected():
    e, entry = triggered()
    e.on(Fill("entry", entry.qty, 158.55))
    e.on(OrderUpdate("stop", "Accepted", entry.qty))
    return e, entry


def test_stop_fill_cancels_targets_and_closes() -> None:
    e, entry = protected()
    acts = e.on(Fill("stop", entry.qty, 157.70))
    assert {a.tag for a in acts if isinstance(a, Cancel)} == {"target1", "target2"}
    assert e.state == "CLOSED"


def test_target_fill_shrinks_stop_then_all_targets_close() -> None:
    e, entry = protected()
    q1 = e.target_qty["target1"]
    acts = e.on(Fill("target1", q1, 160.2))
    rep = [a for a in acts if isinstance(a, Replace) and a.tag == "stop"]
    assert rep and rep[0].qty == entry.qty - q1
    acts = e.on(Fill("target2", entry.qty - q1, 160.0))
    assert any(isinstance(a, Cancel) and a.tag == "stop" for a in acts) and e.state == "CLOSED"


def test_breakeven_after_one_r() -> None:
    e, entry = protected()
    acts = e.on(Quote(159.6, 159.65, 158.55 + e.stop_dist + 0.01, "09:55:00"))
    rep = [a for a in acts if isinstance(a, Replace) and a.tag == "stop"]
    assert rep and rep[0].price == pytest.approx(158.55)
    assert not [a for a in e.on(Quote(159.7, 159.75, 159.7, "09:55:05")) if isinstance(a, Replace)]  # once only


def test_flat_by_flattens_open_position() -> None:
    e, entry = protected()
    acts = e.on(Clock("15:50:00"))
    assert {a.tag for a in acts if isinstance(a, Cancel)} >= {"stop", "target1", "target2"}
    fl = sends(acts, "flatten")[0]
    assert fl.side == "S" and fl.qty == entry.qty and e.state == "FLATTENING"
    e.on(Fill("flatten", entry.qty, 158.0))
    assert e.state == "FLATTENED"


def test_abort_armed_and_abort_positioned() -> None:
    e = armed()
    e.on(Abort())
    assert e.state == "ABORTED"
    e2, entry = protected()
    acts = e2.on(Abort())
    assert sends(acts, "flatten") and e2.state == "FLATTENING"


def test_short_side_mirrors() -> None:
    e, entry = triggered("SHORT")
    assert entry.side == "SS" and entry.price == pytest.approx(155.0 - 0.15)
    stop = sends(e.on(Fill("entry", entry.qty, 155.0)), "stop")[0]
    assert stop.side == "B" and stop.price == pytest.approx(155.0 + e.stop_dist, abs=0.01)


def test_every_action_is_logged_with_ticket_id() -> None:
    e, _ = protected()
    assert e.log and all(r["ticket"] == "T1" for r in e.log)
