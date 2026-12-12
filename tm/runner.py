"""Supervisor: turns socket lines into engine events and engine actions into CMD API strings.

The order login is PAPER ONLY in this phase: the account must be TR4425 and GET BP must show
the paper figure, with no environment override (constitution §1.1). DAS rate: one send per
second. On exit, resting stops stay inside DAS; the runner never cancels protection on its
way out.
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from . import config as cfgmod
from .das_io import Correlator, cancel, new_order, replace_limit, replace_stop, stop_order
from .engine import Abort, Bar1, Cancel, Clock, Engine, Fill, Halt, Replace, Send, Vision
from .router import Router, parse_bar
from .ticket import Ticket, TicketError, load

ET = ZoneInfo("America/New_York")
PAPER_ACCOUNT = "TR4425"
# TR4425 starts at BP 500,000 and drifts with paper P&L, so this is a floor and not an exact match
# (an old "BP 5" prefix check broke that way). The floor sits well above the live account's buying
# power, so it tells the accounts apart. It is the SECOND guard; the login account is the first.
PAPER_BP_MIN = 250_000.0
TERMINAL = {"CLOSED", "FLATTENED", "EXPIRED", "MISSED", "REJECTED", "ABORTED"}


class Slot:
    """One ticket: engine + correlator + router + P&L bookkeeping."""

    def __init__(self, t: Ticket, r: float, min_shares: int, bp: float, others: set[str]):
        self.t, self.r = t, r
        self.engine = Engine(t, r, min_shares, bp)
        self.corr = Correlator()
        self.router = Router(t.symbol, others, self.corr, account=PAPER_ACCOUNT)
        self.fed: set[str] = set()
        self.logged = 0
        self.pnl = 0.0
        self.sent_tags: set[str] = set()


class Supervisor:
    def __init__(self, send, tickets: list[Ticket], cfg: cfgmod.Config, bp: float, log_path: Path | None = None,
                 sleep=time.sleep, monotonic=time.monotonic):
        self._send, self.cfg, self.bp = send, cfg, bp
        self.sleep, self.mono = sleep, monotonic
        self.log_path = log_path
        self.token = int(time.time()) % 100000 * 10
        self.last_send = -10.0
        self.pending: list[tuple[Slot, object]] = []
        self.slots: list[Slot] = []
        seen: set[str] = set()
        for t in tickets:
            if t.symbol in seen:
                print(f"skip {t.id}: one active ticket per symbol ({t.symbol})", file=sys.stderr)
                continue
            seen.add(t.symbol)
            others = {c.p["symbol"] for c in t.when if c.type == "filter"}
            self.slots.append(Slot(t, cfg.r[t.account], cfg.min_shares, bp, others))
        self.bars: dict[str, dict[str, Bar1]] = {}
        self.halted = False

    # ------------------------------------------------------------- output
    def send(self, cmd: str) -> None:
        wait = 1.0 - (self.mono() - self.last_send)
        if wait > 0:
            self.sleep(wait)
        self._send(cmd)
        self.last_send = self.mono()

    def _execute(self, s: Slot, a) -> None:
        t = s.t
        if isinstance(a, Send):
            self.token += 1
            if a.kind == "stop":
                cmd = stop_order(self.token, a.side, t.symbol, t.route, a.qty, a.price)
            else:
                cmd = new_order(self.token, a.side, t.symbol, t.route, a.qty, a.price)
            s.corr.expect(a.tag, str(self.token), t.symbol, a.side, a.qty, a.price)
            s.sent_tags.add(a.tag)
            self.send(cmd)
            return
        oid = s.corr.order_id(a.tag)
        if oid is None:
            if a.tag in s.sent_tags:
                self.pending.append((s, a))          # DAS hasn't acknowledged yet; retry
            return
        if isinstance(a, Cancel):
            self.send(cancel(oid))
        elif isinstance(a, Replace):
            self.send(replace_stop(oid, a.qty, a.price) if a.tag == "stop" else replace_limit(oid, a.qty, a.price))

    def _feed(self, s: Slot, ev) -> None:
        if isinstance(ev, Fill):
            e = s.engine
            sign = 1 if e.long else -1
            if ev.tag != "entry":
                s.pnl += sign * (ev.price - e.avg) * ev.qty
        for a in s.engine.on(ev):
            self._execute(s, a)

    # ------------------------------------------------------------- input
    def on_lines(self, lines: list[str]) -> None:
        for line in lines:
            if line.startswith("$Bar"):
                p = line.split()
                b = parse_bar(line)
                if b and len(p) > 1:
                    self.bars.setdefault(p[1], {})[b.t] = Bar1(b.t, b.o, b.h, b.l, b.c, b.v)
                continue
            for s in self.slots:
                for ev in s.router.route(line):
                    self._feed(s, ev)
        for s in self.slots:                           # completed bars only (newest is forming)
            got = self.bars.get(s.t.symbol, {})
            for k in sorted(got)[:-1]:
                if k not in s.fed:
                    s.fed.add(k)
                    self._feed(s, got[k])
        retry, self.pending = self.pending, []
        for s, a in retry:
            self._execute(s, a)

    def tick(self, market_time: str | None, halt: bool, vision: str | None, aborts: set[str]) -> None:
        realized_r = sum(s.pnl / s.r for s in self.slots)
        rts = sum(1 for s in self.slots if s.engine.filled > 0)
        cap = realized_r <= -self.cfg.daily_max_r or rts >= self.cfg.max_round_trips
        want = halt or cap
        if want != self.halted:
            self.halted = want
            for s in self.slots:
                self._feed(s, Halt(want))
        for s in self.slots:
            if vision:
                self._feed(s, Vision(vision))
            if s.t.id in aborts and s.engine.state not in TERMINAL:
                self._feed(s, Abort())
            if market_time:
                self._feed(s, Clock(market_time))

    def flush_log(self) -> None:
        if not self.log_path:
            return
        with self.log_path.open("a") as fh:
            for s in self.slots:
                for rec in s.engine.log[s.logged:]:
                    fh.write(json.dumps(rec) + "\n")
                s.logged = len(s.engine.log)

    def done(self) -> bool:
        return all(s.engine.state in TERMINAL for s in self.slots)


def _order_login(h, env):
    """Order-capable login (flag 0), PAPER account only. No override in this phase."""
    import socket
    acct = env.get("DAS_ACCOUNT")
    if acct != PAPER_ACCOUNT:
        raise SystemExit(f"REFUSED: DAS_ACCOUNT is not the paper account {PAPER_ACCOUNT}")
    s = socket.create_connection((env.get("DAS_HOST", "127.0.0.1"), int(env["DAS_PORT"])), timeout=5)
    s.settimeout(1.0)
    s.sendall(f"LOGIN {env['DAS_USER']} {env['DAS_PASSWORD']} {acct} 0\r\n".encode())
    return s


def run() -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    import das_script_test as h
    from .cli import ARMED, CMD, HALT, STATE, latest_vision
    cfg = cfgmod.load()
    today = datetime.now(ET).strftime("%Y-%m-%d")
    tickets = []
    for f in sorted(ARMED.glob("*.toml")) if ARMED.exists() else []:
        try:
            t = load(str(f), live_enabled=cfg.live_enabled)
        except TicketError as e:
            print(f"skip {f.name}: {e}", file=sys.stderr)
            continue
        if t.date == today and t.account == "SIM":
            tickets.append(t)
    if not tickets:
        print("no armed SIM tickets for today")
        return 0
    env = h.load_env()
    sock = _order_login(h, env)
    buf = ""

    def send(cmd: str) -> None:
        sock.sendall((cmd + "\r\n").encode())
        print(f"> {cmd}")

    def drain(secs: float) -> list[str]:
        nonlocal buf
        end, out = time.time() + secs, []
        while time.time() < end:
            try:
                d = sock.recv(65536).decode(errors="replace")
            except OSError:
                continue
            if not d:
                raise SystemExit("DAS closed the connection")
            buf += d
            while "\n" in buf:
                line, buf = buf.split("\n", 1)
                if line.strip():
                    out.append(line.strip())
        return out

    first = drain(2.5)
    if not any("LOGIN SUCCESSED" in l for l in first):
        raise SystemExit("DAS refused the order login")
    send("GET BP")
    bpl = [l for l in drain(1.5) if l.startswith("BP ")]
    bp = float(bpl[0].split()[1]) if bpl else 0.0
    if bp < PAPER_BP_MIN:
        raise SystemExit(f"REFUSED: buying power {bp:,.0f} is below the paper floor {PAPER_BP_MIN:,.0f}")
    send("POSREFRESH")
    held = {l.split()[1] for l in drain(1.5) if l.startswith("%POS") and len(l.split()) > 3 and l.split()[3] not in ("0", "-0")}
    tickets = [t for t in tickets if t.symbol not in held or print(f"skip {t.id}: existing {t.symbol} position", file=sys.stderr)]
    log = Path(__file__).resolve().parent.parent / f"docs/forward-tests/tm-{today}.jsonl"
    sup = Supervisor(send, tickets, cfg, bp, log)
    syms = {s.t.symbol for s in sup.slots} | {o for s in sup.slots for o in s.router.others}
    send("ReturnFullLv1 YES")
    for s in sorted(syms):
        send(f"SB {s} Lv1")
    last_bars, mkt = 0.0, None
    STATE.mkdir(parents=True, exist_ok=True)
    try:
        while not sup.done():
            if time.time() - last_bars >= cfg.bar_poll_s:
                for s in sup.slots:
                    send(f"SB {s.t.symbol} MINCHART {today.replace('-', '/')}-00:00 LATEST 1")
                last_bars = time.time()
            lines = drain(cfg.poll_s)
            for l in lines:
                if l.startswith("$Quote"):
                    for tok in l.split():
                        if tok.startswith("T:"):
                            mkt = tok[2:]
            sup.on_lines(lines)
            aborts = {p.name[6:] for p in CMD.glob("abort-*")} if CMD.exists() else set()
            sup.tick(mkt, HALT.exists(), latest_vision(), aborts)
            for p in (CMD.glob("abort-*") if CMD.exists() else []):
                p.unlink(missing_ok=True)
            sup.flush_log()
            for s in sup.slots:
                (STATE / f"{s.t.id}.json").write_text(json.dumps(
                    {"state": s.engine.state, "detail": (s.engine.notes or [""])[-1], "position": s.engine.position}))
    except KeyboardInterrupt:
        open_ = [f"{s.t.symbol}:{s.engine.position}" for s in sup.slots if s.engine.position]
        print(f"\nrunner stopped. Open: {open_ or 'none'}. Resting stops stay in DAS.")
    finally:
        sup.flush_log()
        sock.close()
    return 0
