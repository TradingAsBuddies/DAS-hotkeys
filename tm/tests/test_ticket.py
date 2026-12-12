"""Ticket parsing and validation. A ticket is the whole trade, written before the trigger."""
import pytest

from tm.ticket import TicketError, load_text

GOOD = """
id = "2026-11-17-NVDA-L1"
date = "2026-11-17"
symbol = "NVDA"
side = "LONG"
account = "SIM"
window = { start = "09:45", kill = "11:00" }
flat_by = "15:50"
[[when]]
type = "orb_break"
minutes = 15
edge = "high"
[[when]]
type = "close_hold"
level = 158.12
bar_minutes = 5
[[when]]
type = "vision_not"
verdicts = ["TREND-DOWN"]
[risk]
atr_mult = 1.5
atr_bars = 5
atr_len = 14
[exit]
targets = ["2R", 160.0]
scale = [0.5, 0.5]
breakeven_after = "1R"
"""


def test_good_ticket_times_are_et_d20() -> None:
    t = load_text(GOOD)
    assert t.symbol == "NVDA" and t.side == "LONG" and t.account == "SIM"
    assert (t.start_et, t.kill_et, t.flat_by_et) == ("09:45", "11:00", "15:50")
    assert [c.type for c in t.when] == ["orb_break", "close_hold", "vision_not"]
    assert t.exit.targets == ("2R", 160.0)


@pytest.mark.parametrize("bad, why", [
    (GOOD.replace('kill = "11:00"', 'kill = ""'), "kill"),
    (GOOD.replace('side = "LONG"', 'side = "UP"'), "side"),
    (GOOD.replace('account = "SIM"', 'account = "LIVE0001"'), "account"),
    (GOOD.replace('type = "orb_break"', 'type = "vibes"'), "condition"),
    (GOOD.replace("atr_mult = 1.5", "atr_mult = 0"), "atr_mult"),
    (GOOD.replace('scale = [0.5, 0.5]', 'scale = [0.5, 0.6]'), "scale"),
    (GOOD.replace('window = { start = "09:45", kill = "11:00" }', 'window = { start = "11:00", kill = "09:45" }'), "window"),
    (GOOD.replace('flat_by = "15:50"', 'flat_by = "16:30"'), "flat_by"),
])
def test_bad_tickets_are_rejected_with_reason(bad: str, why: str) -> None:
    with pytest.raises(TicketError) as e:
        load_text(bad)
    assert why in str(e.value)


def test_live_ticket_refused_while_live_disabled() -> None:
    with pytest.raises(TicketError) as e:
        load_text(GOOD.replace('account = "SIM"', 'account = "LIVE"'), live_enabled=False)
    assert "LIVE" in str(e.value)


def test_no_stop_rule_no_ticket() -> None:
    with pytest.raises(TicketError):
        load_text(GOOD.split("[risk]")[0] + "[exit]\ntargets=['2R']\nscale=[1.0]\n")


def test_ct_era_times_are_refused_not_shifted() -> None:
    """D-20 (2026-11-18): tickets are written in ET. An 08:45 start is premarket, so it's refused, never converted."""
    import pytest
    from tm.ticket import TicketError, load_text
    with pytest.raises(TicketError, match="window"):
        load_text(GOOD.replace('start = "09:45"', 'start = "08:45"'))
