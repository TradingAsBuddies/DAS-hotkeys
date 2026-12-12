#!/usr/bin/env python3
"""Hitchhiker scalp, short side, on 2-minute bars built from 1-minute flat files.

Rule under test (the montage3 walk-through of 2026-11-22, shorts only)
  Entry    Price under the 9-EMA, and ATR(14) turns up: ATR fell into the last 2-minute bar
           close and ATR including the forming bar is now above that close. Checked at each
           1-minute close inside the forming bar. Filled at the NEXT minute's open, less
           --slip, so no price from the signal minute is used.
  Stop     entry + 1 x ATR (the forming-bar ATR at the signal). A stop fills at the worse of
           the stop price and the minute's open, plus --slip.
  Targets  At the first 2-minute close after entry where ATR is lower than the close before
           AND price is below the entry: thirds at 1R, 2R, 3R. A target fills at its price.
           With --targets-rth (default) they only work 09:30-16:00, like DAS range orders.
  Time     Flat --hold minutes after entry, at that minute's close plus --slip.
  One trade at a time. A minute that touches both stop and target counts as the stop.

ATR here is the mean true range of the last 14 two-minute bars. Whether the DAS ATR(14) study
is computed the same way has not been checked, so entries will not match a DAS chart bar for bar.

Data: ~/market_data/{T}/{T}_{date}_minute.csv (Massive.com flat files, fetch_flatfiles.sh).
Results are in R (1R = entry to stop). No commissions or locate fees.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import date, datetime, time, timedelta
from pathlib import Path

from backtest_fl_week import load_day, resample

RTH = (time(9, 30), time(16, 0))
SESSIONS = {"rth": RTH, "pre": (time(4, 0), time(9, 30)), "all": (time(4, 0), time(20, 0))}


def true_ranges(bars: list[dict]) -> list[float]:
    return [bars[0]["h"] - bars[0]["lo"]] + [
        max(b["h"] - b["lo"], abs(b["h"] - p["c"]), abs(b["lo"] - p["c"])) for p, b in zip(bars, bars[1:])]


def run_day(sym: str, day: date, hold: int, a) -> list[dict]:
    mins = load_day(sym, day)
    if len(mins) < 60:
        return []
    lo_t, hi_t = SESSIONS[a.session]       # hi_t: flat by here
    in_lo = time.fromisoformat(a.entry_from) if a.entry_from else lo_t
    in_hi = time.fromisoformat(a.entry_to) if a.entry_to else hi_t
    two = resample([dict(m) for m in mins], 2)
    idx = {b["t"]: i for i, b in enumerate(two)}
    tr = true_ranges(two)
    atr: list = [None] * len(two)             # atr[i]: 14 completed bars ending at i
    for i in range(13, len(two)):
        atr[i] = sum(tr[i - 13:i + 1]) / 14
    ema: list = [None] * len(two)
    if len(two) >= 9:
        e = sum(b["c"] for b in two[:9]) / 9
        ema[8] = e
        for i in range(9, len(two)):
            e = two[i]["c"] * 0.2 + e * 0.8
            ema[i] = e

    trades, pos, pending = [], None, None
    pv = vol = 0.0                            # session VWAP from 09:30, typical price
    part: dict | None = None                  # the forming 2-minute bar, from minutes so far
    for k, m in enumerate(mins):
        t = m["t"]
        j = idx[t.replace(minute=t.minute - t.minute % 2, second=0, microsecond=0)]
        first = part is None or part["j"] != j
        part = dict(j=j, h=m["h"], lo=m["lo"]) if first else dict(j=j, h=max(part["h"], m["h"]), lo=min(part["lo"], m["lo"]))
        in_rth = RTH[0] <= t.time() < RTH[1]
        if in_rth:
            pv += (m["h"] + m["lo"] + m["c"]) / 3 * m["v"]
            vol += m["v"]

        if pending and pos is None:           # fill the entry at this minute's open
            entry = m["o"] - a.slip
            pos = dict(t=t, entry=entry, stop=round(entry + pending, 2), r=pending, left=3, got=0.0,
                       armed=False, best=entry, worst=entry, j=j)
        pending = None

        if pos:
            pos["best"], pos["worst"] = min(pos["best"], m["lo"]), max(pos["worst"], m["h"])
            done = None
            if m["h"] >= pos["stop"]:
                px = max(pos["stop"], m["o"]) + a.slip
                done = ("stop", px)
            else:
                if pos["armed"] and (in_rth or not a.targets_rth):
                    while pos["left"] and m["lo"] <= pos["entry"] - (4 - pos["left"]) * pos["r"]:
                        pos["got"] += (4 - pos["left"]) / 3          # a third at nR
                        pos["left"] -= 1
                if pos["left"] == 0:
                    done = ("target", None)
                elif t - pos["t"] >= timedelta(minutes=hold) or k == len(mins) - 1 or t.time() >= hi_t:
                    done = ("time", m["c"] + a.slip)
            if done:
                if done[1] is not None:
                    pos["got"] += pos["left"] / 3 * (pos["entry"] - done[1]) / pos["r"]
                trades.append(dict(day=day.isoformat(), t=pos["t"].strftime("%H:%M"), entry=round(pos["entry"], 2),
                                   r=round(pos["r"], 2), result_r=round(pos["got"], 3), exit=done[0],
                                   thirds=3 - pos["left"], mfe_r=round((pos["entry"] - pos["best"]) / pos["r"], 2),
                                   mae_r=round((pos["entry"] - pos["worst"]) / pos["r"], 2),
                                   held=int((t - pos["t"]).total_seconds() // 60), rth=RTH[0] <= pos["t"].time() < RTH[1]))
                pos = None
            elif not pos["armed"] and t.minute % 2 == 1 and j > pos["j"] and atr[j] and atr[j - 1]:
                # this minute closes 2-minute bar j: arm targets if ATR fell and the trade is in profit
                if atr[j] < atr[j - 1] and m["c"] < pos["entry"]:
                    pos["armed"] = True
            continue

        nxt = (t + timedelta(minutes=1)).time()        # the entry fills on the next minute
        if not (in_lo <= t.time() and nxt < in_hi) or j < 15 or atr[j - 1] is None or atr[j - 2] is None or ema[j - 1] is None:
            continue
        tr_part = max(part["h"] - part["lo"], abs(part["h"] - two[j - 1]["c"]), abs(part["lo"] - two[j - 1]["c"]))
        atr_now = (sum(tr[j - 13:j]) + tr_part) / 14
        ema_now = m["c"] * 0.2 + ema[j - 1] * 0.8
        if a.avoid_round:
            # Operator, 2026-11-22: a short just under a round number is shorting into its
            # defenders ("599.48 is a guaranteed loser"). Skip a short when the next round
            # number above is within --avoid-round ATRs.
            step = a.round_step or (10.0 if m["c"] >= 200 else 5.0 if m["c"] >= 50 else 1.0)
            above = (int(m["c"] // step) + 1) * step
            if above - m["c"] <= a.avoid_round * atr_now:
                continue
        if a.vol_mult or a.tight:
            # Volume against the 20 bars before, and how tight the last 5 bars were.
            base = [b["v"] for b in two[max(0, j - 25):j - 5]]
            win = two[j - 5:j]
            if not base or len(win) < 5:
                continue
            vr = (sum(b["v"] for b in win) / 5) / (sum(base) / len(base) or 1)
            width = (max(b["h"] for b in win) - min(b["lo"] for b in win)) / atr[j - 1]
            if a.vol_mult and vr < a.vol_mult:
                continue
            if a.tight and width > a.tight:
                continue
        if a.round_res:
            # A round number just overhead that price has tested and not broken: the level is
            # the next multiple of --round-step above price, within --round-res ATRs; some bar
            # in the last 10 came within a quarter ATR of it and none closed above it.
            step = a.round_step or (10.0 if m["c"] >= 200 else 5.0 if m["c"] >= 50 else 1.0)
            level = (int(m["c"] // step) + 1) * step
            recent = two[max(0, j - 10):j] + [dict(h=part["h"], c=m["c"])]
            tested = max(b["h"] for b in recent) >= level - 0.25 * atr_now
            held = all(b["c"] < level for b in recent)
            if not (level - m["c"] <= a.round_res * atr_now and tested and held):
                continue
        if a.below_vwap and not (vol and m["c"] < pv / vol):
            continue
        if a.ema_falling and not (ema[j - 2] is not None and ema[j - 1] < ema[j - 2] and ema_now < ema[j - 1]):
            continue
        if atr[j - 1] <= atr[j - 2] and atr_now > atr[j - 1] and m["c"] < ema_now and atr_now >= a.min_r:
            pending = atr_now                 # stop distance; filled next minute
    return trades


def stats(tr: list[dict]) -> dict:
    n = len(tr)
    if not n:
        return dict(trades=0)
    res = [t["result_r"] for t in tr]
    wins = [x for x in res if x > 0]
    losses = [x for x in res if x < 0]
    return dict(trades=n, net_r=round(sum(res), 1), avg_r=round(sum(res) / n, 3),
                win_pct=round(100 * len(wins) / n, 1),
                avg_win=round(sum(wins) / len(wins), 2) if wins else 0, avg_loss=round(sum(losses) / len(losses), 2) if losses else 0,
                reached_1r_pct=round(100 * sum(1 for t in tr if t["mfe_r"] >= 1) / n, 1),
                avg_mfe_r=round(sum(t["mfe_r"] for t in tr) / n, 2),
                exits=dict(Counter(t["exit"] for t in tr)), worst_r=min(res))


def line(label: str, s: dict) -> str:
    if not s["trades"]:
        return f"{label:26} no trades"
    return (f"{label:26} n {s['trades']:5}  net {s['net_r']:+8.1f}R  avg {s['avg_r']:+.3f}R  win {s['win_pct']:5.1f}%  "
            f"avgW {s['avg_win']:+.2f} avgL {s['avg_loss']:+.2f}  hit1R {s['reached_1r_pct']:5.1f}%  mfe {s['avg_mfe_r']:.2f}R  {s['exits']}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--symbol", default="MU")
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--hold", default="5,10", help="minutes in the trade; a comma list runs each")
    ap.add_argument("--session", choices=sorted(SESSIONS), default="rth", help="when entries are allowed")
    ap.add_argument("--entry-from", help="HH:MM, earliest entry (default: session start)")
    ap.add_argument("--entry-to", help="HH:MM, no entries from here on (default: session end)")
    ap.add_argument("--buckets", action="store_true", help="also print results by half hour of entry")
    ap.add_argument("--avoid-round", type=float, default=0, help="skip a short within this many ATRs under a round number (0 = off)")
    ap.add_argument("--vol-mult", type=float, default=0, help="last 5 bars must average this many times the volume of the 20 before (0 = off)")
    ap.add_argument("--tight", type=float, default=0, help="last 5 bars must span no more than this many ATRs: a consolidation (0 = off)")
    ap.add_argument("--round-res", type=float, default=0, help="only short within this many ATRs under a round number that was tested and held (0 = off)")
    ap.add_argument("--round-step", type=float, default=0, help="round-number spacing; 0 = 10 above $200, 5 above $50, else 1")
    ap.add_argument("--below-vwap", action="store_true", help="only short below the session VWAP (from 09:30)")
    ap.add_argument("--ema-falling", action="store_true", help="only short while the 9-EMA is falling")
    ap.add_argument("--slip", type=float, default=0.05, help="per share, against you, on entry, stop and time exit")
    ap.add_argument("--min-r", type=float, default=0.05, help="skip entries whose stop distance is smaller")
    ap.add_argument("--targets-rth", action=argparse.BooleanOptionalAction, default=True)
    ap.add_argument("--out")
    a = ap.parse_args()
    d, end, days = date.fromisoformat(a.start), date.fromisoformat(a.end), []
    while d <= end:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    report = {}
    for hold in [int(x) for x in a.hold.split(",")]:
        tr, n_days = [], 0
        for day in days:
            got = run_day(a.symbol, day, hold, a)
            n_days += bool(load_day(a.symbol, day))
            tr += got
        print(f"\n{a.symbol} {a.start}..{a.end}  {n_days} days with data  session {a.session}  hold {hold} min  slip {a.slip}")
        print(line("all", stats(tr)))
        for lab, f in (("09:30-10:30", lambda t: "09:30" <= t["t"] < "10:30"), ("10:30-15:00", lambda t: "10:30" <= t["t"] < "15:00"),
                       ("15:00-16:00", lambda t: "15:00" <= t["t"] < "16:00"), ("outside RTH", lambda t: not t["rth"])):
            sub = [t for t in tr if f(t)]
            if sub:
                print(line("  " + lab, stats(sub)))
        if a.buckets:
            for h in range(4, 20):
                for mm in (0, 30):
                    lo, hi = f"{h:02d}:{mm:02d}", f"{h + (mm == 30):02d}:{(mm + 30) % 60:02d}"
                    sub = [t for t in tr if lo <= t["t"] < hi]
                    if sub:
                        print(line(f"  {lo}-{hi}", stats(sub)))
        report[f"hold_{hold}"] = dict(stats=stats(tr), days=n_days, trades=tr)
    if a.out:
        Path(a.out).write_text(json.dumps(dict(args=vars(a), report=report), indent=1))
        print(f"\nwrote {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
