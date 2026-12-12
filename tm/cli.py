"""Trade manager CLI.  python3 -m tm <command>   (run from the DAS-hotkeys repo root)

  check  TICKET.toml   read-only: validate, pull today's bars + quote (watch login), show each
                       condition, ATR and the ASET (stop, shares, R). Sends no order.
  arm    TICKET.toml   check, then require typing the ticket id; copies to ~/.tm/armed/.
  status               armed tickets and the runner's last state per ticket.
  abort  ID            ask the runner to abort that ticket (flattens if positioned).
  halt | unhalt        kill switch: no new entries; resting stops stay.
  run                  the supervisor (order login on the PAPER account only). Operator-run.

The AI never arms or runs. Arming is the operator typing the ticket id.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from . import config as cfgmod
from .engine import Bar1, Engine, Quote, Vision
from .risk import RiskError, aggregate, aset, atr
from .router import parse_bar
from .ticket import TicketError, load

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
HOME = cfgmod.HOME
ARMED, CMD, STATE = HOME / "armed", HOME / "cmd", HOME / "state"
HALT = HOME / "HALT"
VISION_LOG = Path.home() / ".claude/LifeOS/USER/TRADING/Vision/vision-log.jsonl"
ET = ZoneInfo("America/New_York")


def latest_vision(max_age_min: int = 30) -> str | None:
    if not VISION_LOG.exists():
        return None
    now = datetime.now(ET)
    for line in reversed(VISION_LOG.read_text().splitlines()):
        try:
            r = json.loads(line)
            ts = datetime.fromisoformat(r["ts"])
        except (ValueError, KeyError):
            continue
        if (now - ts).total_seconds() <= max_age_min * 60:
            return r["verdict"]
        return None
    return None


def fetch(d, sym: str, others: list[str]) -> tuple[list, dict, dict]:
    """Bars for today (completed only), our quote, other symbols' last. Watch-mode safe."""
    today = datetime.now(ET).strftime("%Y/%m/%d")
    d.send(f"SB {sym} MINCHART {today}-00:00 LATEST 1")
    d.send("ReturnFullLv1 YES")
    for s in [sym, *others]:
        d.send(f"SB {s} Lv1")
    text = d.drain(4.0)
    d.send(f"UNSB {sym} MINCHART")
    for s in [sym, *others]:
        d.send(f"UNSB {s} Lv1")
    bars = {}
    quote, oth = {}, {}
    for line in text.splitlines():
        b = parse_bar(line) if line.startswith(f"$Bar {sym} ") else None
        if b:
            bars[b.t] = b
        elif line.startswith("$Quote"):
            p = line.split()
            f = {k: v for k, _, v in (t.partition(":") for t in p[2:]) if v}
            if p[1] == sym:
                quote = f
            elif p[1] in others and "L" in f:
                oth[p[1]] = float(f["L"])
    done = [bars[k] for k in sorted(bars)][:-1]          # newest bar is still forming
    return done, quote, oth


def cmd_check(path: str, quiet: bool = False) -> int:
    import das_script_test as h
    cfg = cfgmod.load()
    try:
        t = load(path, live_enabled=cfg.live_enabled)
    except TicketError as e:
        print(f"TICKET REFUSED: {e}")
        return 2
    others = sorted({c.p["symbol"] for c in t.when if c.type == "filter"})
    d = h.DAS().connect()                                   # WATCH mode, paper-account guard
    try:
        bars, q, oth = fetch(d, t.symbol, others)
        d.send("GET BP")
        bp_text = d.drain(1.5)
    finally:
        d.close()
    bp = next((float(l.split()[1]) for l in bp_text.splitlines() if l.startswith("BP ")), 0.0)
    r = cfg.r[t.account]
    e = Engine(t, r, cfg.min_shares, bp)
    v = latest_vision()
    if v:
        e.on(Vision(v))
    for s, last in oth.items():
        from .engine import OtherQuote
        e.on(OtherQuote(s, last))
    if q.get("T"):
        e.on(Quote(float(q.get("B", 0)), float(q.get("A", 0)), float(q.get("L", 0)), q["T"]))
    print(f"TICKET {t.id}: {t.symbol} {t.side} on {t.account} · window {t.start_et}-{t.kill_et} ET · flat by {t.flat_by_et} ET")
    print(f"  bars today (completed): {len(bars)} · quote: {q.get('B')}/{q.get('A')} last {q.get('L')} @ {q.get('T')}")
    print(f"  vision: {v or 'none in last 30 min'} · buying power: {bp:,.0f}")
    if bars:
        for b in bars:
            e._bars[b.t] = b
        for c in t.when:
            print(f"  [{'x' if e._cond(c) else ' '}] {c.type} {c.p}")
    rk = t.risk
    a_val = atr(aggregate(bars, rk.atr_bars), rk.atr_len) if bars else None
    px = float(q.get("A") or q.get("L") or 0)
    try:
        a = aset(a_val, rk.atr_mult, r * rk.max_r, cfg.min_shares, px, bp or 1e12)
        print(f"  ASET: ATR{rk.atr_len}({rk.atr_bars}m) {a.atr:.4f} · stop {a.stop_dist:.4f} · {a.shares} sh · "
              f"{a.risk_r:.2f}R of {t.account} 1R · notional {a.notional:,.0f}" + (f" · capped by {a.capped_by}" if a.capped_by else ""))
    except RiskError as err:
        print(f"  ASET: REFUSED ({err})")
        return 3
    return 0


def cmd_arm(path: str) -> int:
    rc = cmd_check(path)
    if rc:
        print("not armed")
        return rc
    t = load(path, live_enabled=cfgmod.load().live_enabled)
    if not sys.stdin.isatty():
        print("arming needs a terminal: type the ticket id yourself")
        return 4
    typed = input(f"\nType the ticket id to ARM ({t.id}): ").strip()
    if typed != t.id:
        print("mismatch: not armed")
        return 5
    ARMED.mkdir(parents=True, exist_ok=True)
    shutil.copy(path, ARMED / f"{t.id}.toml")
    print(f"ARMED {t.id}. The runner (`python3 -m tm run`) picks it up.")
    return 0


def cmd_status() -> int:
    for f in sorted(ARMED.glob("*.toml")) if ARMED.exists() else []:
        st = STATE / f"{f.stem}.json"
        s = json.loads(st.read_text()) if st.exists() else {"state": "ARMED (runner not seen)"}
        print(f"{f.stem}: {s.get('state')} {s.get('detail', '')}")
    print("HALT is ON" if HALT.exists() else "HALT off")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tm")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for n in ("check", "arm"):
        sub.add_parser(n).add_argument("ticket")
    sub.add_parser("status")
    sub.add_parser("abort").add_argument("id")
    sub.add_parser("halt")
    sub.add_parser("unhalt")
    sub.add_parser("run")
    a = ap.parse_args(argv)
    HOME.mkdir(exist_ok=True)
    if a.cmd == "check":
        return cmd_check(a.ticket)
    if a.cmd == "arm":
        return cmd_arm(a.ticket)
    if a.cmd == "status":
        return cmd_status()
    if a.cmd == "abort":
        CMD.mkdir(parents=True, exist_ok=True)
        (CMD / f"abort-{a.id}").write_text(str(time.time()))
        print(f"abort requested for {a.id}")
        return 0
    if a.cmd == "halt":
        HALT.write_text(str(time.time()))
        print("HALT on: no new entries; resting stops stay")
        return 0
    if a.cmd == "unhalt":
        HALT.unlink(missing_ok=True)
        print("HALT off")
        return 0
    if a.cmd == "run":
        from .runner import run
        return run()
    return 1
