#!/usr/bin/env python3
"""Relief Gap: a gap up out of an oversold decline. Does the open hold, and is there a trade?

Setup (all thresholds are flags)
  Context  on the prior session D-1: close-to-close decline over the prior 10 sessions
           <= -(--decline) (default 8%) AND the D-1 close is within --near-low (2%) of the lowest
           close of the 20 sessions ending at D-1.
  Gap      the D 09:30 open is at least --gap (3%) above the D-1 close.  The premarket
           (04:00-09:29) high and low are recorded.
  Catalyst D is excluded when backtest/catalysts/calendar.json tags it an earnings reaction
           session (--include-earnings keeps them); every event is tagged with its class anyway.
  Hold     does the first 5-minute bar (09:30-09:35) close above the 09:30 open?  Also recorded:
           price above the open at 10:00 and at the close, and the close-to-open return.

Variant A "VWAP-hold long"
  Once the first 5-minute bar closes above the open, enter at the open of the bar after the first
  5-minute bar (09:30..10:25, so the fill is by 10:30) that closes above both the 09:30 open and
  the session VWAP (regular-hours VWAP; --vwap-pm starts it at 04:00).  Stop = min(opening-range
  low of the first 5-minute bar, premarket low), but never closer than --atr-mult (1.5) x ATR(14,
  true range) of the day's 5-minute bars including premarket, taken at the signal bar.  Exit at
  the stop (fill at the stop, or the minute's open when it gaps through) or on the --eod (15:55)
  bar close.  No target.  R = (exit - entry) / (entry - stop); MFE in the same units.

Variant B "FL"
  backtest_fl_week.run_day on 15-minute regular-hours bars warmed with 4 prior sessions
  (--rth-only form): first 9-EMA cross above the 34-SMA with bar volume > 1.5x the 20-bar
  average, entries 09:45-11:00, fill at the next bar's open, stop 0.75 x ATR(14), stop to entry
  after +0.5R, flat at the close.  --b-slip adds the per-side slip the FL scripts pay (default 0).

Baseline  close-to-open return on event days, and every statistic above repeated for the
          CONTROL group: gaps >= --gap on days whose context did NOT qualify.

Data: ~/market_data/{T}/{T}_{date}_minute.csv (Massive.com flat files, all sessions).  Daily
OHLC is built from the 09:30-16:00 minute bars; a session exists when such bars exist.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import backtest_fl_week as flw                                     # noqa: E402
from backtest_fl_week import RTH_CLOSE, RTH_OPEN, load_day, resample  # noqa: E402
from backtest_sma34_trend import day_bars, stats, trading_days, true_range_atr  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
TICKERS = ("AMD,BB,CRWD,DELL,DRI,GLND,GRML,IBIT,INTC,IONQ,IWM,META,MSTR,NVDA,QQQ,RKLB,SLV,SMCI,"
           "SPY,TSLA,USO,XLE,XOM")
CALENDAR = ROOT / "backtest/catalysts/calendar.json"

_DAILY: dict = {}       # (sym, day) -> session summary or None


def hm(b: dict) -> tuple[int, int]:
    return b["t"].hour, b["t"].minute


def hm_of(s: str) -> tuple[int, int]:
    t = datetime.strptime(s, "%H:%M")
    return t.hour, t.minute


def daily(sym: str, d: date) -> dict | None:
    """Session summary from the minute file: regular-hours OHLC and volume, premarket high/low/
    volume.  None when the day has no 09:30-16:00 bars.  Reads uncached: 18k files of minute
    dicts do not fit in memory, and only event days are read again."""
    key = (sym, d)
    if key not in _DAILY:
        bars = flw._load_day(sym, d)
        pm = [b for b in bars if hm(b) < RTH_OPEN]
        rth = [b for b in bars if RTH_OPEN <= hm(b) < RTH_CLOSE]
        _DAILY[key] = None if not rth else dict(
            d=d, o=rth[0]["o"], h=max(b["h"] for b in rth), lo=min(b["lo"] for b in rth), c=rth[-1]["c"],
            v=sum(b["v"] for b in rth), open_t=rth[0]["t"].strftime("%H:%M"),
            pm_h=max(b["h"] for b in pm) if pm else None, pm_lo=min(b["lo"] for b in pm) if pm else None,
            pm_v=sum(b["v"] for b in pm))
    return _DAILY[key]


def mean_true_range(bars: list[dict], upto: int) -> float:
    trs = [bars[0]["h"] - bars[0]["lo"]] + [
        max(b["h"] - b["lo"], abs(b["h"] - p["c"]), abs(b["lo"] - p["c"])) for p, b in zip(bars, bars[1:upto + 1])]
    return statistics.mean(trs[:upto + 1])


def open_tests(rth: list[dict], open_px: float) -> dict:
    f5 = resample(rth, 5)
    before10 = [b for b in rth if hm(b) < (10, 0)] or rth[:1]
    return {"hold_5m": f5[0]["c"] > open_px, "above_open_10:00": before10[-1]["c"] > open_px,
            "above_open_close": rth[-1]["c"] > open_px, "co_return": round(rth[-1]["c"] / open_px - 1, 5),
            "or_low": f5[0]["lo"], "or_high": f5[0]["h"], "day_high": max(b["h"] for b in rth),
            "day_low": min(b["lo"] for b in rth)}


def variant_a(ev: dict, bars_all: list[dict], rth: list[dict], a) -> dict | None:
    """VWAP-hold long.  Returns the trade, or None with no entry."""
    if not ev["hold_5m"]:
        return None
    open_px = ev["open"]
    f5 = resample(rth, 5)
    vwap5: dict = {}                               # 5-minute bar start -> VWAP at that bar's close
    pv = v = 0.0
    for m in (bars_all if a.vwap_pm else rth):
        pv += m["c"] * m["v"]; v += m["v"]
        if hm(m) >= RTH_OPEN:
            key = m["t"].replace(minute=m["t"].minute - m["t"].minute % 5, second=0, microsecond=0)
            vwap5[key] = pv / v if v else None
    sig = None
    for k, b in enumerate(f5):
        if hm(b) > a.last_sig_hm:
            break
        vw = vwap5.get(b["t"])
        if vw is not None and b["c"] > open_px and b["c"] > vw:
            sig = k
            break
    if sig is None or sig + 1 >= len(f5):
        return None
    all5 = resample(bars_all, 5)
    i5 = next(i for i, b in enumerate(all5) if b["t"] == f5[sig]["t"])
    atr = true_range_atr(all5)[i5] or mean_true_range(all5, i5)
    if not atr or atr <= 0:
        return None
    entry_t, entry = f5[sig + 1]["t"], f5[sig + 1]["o"]
    level = min(ev["or_low"], ev["pm_low"]) if ev["pm_low"] is not None else ev["or_low"]
    stop = min(level, entry - a.atr_mult * atr)
    dist = entry - stop
    if dist <= 0:
        return None
    mfe = 0.0
    exit_t = px = reason = None
    for m in rth:
        if m["t"] < entry_t:
            continue
        if m["lo"] <= stop:
            exit_t, px, reason = m["t"], min(stop, m["o"]), "stop"
            break
        mfe = max(mfe, m["h"] - entry)
        if hm(m) >= a.eod_hm:
            exit_t, px, reason = m["t"], m["c"], "eod"
            break
    if exit_t is None:
        exit_t, px, reason = rth[-1]["t"], rth[-1]["c"], "eod"
    return dict(entry_t=entry_t.strftime("%H:%M"), entry=round(entry, 4), stop=round(stop, 4),
                stop_src="atr" if stop < level else ("pm_low" if ev["pm_low"] is not None and ev["pm_low"] < ev["or_low"] else "or_low"),
                atr=round(atr, 4), exit_t=exit_t.strftime("%H:%M"), exit=round(px, 4), reason=reason,
                r=round((px - entry) / dist, 3), mfe_r=round(mfe / dist, 3))


def b_namespace(a) -> argparse.Namespace:
    return argparse.Namespace(gate="09:45", eod=a.eod, last_entry="11:00", risk=a.risk, max_shares=10 ** 9,
                              stop_floor_pct=0.0, atr_bars=1, stop_mult=0.75, size_mult=0.0, hold_bars=0,
                              first_cross_only=True, exit_on_opposite=False, trend_5m=False, bar_minutes=15,
                              vol_mult=1.5, be_after=0.5, side="LONG", partial=0.0, stop_slip=0.0,
                              allow_overnight=False, exit_ema9_close=0)


def variant_b(sym: str, d: date, wdays: list[date], widx: int, rth: list[dict], a) -> dict | None:
    bars15: list[dict] = []
    for dd in wdays[max(0, widx - 4):widx + 1]:
        bars15 += day_bars(sym, dd, True, 15)
    if len(bars15) < flw.MIN_BARS + 10:
        return None
    tr = flw.run_day(sym, bars15, b_namespace(a), d, None)
    if not tr:
        return None
    t = tr[0]
    dist = t["risk"]
    mfe = max([m["h"] - t["entry"] for m in rth if t["entry_t"] <= m["t"] < t["exit_t"]] or [0.0])
    return dict(entry_t=t["entry_t"].strftime("%H:%M"), entry=round(t["entry"], 4),
                stop=round(t["entry"] - dist, 4), atr=round(t["atr"], 4), exit_t=t["exit_t"].strftime("%H:%M"),
                exit=round(t["exit"], 4), reason=t["why"], r=round(t["pnl"] / (t["qty"] * dist), 3),
                mfe_r=round(mfe / dist, 3))


def scan(sym: str, wdays: list[date], start: date, end: date, cal: dict, a) -> tuple[list[dict], list[dict], Counter]:
    """(events, controls, skip counter) for one ticker."""
    S = [x for x in (daily(sym, d) for d in wdays) if x]
    events, controls, skips = [], [], Counter()
    for i in range(21, len(S)):
        cur, prev = S[i], S[i - 1]
        if not (start <= cur["d"] <= end):
            continue
        gap = cur["o"] / prev["c"] - 1
        if gap < a.gap:
            continue
        decline10 = prev["c"] / S[i - 11]["c"] - 1
        near_low = prev["c"] / min(S[k]["c"] for k in range(i - 20, i)) - 1
        context = decline10 <= -a.decline and near_low <= a.near_low
        catalyst = cal.get(sym, {}).get(cur["d"].isoformat(), "none")
        if catalyst == "earnings" and not a.include_earnings:
            skips["earnings " + ("event" if context else "control")] += 1
            continue
        bars_all = load_day(sym, cur["d"])
        rth = [b for b in bars_all if RTH_OPEN <= hm(b) < RTH_CLOSE]
        ev = dict(sym=sym, day=cur["d"].isoformat(), open_t=cur["open_t"], pm_high=cur["pm_h"], pm_low=cur["pm_lo"],
                  pm_vol=cur["pm_v"], open=cur["o"], prev_close=prev["c"], gap_pct=round(gap, 5),
                  decline10=round(decline10, 5), near_low_pct=round(near_low, 5), catalyst=catalyst,
                  context=context)
        ev.update(open_tests(rth, cur["o"]))
        ev["A"] = variant_a(ev, bars_all, rth, a)
        ev["B"] = variant_b(sym, cur["d"], wdays, wdays.index(cur["d"]), rth, a)
        (events if context else controls).append(ev)
    return events, controls, skips


def r_stats(evs: list[dict], var: str, risk: float, n_days: int) -> dict:
    """Trade statistics for variant `var` over events, in R.  Reuses stats() with pnl = R x risk."""
    tr = [dict(pnl=e[var]["r"] * risk, r_plan=e[var]["r"], day=e["day"]) for e in evs if e.get(var)]
    s = stats(tr, risk, n_days)
    wins = [t["r_plan"] for t in tr if t["r_plan"] > 0]
    losses = [t["r_plan"] for t in tr if t["r_plan"] < 0]
    # a breakeven stop (variant B) exits at exactly 0R: a scratch, neither win nor loss
    s.update(wins=len(wins), losses=len(losses), scratch=len(tr) - len(wins) - len(losses),
             avg_win=statistics.mean(wins) if wins else 0.0, avg_loss=statistics.mean(losses) if losses else 0.0,
             mfe=statistics.mean(e[var]["mfe_r"] for e in evs if e.get(var)) if tr else 0.0,
             stops=sum(1 for e in evs if e.get(var) and e[var]["reason"] == "stop"))
    s.pop("pnl", None)
    return s


def rate(evs: list[dict], key: str) -> float:
    return sum(1 for e in evs if e[key]) / len(evs) if evs else 0.0


def group_summary(evs: list[dict], risk: float, n_days: int, years: dict[str, int]) -> dict:
    co = [e["co_return"] for e in evs]
    out = dict(n=len(evs), hold_5m=rate(evs, "hold_5m"), above_open_10=rate(evs, "above_open_10:00"),
               above_open_close=rate(evs, "above_open_close"),
               co_return_mean=statistics.mean(co) if co else 0.0, co_return_median=statistics.median(co) if co else 0.0,
               co_return_if_hold=statistics.mean([e["co_return"] for e in evs if e["hold_5m"]] or [0.0]),
               co_return_if_fail=statistics.mean([e["co_return"] for e in evs if not e["hold_5m"]] or [0.0]),
               by_ticker=dict(sorted(Counter(e["sym"] for e in evs).items())),
               by_year=dict(sorted(Counter(e["day"][:4] for e in evs).items())),
               by_catalyst=dict(sorted(Counter(e["catalyst"] for e in evs).items())),
               A=r_stats(evs, "A", risk, n_days), B=r_stats(evs, "B", risk, n_days))
    for var in "AB":
        out[var]["by_year"] = {y: r_stats([e for e in evs if e["day"][:4] == y], var, risk, years[y]) for y in sorted(years)}
    return out


def tline(label: str, s: dict) -> str:
    return (f"{label:<34} trades {s['n']:>4}  wr {s['wr'] * 100:5.1f}%  R {s['r']:>+7.1f}  /trade {s['per']:>+6.3f}R"
            f"  w/s/l {s['wins']}/{s['scratch']}/{s['losses']}  avg win {s['avg_win']:>+5.2f}  avg loss {s['avg_loss']:>+5.2f}"
            f"  maxDD {s['dd']:>5.1f}R  mfe {s['mfe']:>4.2f}R")


def gline(label: str, g: dict) -> str:
    return (f"{label:<34} events {g['n']:>4}  hold5m {g['hold_5m'] * 100:5.1f}%  >open@10:00 {g['above_open_10'] * 100:5.1f}%"
            f"  >open@close {g['above_open_close'] * 100:5.1f}%  c/o mean {g['co_return_mean'] * 100:+5.2f}%"
            f"  median {g['co_return_median'] * 100:+5.2f}%  (hold {g['co_return_if_hold'] * 100:+5.2f}% / fail {g['co_return_if_fail'] * 100:+5.2f}%)")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", default="2023-09-25")
    ap.add_argument("--end", default="2026-09-25")
    ap.add_argument("--tickers", default=TICKERS, help="comma list")
    ap.add_argument("--decline", type=float, default=0.08, help="min 10-session close-to-close decline into D-1")
    ap.add_argument("--near-low", type=float, default=0.02, help="D-1 close within this of the 20-session low close")
    ap.add_argument("--gap", type=float, default=0.03, help="min open gap vs the D-1 close")
    ap.add_argument("--include-earnings", action="store_true", help="keep earnings reaction sessions")
    ap.add_argument("--atr-mult", type=float, default=1.5, help="variant A: minimum stop distance in 5m ATR(14)")
    ap.add_argument("--last-sig", default="10:25", help="variant A: last 5-minute bar start that may signal")
    ap.add_argument("--vwap-pm", action="store_true", help="variant A: VWAP from 04:00 instead of 09:30")
    ap.add_argument("--b-slip", type=float, default=0.0, help="variant B: per-side slip (FL scripts pay 0.15)")
    ap.add_argument("--eod", default="15:55")
    ap.add_argument("--risk", type=float, default=75.0, help="1R in dollars; output is in R")
    ap.add_argument("--json", default=str(ROOT / "backtest/results/relief_gap.json"), help="results file ('' = none)")
    ap.add_argument("--quiet", action="store_true", help="TOTAL lines only")
    a = ap.parse_args()
    a.eod_hm, a.last_sig_hm = hm_of(a.eod), hm_of(a.last_sig)
    flw.SLIP = a.b_slip

    cal = json.loads(CALENDAR.read_text()) if CALENDAR.exists() else {}
    syms = [s.strip().upper() for s in a.tickers.split(",") if s.strip()]
    start, end = date.fromisoformat(a.start), date.fromisoformat(a.end)
    wdays = trading_days(start - timedelta(days=60), end)
    years = Counter(d.isoformat()[:4] for d in wdays if d >= start)
    n_days = sum(years.values())

    events, controls, skips = [], [], Counter()
    for s in syms:
        ev, co, sk = scan(s, wdays, start, end, cal, a)
        events += ev; controls += co; skips += sk
        if not a.quiet:
            print(f"  {s:<5} sessions scanned, events {len(ev):>3}  controls {len(co):>4}", file=sys.stderr)
    for lst in (events, controls):
        lst.sort(key=lambda e: (e["day"], e["sym"]))

    E = group_summary(events, a.risk, n_days, years)
    C = group_summary(controls, a.risk, n_days, years)
    print(tline(f"TOTAL A VWAP-hold {a.start}..{a.end}", E["A"]))
    print(tline(f"TOTAL B FL {a.start}..{a.end}", E["B"]))
    if not a.quiet:
        print(f"\nevents {len(events)} (oversold context + gap >= {a.gap:.0%}), controls {len(controls)} (gap only), "
              f"earnings sessions excluded: {dict(skips)}")
        print(gline("EVENTS do-nothing", E)); print(gline("CONTROL do-nothing", C))
        print(tline("CONTROL A VWAP-hold", C["A"])); print(tline("CONTROL B FL", C["B"]))
        for var in "AB":
            print(f"\nvariant {var} by year (events / control)")
            for y in sorted(years):
                print(tline(f"  {y} events", E[var]["by_year"][y])); print(tline(f"  {y} control", C[var]["by_year"][y]))
        print("\nevents by ticker: " + "  ".join(f"{k} {v}" for k, v in E["by_ticker"].items()))
        print("events by year:   " + "  ".join(f"{k} {v}" for k, v in E["by_year"].items()))
        print("events by catalyst: " + "  ".join(f"{k} {v}" for k, v in E["by_catalyst"].items()))
        print("control by ticker: " + "  ".join(f"{k} {v}" for k, v in C["by_ticker"].items()))
        print("\nevent list (sym day gap decline10 nearlow cat hold A_r B_r)")
        for e in events:
            print(f"  {e['sym']:<5} {e['day']} gap {e['gap_pct'] * 100:+5.1f}% d10 {e['decline10'] * 100:+5.1f}% "
                  f"nl {e['near_low_pct'] * 100:4.1f}% {e['catalyst']:<8} hold {'Y' if e['hold_5m'] else 'n'} "
                  f"c/o {e['co_return'] * 100:+5.1f}%  A {e['A']['r'] if e['A'] else '   -':>6}  B {e['B']['r'] if e['B'] else '   -':>6}")
    if a.json:
        params = {k: v for k, v in vars(a).items() if k not in ("eod_hm", "last_sig_hm")}
        params["tickers"] = syms
        Path(a.json).parent.mkdir(parents=True, exist_ok=True)
        Path(a.json).write_text(json.dumps(dict(params=params, generated=date.today().isoformat(),
                                                skips=dict(skips), events=events, control=controls,
                                                summary=dict(events=E, control=C)), indent=1, default=str))
        if not a.quiet:
            print(f"\nwrote {a.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
