# Trade Manager (`tm`)

Status: **built and unit-tested (62 tests); the order path is UNVERIFIED on DAS.** Paper only.
Operator decision 2026-11-17. The trade is identified with the AI; a deterministic process executes it.
**The AI never arms and never runs the manager.**

## Flow
```
ticket.toml ──tm check──▶ conditions + ASET (read-only, watch login)
            ──tm arm────▶ operator types the ticket id ▶ ~/.tm/armed/
tm run (operator) ──▶ order login (TR4425 only) ▶ bars/quotes ▶ engine ▶ NEWORDER/CANCEL/REPLACE
```

## Ticket
TOML; see `tm/examples/example-orb-reclaim-long.toml`.
- **Times:** written in **ET** (exchange time; operator decision D-20, 2026-11-18). A CT-era time such as an 08:45 start is refused as premarket, never shifted.
- **Required:** id, date, symbol, side (LONG/SHORT), account (SIM; LIVE is refused), a window with a kill time, flat_by, at least one condition, `[risk]` and `[exit]`.
- **Conditions** (a closed list):
  - `orb_break` (minutes, edge)
  - `reclaim` (close above a level)
  - `lose` (close below a level)
  - `close_hold` (closed N-min bar beyond a level, inside the window)
  - `filter` (another symbol's last vs a value)
  - `vision_not` (Market Vision verdicts that block; a missing read blocks by default)
  - `time_after`

## ASET (`tm/risk.py`)
- stop = `atr_mult × ATR(atr_len)` on `atr_bars`-minute bars at the trigger.
- shares = ⌊R ÷ stop⌋, with R per account read from the PREFERENCES R-CONFIG table (`tm/config.py`).
- Notional is capped by buying power.
- **No ATR, no entry.** Under `min_shares` (default 3), the ticket can't trade.

## Engine (`tm/engine.py`, pure)
`ARMED → ENTRY_SENT → FILLED → PROTECTED → CLOSED`. The side exits are EXPIRED, MISSED, REJECTED, ABORTED, and FLATTENING → FLATTENED.
- **Entry:** only when every condition is true on a completed bar inside [start, kill). It goes out as a marketable limit (ask + 0.15 / bid − 0.15). With HALT set, no quote, no ATR or a refused size, the ticket stays ARMED with a note.
- **Stop:** every fill gets a `STOPMKT` for the filled quantity, resized on partial fills.
  - No accepted stop within `stop_ack_s` (10 s) means **NOSTOP → flatten** (constitution §1.3).
- **Targets:** limit orders, sent once the stop rests. Any exit cancels the other side. This is a software OCO, because `NEWORDER` has no native bracket.
- **Breakeven:** once, at `breakeven_after`.
- **Time limits:** `flat_by` flattens. An unfilled entry is cancelled after `entry_timeout_s` (15 s).
- **Log:** every action and note goes to `docs/forward-tests/tm-YYYY-MM-DD.jsonl`, with the ticket id.

## Supervisor (`tm/runner.py`)
- **Login:**
  - Order-capable login (flag 0), and only when `DAS_ACCOUNT == TR4425`. There is **no override** in this phase.
  - Second guard: buying power must be at least 250,000. The paper account drifts from 500,000; the live account is well below the floor.
- **Before starting:** skips any ticket whose symbol already has a position (`POSREFRESH`). One ticket per symbol.
- **Data:** bars come from `SB SYM MINCHART … LATEST 1` every 15 s (the newest bar is still forming and gets dropped). Quotes come from Lv1. Market time is the `$Quote T:` stamp.
- **Session caps:** realized ≤ −3R, or 10 round-trips, triggers a HALT.
- **Commands:** `tm halt` stops new entries, and resting stops stay. `tm abort ID` flattens if positioned.
- **Lines it ignores:** order and fill lines from any other account.
- **Rate:** one send per second.
- **Exit:** stopping the runner leaves stops resting in DAS.

## Unverified (the SIM test settles these)
1. Whether `NEWORDER … STOPMKT` is accepted on route REB25 for SIM. Earlier stops used the script `SLP` form.
2. Whether DAS echoes our token in `%ORDER` field 2. The correlator falls back to symbol, side, quantity and price.
3. The `REPLACE` syntax for a resting stop.
4. Whether the `%ORDER` status names (Accepted, Executed, Canceled, Rejected) appear exactly like that on this build.
5. Whether `$Bar` stamps are exchange time. They were in September; confirm on 5.8.4.8.

## SIM test procedure (operator, constitution §2: no dry run of an order path exists)
1. `python3 -m tm check <ticket>` shows the conditions and ASET.
2. **Far-off test:** run a ticket whose entry would be a far-off limit. Confirm `%ORDER` comes back Accepted, then `tm abort` and confirm Canceled. Evidence: the runner console plus the DAS log.
3. **One small real SIM trigger, end to end:** entry fill → `STOPMKT` resting → `tm abort` → flat. Check the stop price = fill ± 1.5×ATR.
4. Record the results here and in `WISDOM.md`. After **10 clean SIM round-trips** whose fills match their tickets, LIVE can be *proposed* as a constitution change. That's the operator's commit; it is never a default.
