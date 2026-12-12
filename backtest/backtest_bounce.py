#!/usr/bin/env python3
"""Failed-bounce continuation ("bouncy ball") on 2-minute bars, regular hours only.

What the 2026-11-22 replay session suggested, turned into one testable rule:
  Trend    SHORT only below the session VWAP and below the day's open (LONG: mirror).
  Leg      price makes a new session low.
  Bounce   it then lifts at least --bounce ATRs off that low without making a new low...
  Trigger  ...and a 2-minute bar closes under the low of the bar before it, no more than
           --max-age bars after the low. Entry at the next minute's open, less --slip.
  Stop     the high of the bounce plus a nickel: structure, not arithmetic. The position is
           sized from that distance, so 1R is entry to stop. Skipped when that distance is
           under --min-r or over --max-r ATRs.
  Targets  thirds at 1R, 2R, 3R, working from the entry (--targets entry) or not at all.
  --be     after 1R fills, the stop on the rest moves to the entry price.
  Time     flat --hold minutes after entry (0 = hold to --eod). No entry before --gate or
           after --last. Flat at --eod.
  --room   skip when the next round number beyond the entry is closer than this many R
           (a short just above 600 has 600 in the way of its target).
  --pause  after this many stop-outs in a row, no more entries that day.

A minute that touches both stop and a target counts as the stop. Results in R; --slip is
charged per share on entry, stop and time exit. No commissions or borrow.
Data: ~/market_data/{T}/{T}_{date}_minute.csv (Massive.com flat files).
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import date, time, timedelta
from pathlib import Path

from backtest_fl_week import load_day, resample


def run_day(sym: str, day: date, a) -> list[dict]:
    mins = load_day(sym, day, True)
    if len(mins) < 120:
        return []
    two = resample([dict(m) for m in mins], 2)
    n = len(two)
    tr = [two[0]["h"] - two[0]["lo"]] + [max(b["h"] - b["lo"], abs(b["h"] - p["c"]), abs(b["lo"] - p["c"])) for p, b in zip(two, two[1:])]
    atr = [None] * n
    for i in range(13, n):
        atr[i] = sum(tr[i - 13:i + 1]) / 14
    vwap, pv, vol = [0.0] * n, 0.0, 0.0
    for i, b in enumerate(two):
        pv += (b["h"] + b["lo"] + b["c"]) / 3 * b["v"]
        vol += b["v"]
        vwap[i] = pv / vol if vol else b["c"]
    day_open = two[0]["o"]
    first_min = {}                                    # 2-minute bar start -> index of its first minute
    for k, m in enumerate(mins):
        first_min.setdefault(m["t"].replace(minute=m["t"].minute - m["t"].minute % 2), k)
    gate, last, eod = (time.fromisoformat(x) for x in (a.gate, a.last, a.eod))
    sides = ["SHORT", "LONG"] if a.side == "both" else [a.side.upper()]

    trades, free_from, losses = [], 0, 0
    ext = {"SHORT": (two[0]["lo"], 0), "LONG": (two[0]["h"], 0)}      # session extreme and its bar
    for j in range(1, n - 1):
        b, p = two[j], two[j - 1]
        for side in sides:
            sg = -1 if side == "SHORT" else 1
            e_px, e_j = ext[side]
            new_ext = b["lo"] < e_px if side == "SHORT" else b["h"] > e_px
            if new_ext:
                ext[side] = (b["lo"] if side == "SHORT" else b["h"], j)
                continue
            if j < free_from or atr[j] is None or j - e_j > a.max_age or j - e_j < 2 or losses >= a.pause:
                continue
            t_bar = b["t"].time()
            if not (gate <= t_bar < last):
                continue
            leg = two[e_j + 1:j + 1]                                   # bars since the extreme
            far = max(x["h"] for x in leg) if side == "SHORT" else min(x["lo"] for x in leg)
            if abs(far - e_px) < a.bounce * atr[j]:
                continue
            broke = b["c"] < p["lo"] if side == "SHORT" else b["c"] > p["h"]
            trend = (b["c"] < vwap[j] and b["c"] < day_open) if side == "SHORT" else (b["c"] > vwap[j] and b["c"] > day_open)
            if not broke or (a.trend and not trend):
                continue
            k = first_min.get(two[j + 1]["t"])
            if k is None:
                continue
            entry = mins[k]["o"] + sg * a.slip
            stop = far - sg * 0.05
            r = abs(stop - entry)
            if not (a.min_r * atr[j] <= r <= a.max_r * atr[j]) or (stop - entry) * sg >= 0:
                continue
            if a.room:
                step = a.round_step or (10.0 if entry >= 200 else 5.0 if entry >= 50 else 1.0)
                lvl = (entry // step) * step if side == "SHORT" else (entry // step + 1) * step
                if abs(entry - lvl) < a.room * r and abs(entry - lvl) > 0.02:
                    continue
            # ---- manage on 1-minute bars ----
            left, got, best, worst, cur_stop, reason, t0 = 3, 0.0, entry, entry, stop, None, mins[k]["t"]
            for m in mins[k:]:
                hi, lo = m["h"], m["lo"]
                best = min(best, lo) if side == "SHORT" else max(best, hi)
                worst = max(worst, hi) if side == "SHORT" else min(worst, lo)
                hit_stop = hi >= cur_stop if side == "SHORT" else lo <= cur_stop
                if hit_stop:
                    px = (max(cur_stop, m["o"]) if side == "SHORT" else min(cur_stop, m["o"])) - sg * a.slip
                    got += left / 3 * sg * (px - entry) / r
                    reason, left = ("stop" if cur_stop == stop else "breakeven"), 0
                    break
                if a.targets == "entry":
                    while left and ((lo <= entry - (4 - left) * r) if side == "SHORT" else (hi >= entry + (4 - left) * r)):
                        got += (4 - left) / 3
                        left -= 1
                        if a.be and left == 2:
                            cur_stop = entry
                    if left == 0:
                        reason = "target"
                        break
                held = (m["t"] - t0).total_seconds() / 60
                if (a.hold and held >= a.hold) or m["t"].time() >= eod or m is mins[-1]:
                    px = m["c"] - sg * a.slip
                    got += left / 3 * sg * (px - entry) / r
                    reason, left = "time", 0
                    break
            exit_t = m["t"]
            trades.append(dict(day=day.isoformat(), t=t0.strftime("%H:%M"), side=side, entry=round(entry, 2), r=round(r, 2),
                               r_atr=round(r / atr[j], 2), result_r=round(got, 3), exit=reason,
                               mfe_r=round(abs(best - entry) / r, 2), held=int((exit_t - t0).total_seconds() // 60)))
            losses = losses + 1 if reason == "stop" else 0
            free_from = next((i for i in range(j + 1, n) if two[i]["t"] > exit_t), n)
            ext[side] = (b["lo"] if side == "SHORT" else b["h"], j)        # need a fresh leg next time
            break
    return trades


def stats(tr: list[dict]) -> dict:
    n = len(tr)
    if not n:
        return dict(trades=0)
    res = [t["result_r"] for t in tr]
    w = [x for x in res if x > 0]
    lo = [x for x in res if x < 0]
    return dict(trades=n, net_r=round(sum(res), 1), avg_r=round(sum(res) / n, 3), win_pct=round(100 * len(w) / n, 1),
                avg_win=round(sum(w) / len(w), 2) if w else 0, avg_loss=round(sum(lo) / len(lo), 2) if lo else 0,
                hit1r=round(100 * sum(t["mfe_r"] >= 1 for t in tr) / n, 1), exits=dict(Counter(t["exit"] for t in tr)),
                avg_stop_atr=round(sum(t["r_atr"] for t in tr) / n, 2))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--symbols", default="NVDA,AMD,TSLA,META,MSTR,SMCI")
    ap.add_argument("--start", default="2023-09-25")
    ap.add_argument("--end", default="2026-11-20")
    ap.add_argument("--side", choices=["short", "long", "both"], default="short")
    ap.add_argument("--bounce", type=float, default=1.0)
    ap.add_argument("--max-age", type=int, default=15)
    ap.add_argument("--min-r", type=float, default=0.5)
    ap.add_argument("--max-r", type=float, default=3.0)
    ap.add_argument("--targets", choices=["entry", "none"], default="entry")
    ap.add_argument("--be", action="store_true")
    ap.add_argument("--hold", type=int, default=0)
    ap.add_argument("--trend", action=argparse.BooleanOptionalAction, default=True)
    ap.add_argument("--room", type=float, default=0)
    ap.add_argument("--round-step", type=float, default=0)
    ap.add_argument("--pause", type=int, default=99)
    ap.add_argument("--gate", default="09:45")
    ap.add_argument("--last", default="15:30")
    ap.add_argument("--eod", default="15:55")
    ap.add_argument("--slip", type=float, default=0.05)
    ap.add_argument("--out")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    d, end, days = date.fromisoformat(a.start), date.fromisoformat(a.end), []
    while d <= end:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    allt, rep = [], {}
    for sym in a.symbols.split(","):
        tr = [t for day in days for t in run_day(sym, day, a)]
        s = stats(tr)
        rep[sym] = s
        allt += tr
        if not a.quiet and s["trades"]:
            print(f"{sym:5} n {s['trades']:5} avg {s['avg_r']:+.3f}R net {s['net_r']:+8.1f}R win {s['win_pct']:5.1f}% W {s['avg_win']:+.2f} L {s['avg_loss']:+.2f} hit1R {s['hit1r']:5.1f}% stop {s['avg_stop_atr']:.2f}ATR {s['exits']}")
    s = stats(allt)
    pos = sum(1 for v in rep.values() if v.get("trades") and v["avg_r"] > 0)
    print(f"ALL   n {s['trades']:5} avg {s['avg_r']:+.3f}R net {s['net_r']:+8.1f}R win {s['win_pct']:5.1f}% W {s['avg_win']:+.2f} L {s['avg_loss']:+.2f} hit1R {s['hit1r']:5.1f}%  symbols positive {pos}/{len(rep)}")
    if a.out:
        Path(a.out).write_text(json.dumps(dict(args=vars(a), stats=rep, all=s), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
