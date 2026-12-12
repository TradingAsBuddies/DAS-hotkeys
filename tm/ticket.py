"""Trade ticket: the whole trade, written before the trigger (TOML, stdlib tomllib).

Times in the ticket are CENTRAL (the operator's clock). The engine runs on EXCHANGE time
(ET, the $Quote / $Bar stamps), so they are converted here, on the ticket's date.
The conditions are a closed list; there is no free-form expression to interpret.
"""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")  # D-20 (2026-11-18): tickets are written in ET, never CT
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
SESSION_ET = ("09:30", "16:00")

CONDITIONS: dict[str, tuple[str, ...]] = {
    "orb_break": ("minutes", "edge"),
    "reclaim": ("level",),
    "lose": ("level",),
    "close_hold": ("level", "bar_minutes"),
    "filter": ("symbol", "op", "value"),
    "vision_not": ("verdicts",),
    "time_after": ("time",),
}


class TicketError(ValueError):
    pass


@dataclass(frozen=True)
class Condition:
    type: str
    p: dict


@dataclass(frozen=True)
class Risk:
    atr_mult: float
    atr_bars: int
    atr_len: int
    max_r: float = 1.0


@dataclass(frozen=True)
class Exit:
    targets: tuple
    scale: tuple
    breakeven_after: str | None = None


@dataclass(frozen=True)
class Ticket:
    id: str
    date: str
    symbol: str
    side: str
    account: str
    start_et: str
    kill_et: str
    flat_by_et: str
    when: tuple[Condition, ...]
    risk: Risk
    exit: Exit
    route: str = "REB25"
    entry_offset: float = 0.15
    stop_ack_s: int = 10
    entry_timeout_s: int = 15
    vision_missing: str = "block"
    raw: dict = field(default_factory=dict, compare=False, repr=False)


def _et(date: str, hhmm: str, what: str) -> str:
    """Validate an ET wall-clock HH:MM on the ticket's date (D-20). No conversion."""
    if not isinstance(hhmm, str) or not _HHMM.match(hhmm):
        raise TicketError(f"{what}: need HH:MM (ET), got {hhmm!r}")
    datetime.strptime(f"{date} {hhmm}", "%Y-%m-%d %H:%M").replace(tzinfo=ET)
    return hhmm


def load_text(text: str, live_enabled: bool = False) -> Ticket:
    try:
        d = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise TicketError(f"toml: {e}") from e
    for k in ("id", "date", "symbol", "side", "account", "window", "flat_by"):
        if k not in d or d[k] in ("", None):
            raise TicketError(f"{k}: required")
    side = d["side"]
    if side not in ("LONG", "SHORT"):
        raise TicketError(f"side: LONG or SHORT, got {side!r}")
    acct = d["account"]
    if acct not in ("SIM", "LIVE"):
        raise TicketError(f"account: SIM or LIVE (never a raw account id), got {acct!r}")
    if acct == "LIVE" and not live_enabled:
        raise TicketError("account LIVE refused: live trading is disabled (constitution §1.1, SIM until verified)")
    w = d["window"]
    for k in ("start", "kill"):
        if not w.get(k):
            raise TicketError(f"window.{k}: required (no ticket without a kill time)")
    if not (SESSION_ET[0] <= w["start"] < w["kill"] <= SESSION_ET[1]):
        raise TicketError(f"window: need {SESSION_ET[0]} <= start < kill <= {SESSION_ET[1]} ET")
    if not (w["kill"] <= d["flat_by"] <= SESSION_ET[1]):
        raise TicketError(f"flat_by: must be between kill and {SESSION_ET[1]} ET")
    date = d["date"]
    when = []
    for c in d.get("when", []):
        t = c.get("type")
        if t not in CONDITIONS:
            raise TicketError(f"condition: unknown type {t!r} (allowed: {', '.join(CONDITIONS)})")
        missing = [k for k in CONDITIONS[t] if k not in c]
        if missing:
            raise TicketError(f"condition {t}: missing {missing}")
        p = {k: v for k, v in c.items() if k != "type"}
        if t == "orb_break" and p["edge"] not in ("high", "low"):
            raise TicketError("condition orb_break: edge high|low")
        if t == "filter" and p["op"] not in ("<", ">"):
            raise TicketError("condition filter: op < or >")
        if t == "time_after":
            p["time_et"] = _et(date, p["time"], "condition time_after")
        when.append(Condition(t, p))
    if not when:
        raise TicketError("condition: at least one [[when]] required")
    r = d.get("risk")
    if not r:
        raise TicketError("risk: required (no stop rule, no ticket)")
    risk = Risk(float(r.get("atr_mult", 0)), int(r.get("atr_bars", 0)), int(r.get("atr_len", 0)), float(r.get("max_r", 1.0)))
    if risk.atr_mult <= 0:
        raise TicketError("risk.atr_mult: must be > 0")
    if risk.atr_bars <= 0 or risk.atr_len <= 1:
        raise TicketError("risk.atr_bars / atr_len: must be positive")
    e = d.get("exit") or {}
    targets, scale = tuple(e.get("targets", ())), tuple(float(x) for x in e.get("scale", ()))
    if not targets or len(targets) != len(scale) or abs(sum(scale) - 1.0) > 1e-6:
        raise TicketError("exit.scale: one weight per target, summing to 1")
    for t in targets:
        if isinstance(t, str) and not re.match(r"^\d+(\.\d+)?R$", t):
            raise TicketError(f"exit.targets: price or 'nR', got {t!r}")
    be = e.get("breakeven_after")
    if be is not None and not re.match(r"^\d+(\.\d+)?R$", be):
        raise TicketError("exit.breakeven_after: 'nR'")
    return Ticket(
        id=d["id"], date=date, symbol=d["symbol"].upper(), side=side, account=acct,
        start_et=_et(date, w["start"], "window.start"), kill_et=_et(date, w["kill"], "window.kill"),
        flat_by_et=_et(date, d["flat_by"], "flat_by"), when=tuple(when), risk=risk,
        exit=Exit(targets, scale, be), route=d.get("route", "REB25"),
        entry_offset=float(d.get("entry_offset", 0.15)), stop_ack_s=int(d.get("stop_ack_s", 10)),
        entry_timeout_s=int(d.get("entry_timeout_s", 15)), vision_missing=d.get("vision_missing", "block"), raw=d)


def load(path: str, live_enabled: bool = False) -> Ticket:
    with open(path) as fh:
        return load_text(fh.read(), live_enabled)
