"""Trade-manager engine: one ticket, pure state machine. Events in, intended actions out.

States: ARMED → ENTRY_SENT → FILLED → PROTECTED → CLOSED
        side exits: EXPIRED (kill) · MISSED (entry not filled) · REJECTED · ABORTED ·
                    FLATTENING → FLATTENED (flat_by, NOSTOP, abort)
Rules (constitution §1, Kestrel I-25/I-26 spirit):
- Entry only when EVERY condition is true on a completed bar inside [start, kill).
- No quote, no ATR, HALT, or a failed size → no entry (stay ARMED, note why).
- Every fill gets a stop for the filled quantity; no accepted stop within stop_ack_s → NOSTOP → flatten.
- Targets are limits sent once the stop is resting; the engine cancels the other side on any exit.
- Breakeven once at +breakeven_after. flat_by flattens. Times are exchange time (ET).
The engine never touches a socket. The runner turns actions into CMD API strings.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass

from .risk import Bar, RiskError, aggregate, aset, atr
from .ticket import Ticket

SESSION_OPEN = "09:30"
QUOTE_MAX_AGE_S = 600


# ---- events
@dataclass(frozen=True)
class Bar1:
    t: str
    o: float
    h: float
    l: float
    c: float
    v: float


@dataclass(frozen=True)
class Quote:
    bid: float
    ask: float
    last: float
    t: str


@dataclass(frozen=True)
class OtherQuote:
    symbol: str
    last: float


@dataclass(frozen=True)
class Vision:
    verdict: str


@dataclass(frozen=True)
class Clock:
    t: str


@dataclass(frozen=True)
class OrderUpdate:
    tag: str
    status: str
    leaves: int


@dataclass(frozen=True)
class Fill:
    tag: str
    qty: int
    price: float


@dataclass(frozen=True)
class Halt:
    on: bool


@dataclass(frozen=True)
class Abort:
    pass


# ---- actions
@dataclass(frozen=True)
class Send:
    tag: str
    kind: str  # entry | stop | target | flatten
    side: str  # B | S | SS
    qty: int
    price: float


@dataclass(frozen=True)
class Replace:
    tag: str
    qty: int
    price: float


@dataclass(frozen=True)
class Cancel:
    tag: str


def _secs(t: str) -> int:
    p = [int(x) for x in t.split(":")]
    return p[0] * 3600 + p[1] * 60 + (p[2] if len(p) > 2 else 0)


def _hms(s: int) -> str:
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def _add_min(t: str, n: int) -> str:
    m = _secs(t) // 60 + n
    return f"{m // 60:02d}:{m % 60:02d}"


class Engine:
    def __init__(self, ticket: Ticket, r_dollars: float, min_shares: int, buying_power: float):
        self.t = ticket
        self.r = r_dollars
        self.min_shares = min_shares
        self.bp = buying_power
        self.state = "ARMED"
        self._bars: dict[str, Bar] = {}
        self.quote: Quote | None = None
        self.others: dict[str, float] = {}
        self.vision: str | None = None
        self.halted = False
        self.now = 0
        self.notes: list[str] = []
        self.log: list[dict] = []
        self.long = ticket.side == "LONG"
        self.entry_side, self.exit_side = ("B", "S") if self.long else ("SS", "B")
        self.stop_dist = 0.0
        self.entry_qty = 0
        self.entry_done = False
        self.entry_sent_at: int | None = None
        self.entry_cancel_sent = False
        self.filled = 0
        self.avg = 0.0
        self.position = 0
        self.stop_px: float | None = None
        self.stop_sent_at: int | None = None
        self.stop_ok = False
        self.targets_sent = False
        self.target_qty: dict[str, int] = {}
        self.target_filled: dict[str, int] = {}
        self.be_done = False

    # ------------------------------------------------------------- helpers
    @property
    def bars(self) -> list[Bar]:
        return [self._bars[k] for k in sorted(self._bars)]

    def _note(self, msg: str) -> None:
        self.notes.append(msg)
        self.log.append({"ticket": self.t.id, "t": _hms(self.now), "state": self.state, "note": msg})

    def _emit(self, acts: list) -> list:
        for a in acts:
            self.log.append({"ticket": self.t.id, "t": _hms(self.now), "state": self.state,
                             "action": type(a).__name__, **asdict(a)})
        return acts

    def _stop_price(self) -> float:
        return round(self.avg - self.stop_dist if self.long else self.avg + self.stop_dist, 2)

    def _flatten(self, why: str) -> list:
        self._note(f"flatten: {why}")
        acts: list = []
        if self.state == "ENTRY_SENT" or not self.entry_done:
            acts.append(Cancel("entry"))
        if self.stop_px is not None:
            acts.append(Cancel("stop"))
        for tag in self.target_qty:
            if self.target_filled.get(tag, 0) < self.target_qty[tag]:
                acts.append(Cancel(tag))
        if self.position > 0:
            if self.quote:
                px = self.quote.bid - self.t.entry_offset if self.long else self.quote.ask + self.t.entry_offset
            else:
                last = self.bars[-1].c if self._bars else self.avg
                px = last * (0.995 if self.long else 1.005)
            acts.append(Send("flatten", "flatten", self.exit_side, self.position, round(px, 2)))
            self.state = "FLATTENING"
        else:
            self.state = "ABORTED" if why == "operator abort" else "CLOSED"
        return acts

    # ------------------------------------------------------------- conditions
    def _cond(self, c) -> bool:
        bars = self.bars
        last = bars[-1]
        p = c.p
        if c.type == "orb_break":
            end = _add_min(SESSION_OPEN, int(p["minutes"]))
            orb = [b for b in bars if SESSION_OPEN <= b.t < end]
            if not orb or last.t < end:
                return False
            hi, lo = max(b.h for b in orb), min(b.l for b in orb)
            return last.c > hi if p["edge"] == "high" else last.c < lo
        if c.type == "reclaim":
            return last.c > float(p["level"])
        if c.type == "lose":
            return last.c < float(p["level"])
        if c.type == "close_hold":
            n = int(p["bar_minutes"])
            done = [b for b in aggregate(bars, n) if _add_min(b.t, n - 1) <= last.t and b.t >= self.t.start_et]
            if not done:
                return False
            return done[-1].c > float(p["level"]) if self.long else done[-1].c < float(p["level"])
        if c.type == "filter":
            v = self.others.get(p["symbol"])
            if v is None:
                return False
            return v < float(p["value"]) if p["op"] == "<" else v > float(p["value"])
        if c.type == "vision_not":
            if self.vision is None:
                return self.t.vision_missing != "block"
            return self.vision not in p["verdicts"]
        if c.type == "time_after":
            return last.t >= p["time_et"]
        return False

    def _try_trigger(self) -> list:
        last = self.bars[-1]
        if not (self.t.start_et <= last.t < self.t.kill_et):
            return []
        failing = [c.type for c in self.t.when if not self._cond(c)]
        if failing:
            return []
        if self.halted:
            self._note("conditions met but HALT is set: no entry")
            return []
        if self.quote is None or self.now - _secs(self.quote.t) > QUOTE_MAX_AGE_S:
            self._note("conditions met but no fresh quote: no entry")
            return []
        rk = self.t.risk
        a_val = atr(aggregate(self.bars, rk.atr_bars), rk.atr_len)
        price = self.quote.ask + self.t.entry_offset if self.long else self.quote.bid - self.t.entry_offset
        try:
            a = aset(a_val, rk.atr_mult, self.r * rk.max_r, self.min_shares, price, self.bp)
        except RiskError as e:
            self._note(f"conditions met but size refused: {e} (ATR={a_val})")
            return []
        self.stop_dist, self.entry_qty = a.stop_dist, a.shares
        self.state, self.entry_sent_at = "ENTRY_SENT", self.now
        self._note(f"TRIGGER @ {last.t} close {last.c}: ATR {a.atr:.4f} stop {a.stop_dist:.4f} shares {a.shares}")
        return self._emit([Send("entry", "entry", self.entry_side, a.shares, round(price, 2))])

    # ------------------------------------------------------------- dispatch
    def on(self, ev) -> list:
        if isinstance(ev, Bar1):
            self.now = max(self.now, _secs(ev.t) + 60)
            self._bars[ev.t] = Bar(ev.t, ev.o, ev.h, ev.l, ev.c, ev.v)
        elif isinstance(ev, Quote):
            self.quote = ev
            self.now = max(self.now, _secs(ev.t))
        elif isinstance(ev, Clock):
            self.now = max(self.now, _secs(ev.t))
        elif isinstance(ev, OtherQuote):
            self.others[ev.symbol] = ev.last
            return []
        elif isinstance(ev, Vision):
            self.vision = ev.verdict
            return []
        elif isinstance(ev, Halt):
            self.halted = ev.on
            self._note(f"HALT {'on' if ev.on else 'off'}")
            return []

        acts: list = []
        if isinstance(ev, Abort):
            if self.state == "ARMED":
                self.state = "ABORTED"
                self._note("operator abort")
                return []
            if self.state in ("ENTRY_SENT", "FILLED", "PROTECTED"):
                return self._emit(self._flatten("operator abort"))
            return []
        if isinstance(ev, Fill):
            return self._emit(self._on_fill(ev))
        if isinstance(ev, OrderUpdate):
            return self._emit(self._on_order(ev))

        # time-driven rules (bar, quote, clock)
        if self.state == "ARMED" and self.now >= _secs(self.t.kill_et):
            self.state = "EXPIRED"
            self._note("kill time reached while armed")
            return []
        if self.state in ("ENTRY_SENT", "FILLED", "PROTECTED") and self.position > 0 and self.now >= _secs(self.t.flat_by_et):
            return self._emit(self._flatten("flat_by"))
        if self.state == "ENTRY_SENT" and self.filled == 0 and not self.entry_cancel_sent and \
                self.entry_sent_at is not None and self.now - self.entry_sent_at >= self.t.entry_timeout_s:
            self.entry_cancel_sent = True
            self._note("entry not filled in time: cancel")
            acts.append(Cancel("entry"))
        if self.state == "FILLED" and not self.stop_ok and self.stop_sent_at is not None and \
                self.now - self.stop_sent_at > self.t.stop_ack_s:
            self._note("NOSTOP: stop not accepted in time")
            return self._emit(acts + self._flatten("NOSTOP"))
        if isinstance(ev, Quote) and self.state == "PROTECTED" and not self.be_done and self.t.exit.breakeven_after:
            k = float(self.t.exit.breakeven_after[:-1])
            move = (ev.last - self.avg) if self.long else (self.avg - ev.last)
            if move >= k * self.stop_dist:
                self.be_done, self.stop_px = True, round(self.avg, 2)
                self._note("breakeven")
                acts.append(Replace("stop", self.position, self.stop_px))
        if isinstance(ev, Bar1) and self.state == "ARMED":
            acts += self._try_trigger()
            return acts
        return self._emit(acts)

    # ------------------------------------------------------------- orders and fills
    def _targets(self) -> list:
        acts, rem = [], self.position
        n = len(self.t.exit.targets)
        for i, (tg, w) in enumerate(zip(self.t.exit.targets, self.t.exit.scale)):
            q = rem if i == n - 1 else math.floor(self.position * w)
            rem -= q
            if isinstance(tg, str):
                k = float(tg[:-1])
                px = self.avg + k * self.stop_dist if self.long else self.avg - k * self.stop_dist
            else:
                px = float(tg)
            tag = f"target{i + 1}"
            if q > 0:
                self.target_qty[tag] = q
                acts.append(Send(tag, "target", self.exit_side, q, round(px, 2)))
        self.targets_sent = True
        return acts

    def _on_order(self, ev: OrderUpdate) -> list:
        st = ev.status.upper()
        if ev.tag == "entry":
            if st == "EXECUTED" or (st in ("CANCELED", "CANCELLED") and self.filled > 0):
                self.entry_done = True
                if self.stop_ok and not self.targets_sent and self.position > 0:
                    return self._targets()
            elif st == "REJECTED" and self.filled == 0:
                self.state = "REJECTED"
                self._note("entry rejected")
            elif st in ("CANCELED", "CANCELLED") and self.filled == 0:
                self.state = "MISSED"
                self._note("entry canceled unfilled")
            return []
        if ev.tag == "stop":
            if st in ("ACCEPTED", "TRIGGERED") and not self.stop_ok:
                self.stop_ok = True
                if self.state == "FILLED":
                    self.state = "PROTECTED"
                if (self.entry_done or self.filled >= self.entry_qty) and not self.targets_sent:
                    self.entry_done = True
                    return self._targets()
            elif st == "REJECTED":
                self._note("stop rejected")
                return self._flatten("NOSTOP: stop rejected")
        return []

    def _on_fill(self, ev: Fill) -> list:
        if ev.tag == "entry":
            tot = self.avg * self.filled + ev.price * ev.qty
            self.filled += ev.qty
            self.position += ev.qty
            self.avg = tot / self.filled
            if self.filled >= self.entry_qty:
                self.entry_done = True
            if self.stop_px is None:
                self.stop_px, self.stop_sent_at = self._stop_price(), self.now
                if self.state == "ENTRY_SENT":
                    self.state = "FILLED"
                return [Send("stop", "stop", self.exit_side, self.position, self.stop_px)]
            if not self.be_done:
                self.stop_px = self._stop_price()
            acts: list = [Replace("stop", self.position, self.stop_px)]
            if self.entry_done and self.stop_ok and not self.targets_sent:
                acts += self._targets()
            return acts
        if ev.tag == "stop":
            self.position -= ev.qty
            if self.position <= 0:
                self.state = "CLOSED"
                self._note("stopped out")
                return [Cancel(t) for t in self.target_qty if self.target_filled.get(t, 0) < self.target_qty[t]]
            return []
        if ev.tag.startswith("target"):
            self.target_filled[ev.tag] = self.target_filled.get(ev.tag, 0) + ev.qty
            self.position -= ev.qty
            if self.position <= 0:
                self.state = "CLOSED"
                self._note("all targets filled")
                return [Cancel("stop")]
            return [Replace("stop", self.position, self.stop_px)]
        if ev.tag == "flatten":
            self.position -= ev.qty
            if self.position <= 0:
                self.state = "FLATTENED"
                self._note("flat")
            return []
        return []
