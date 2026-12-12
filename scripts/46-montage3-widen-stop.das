// ==========================================================
// 46-montage3-widen-stop.das   step the stop out to the next Fibonacci multiple of R
// Built into the no-key hotkey m3.widenstop by tools/gen_htk.py
// (scripts/htk/montage3.json); the second-row montage3 button runs
// ExecHotkey("m3.widenstop");
//
// WHY. The stop starts 1R from the entry. When it has to give the trade
// more room, the operator wants it on a Fibonacci line, not at a number
// read off a price field: 1R, then 1.382R, then 1.618R (operator,
// 2026-11-22: "1R, then if it needs to expand ... 1.32R or 1.6R". 1.382 and
// 1.618 are assumed; change the two numbers below for 1.272 or others).
//
// WHAT ONE PRESS DOES
//   1. Works out how many R the recorded stop ($M3_STOP) is from the
//      recorded entry, and picks the next level above it: 1.382, then 1.618.
//      Already at 1.618R or wider: refuses.
//   2. Puts that price in the montage PRICE field and runs MOVE STOP
//      (script 45, hotkey m3.movestop), which cancels, re-places the stop or
//      the open range orders at the new level, and records it.
//   The step is deliberate, so it marks itself confirmed: MOVE STOP does
//   not ask for a second press. R and the targets do not change: the loss
//   at the stop becomes 1.382R or 1.618R of what the position was sized for.
//
// [V replay 2026-11-22 03:37 ET, paper account, run over the CMD API, with
// MOVE STOP loaded as a hotkey] three presses on one short: 1R -> 1.382R,
// 1.382R -> 1.618R, each handed to MOVE STOP, which re-placed the stop;
// the third press refused as already at the widest step.
// UNTESTED [I]: the button itself, a long, a press with targets working,
// and anything outside replay.
// ==========================================================
$step1 = 1.382;
$step2 = 1.618;

$m = GetWindowObj("montage3");
if (isObject($m) == 0) { MsgLog("WIDENSTOP refused: no montage3"); MsgBox("no montage3"); return; }
$sym = $m.GetTicker();
if ($m.POS < 1) { MsgLog("WIDENSTOP refused: ", $sym, " POS ", $m.POS); MsgBox("no position - " + $sym); return; }
if ($M3_SYM != $sym) { MsgLog("WIDENSTOP REFUSED ", $sym, ": entry not recorded"); MsgBox("no recorded entry - " + $sym); return; }
$dir = 0;
if ($M3_SIDE == "L") { $dir = 1; }
if ($M3_SIDE == "S") { $dir = 2; }
if ($dir == 0) { MsgLog("WIDENSTOP REFUSED ", $sym, ": side not recorded"); MsgBox("no recorded side - " + $sym); return; }
if ($M3_R < 0.02) { MsgLog("WIDENSTOP REFUSED ", $sym, ": R not recorded"); MsgBox("no recorded R - " + $sym); return; }
if ($M3_ENTRY == 0) { MsgLog("WIDENSTOP REFUSED ", $sym, ": entry price not recorded"); MsgBox("no recorded entry price - " + $sym); return; }

$cur = $M3_STOP - $M3_ENTRY;
if ($cur < 0) { $cur = 0 - $cur; }
$mult = $cur / $M3_R;
// a hundredth of slack, so a stop already on a level moves to the next one
$edge1 = $step1 - 0.01;
$edge2 = $step2 - 0.01;
$next = 0;
if ($mult < $edge2) { $next = $step2; }
if ($mult < $edge1) { $next = $step1; }
if ($next == 0) { MsgLog("WIDENSTOP refused: ", $sym, " stop is already ", Round($mult, 2), "R from entry, the widest step is ", $step2); MsgBox("stop is already at the widest step - " + $sym); return; }

$dist = $next * $M3_R;
$ns = $M3_ENTRY - $dist;
if ($dir == 2) {
  $neg = 0 - $dist;
  $ns = $M3_ENTRY - $neg;
}
$ns = Round($ns, 2);
MsgLog("WIDENSTOP ", $sym, ": stop ", $M3_STOP, " (", Round($mult, 2), "R) -> ", $ns, " (", $next, "R), handing to MOVE STOP");
$m.Price = $ns;
$M3_CONF = $ns;
ExecHotkey("m3.movestop");
