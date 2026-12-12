// ==========================================================
// 45-montage3-move-stop.das   move the stop, and make the buttons remember it
// Built into the no-key hotkey m3.movestop by tools/gen_htk.py
// (scripts/htk/montage3.json); the second-row montage3 button runs
// ExecHotkey("m3.movestop");
//
// WHY (issue 1). The other buttons rebuild the stop from the price script
// 41 recorded at the fill ($M3_STOP), because DAS gives a script no way to
// read a working order back. A stop dragged by hand is therefore forgotten:
// on 2026-11-22 (replay) the operator moved a stop above a consolidation and
// the next 1R 2R 3R press put it back at the entry-time price a minute later.
//
// HOW TO USE. Put the new stop price in the montage PRICE field (click a
// Level 2 price, or type it), then press MOVE STOP.
//
// WHAT ONE PRESS DOES
//   1. Refuses unless montage3 holds the position script 41 recorded, the
//      price field holds a price on the stop side of the market, and no
//      other m3 button is running.
//   2. Cancels every working order on the symbol (through the account).
//   3. Records the new price in $M3_STOP, so 1R 2R 3R and AH STOP use it.
//   4. Puts protection back at the new price:
//        no targets placed   one LimitP stop for the whole position;
//        targets placed      the range orders still open, rebuilt with the
//                            new stop leg. Which are open is worked out
//                            from the position size: all three, 2R and 3R,
//                            or 3R only. A size that fits none of those
//                            gets one LimitP stop and the targets are dropped.
//   5. Checks every order id. Any missing: a box says so.
//   6. Draws a red ray named M3_STOP on the chart at the new price.
//   Between 2 and 4 the position has no stop for about a second.
//
// The PRICE field is emptied after each move. A stop wider than 1R from the
// entry needs a second press at the same price to confirm.
//
// A move AWAY from price is allowed: it is how the operator reads the
// chart. It makes the loss at the stop larger than the 1R the position was
// sized for, and the log line says by how much. The targets do not move.
//
// [V replay 2026-11-22 03:19-03:26 ET, paper account, run over the CMD API,
// price field set by script]
//   no targets: old stop cancelled, one LimitP stop accepted at the new price;
//   1R 2R 3R pressed afterwards built its range orders with the MOVED stop;
//   with three targets working: all three cancelled and re-sent with the new
//   stop leg and the same target prices, order ids read back;
//   AH STOP pressed afterwards placed its one stop at the moved price.
// [V replay 2026-11-22 03:29 ET, pressed by the operator] the button moved
// a stop, and 1R 2R 3R pressed after it carried the moved stop. That press
// used a stale price left in the field: hence the two rules below.
// [V replay 2026-11-22 03:32 ET, over the API] a stop 3.18R away: the first
// press only showed the level and the risk; the second press at the same
// price moved it; the field was then empty and a third press refused.
// UNTESTED [I]: the 2R+3R and 3R-only rebuilds after a target has filled,
// the wrong-side refusal, the ray, and anything outside replay.
// ==========================================================
$limitSlip = 0.20;

$m = GetWindowObj("montage3");
if (isObject($m) == 0) { MsgLog("MOVESTOP refused: no montage3"); MsgBox("no montage3"); return; }
$sym  = $m.GetTicker();
$pos  = $m.POS;
$acct = $m.Account;
if ($sym == "")  { MsgLog("MOVESTOP refused: no symbol"); MsgBox("no symbol"); return; }
if ($acct == "") { MsgLog("MOVESTOP refused: no account"); MsgBox("no account on montage3"); return; }
if ($pos < 1)    { MsgLog("MOVESTOP refused: ", $sym, " POS ", $pos); MsgBox("no position - " + $sym); return; }
if ($M3_SYM != $sym) { MsgLog("MOVESTOP REFUSED ", $sym, ": entry not recorded"); MsgBox("no recorded entry - " + $sym); return; }

// same position as the one script 41 recorded (see script 43)
$d = $m.AvgCost - $M3_ENTRY;
if ($M3_ENTRY == 0) { $d = 1; }
$same = 1;
if ($d > 0.01) { $same = 0; }
if ($d < -0.01) { $same = 0; }
if ($same == 0) { MsgLog("MOVESTOP REFUSED ", $sym, ": average cost ", $m.AvgCost, " is not the recorded entry ", $M3_ENTRY); MsgBox("not the recorded position - " + $sym); return; }

$dir = 0;
if ($M3_SIDE == "L") { $dir = 1; }
if ($M3_SIDE == "S") { $dir = 2; }
if ($dir == 0) { MsgLog("MOVESTOP REFUSED ", $sym, ": side not recorded"); MsgBox("no recorded side - " + $sym); return; }

$ns = Round($m.Price, 2);
if ($ns <= 0) { MsgLog("MOVESTOP refused: no price in the montage price field"); MsgBox("put the new stop in the PRICE field first"); return; }
// a stop on the wrong side of the market triggers at once
$wrong = 0;
if ($dir == 1) { if ($ns >= $m.BID) { $wrong = 1; } }
if ($dir == 2) { if ($ns <= $m.ASK) { $wrong = 1; } }
if ($wrong == 1) { MsgLog("MOVESTOP REFUSED ", $sym, ": ", $ns, " is on the wrong side of the market for this position"); MsgBox("price is not on the stop side - " + $sym); return; }

// which targets are still open, from the size left
$left = 0;
if ($M3_TGT == 1) {
  $all = $M3_Q1 + $M3_Q1;
  $all = $all + $M3_Q3;
  $two = $M3_Q1 + $M3_Q3;
  if ($pos == $M3_Q3) { $left = 1; }
  if ($pos == $two) { $left = 2; }
  if ($pos == $all) { $left = 3; }
  if ($left == 0) { MsgLog("MOVESTOP ", $sym, ": POS ", $pos, " fits none of the targets placed, using one stop and dropping the targets"); }
}

// close side, and the stop limit for the single-stop case
$cls = "S";
$limit = Round($ns - $limitSlip, 2);
if ($dir == 2) {
  $cls = "B";
  $negSlip = 0 - $limitSlip;
  $limit = Round($ns - $negSlip, 2);
}
// the new risk, in R, for the log
$risk = $ns - $M3_ENTRY;
if ($risk < 0) { $risk = 0 - $risk; }
$rk = 0;
if ($M3_R > 0) { $rk = Round($risk / $M3_R, 2); }

// 2026-11-22: the first button press used a price left in the field by an
// earlier test and put the stop 3.2R away. A stop wider than the 1R the
// position was sized for now takes TWO presses at the same price: the first
// only shows the level and the risk. Nothing is cancelled until the second.
if ($rk > 1.05) {
  if ($M3_CONF != $ns) {
    $M3_CONF = $ns;
    MsgLog("MOVESTOP ", $sym, ": ", $ns, " is ", $rk, "R from entry, wider than 1R. Press again to confirm");
    MsgBox("MOVE STOP to " + $ns + " = " + $rk + "R risk. Press again to confirm");
    return;
  }
}
$M3_CONF = 0;

if ($M3_BUSY == 1) { MsgLog("MOVESTOP refused: another m3 button is still running"); MsgBox("busy - wait, or PING to clear"); return; }
$M3_BUSY = 1;
MsgLog("MOVESTOP ", $sym, " POS ", $pos, ": stop ", $M3_STOP, " -> ", $ns, " (", $rk, "R from entry), targets left ", $left);
GetAccountObj($acct).CancelOrder("BUY|SELL", $sym);
Wait(1100);
if ($m.POS != $pos) { $M3_BUSY = 0; MsgLog("MOVESTOP STOPPED ", $sym, ": POS changed to ", $m.POS, ", NO STOP resting"); MsgBox("MOVE STOP stopped - CHECK STOP " + $sym); return; }
$M3_STOP = $ns;

$bad = 0;
if ($left == 0) {
  $o = $cls + " " + $pos;
  $o = $o + " " + $sym;
  $o = $o + " SLP " + $ns;
  $o = $o + " " + $limit;
  $o = $o + " D+";
  $M3_OS = NewOrderObj($o);
  $M3_OS.account = $acct;
  $M3_OS.Send();
  MsgLog("MOVESTOP stop send attempted [", $o, "]");
  Wait(1100);
  if ($M3_OS.oid == 0) { $bad = $bad + 1; }
  $M3_TGT = 0;
}
// range orders: stop price first, then the target (see script 43)
if ($left == 3) {
  $o = $cls + " " + $M3_Q1;
  $o = $o + " " + $sym;
  $o = $o + " RGM " + $ns;
  $o = $o + " " + $M3_T1;
  $o = $o + " D+";
  $M3_OA = NewOrderObj($o);
  $M3_OA.account = $acct;
  $M3_OA.Send();
  MsgLog("MOVESTOP 1R send attempted [", $o, "]");
  Wait(1100);
  if ($M3_OA.oid == 0) { $bad = $bad + 1; }
}
if ($left >= 2) {
  $o = $cls + " " + $M3_Q1;
  $o = $o + " " + $sym;
  $o = $o + " RGM " + $ns;
  $o = $o + " " + $M3_T2;
  $o = $o + " D+";
  $M3_OB = NewOrderObj($o);
  $M3_OB.account = $acct;
  $M3_OB.Send();
  MsgLog("MOVESTOP 2R send attempted [", $o, "]");
  Wait(1100);
  if ($M3_OB.oid == 0) { $bad = $bad + 1; }
}
if ($left >= 1) {
  $o = $cls + " " + $M3_Q3;
  $o = $o + " " + $sym;
  $o = $o + " RGM " + $ns;
  $o = $o + " " + $M3_T3;
  $o = $o + " D+";
  $M3_OC = NewOrderObj($o);
  $M3_OC.account = $acct;
  $M3_OC.Send();
  MsgLog("MOVESTOP 3R send attempted [", $o, "]");
  Wait(1100);
  if ($M3_OC.oid == 0) { $bad = $bad + 1; }
}
$M3_BUSY = 0;
if ($bad > 0) {
  MsgLog("MOVESTOP INCOMPLETE ", $sym, ": ", $bad, " order(s) not accepted, part of the position has NO STOP");
  MsgBox("CHECK ORDERS - " + $sym + " - MOVE STOP order not accepted");
  return;
}
MsgLog("MOVESTOP done ", $sym, ": stop now ", $ns, " for ", $pos, ", targets left ", $left);
// empty the price field, so a later press cannot reuse this number by accident
$m.Price = 0;

// ---- a ray at the new stop, replacing the last one ---------
$c = GetWindowObj("montage3_chart1");
if (isObject($c) == 1) {
  $t = $c.GetTrendline("M3_STOP");
  if (isObject($t) == 1) { $t.Delete(); }
  $b1 = $c.GetBar(-1);
  $b2 = $c.GetBar(-2);
  $t = $c.CreateTrendLine("rayline");
  $t.Name = "M3_STOP";
  $t.Price = $ns;
  $t.Price1 = $ns;
  $t.Time = $b2.Time;
  $t.Time1 = $b1.Time;
  $t.color = 255;
  $t.LineWidth = 2;
}
