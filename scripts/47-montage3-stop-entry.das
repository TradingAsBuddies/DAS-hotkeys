// ==========================================================
// 47-montage3-stop-entry.das   LONG / SHORT sized to a stop YOU choose
// Block A = LONG.  Block B = SHORT.  Built into no-key hotkeys m3.long_stop
// and m3.short_stop by tools/gen_htk.py (scripts/htk/montage3.json).
//
// WHY. Script 41 puts the stop one ATR from the entry. On 2026-11-22
// (replay) the stops that mattered sat at structure: above a level, above
// a consolidation, above the high of a bounce. "The stop needs to be where
// the stop needs to be." Moving a 1xATR stop out to structure afterwards
// makes the loss bigger than the 1R the position was sized for. This entry
// starts from the stop and fits the SIZE to it, so the loss there is 1R.
//
// HOW TO USE. Put the stop price in the montage PRICE field (click a Level
// 2 price or type it), then press the button.
//
// It is script 41 with one difference: the stop distance is the PRICE field
// against the quote, not 1 x ATR(14). Everything else is the same code:
// R from the per-account globals, the share count that loses 1R at the
// stop limit, a limit entry 0.05 through the touch on the montage route,
// the LimitP stop sent at the fill, the order id read back, $M3_* recorded
// for the exit buttons, and rays at 1R, 2R and 3R (R is now your distance).
// Extra refusals: no price in the field, a price on the wrong side of the
// quote, or one more than 4 x ATR away (a leftover number). The field is
// emptied once the entry is sent.
//
// [V replay 2026-11-22 04:41 ET, paper account, block B over the CMD API,
// price field set by script] stop 3.86 above the fill: 18 shares (the 1xATR
// entry had been sizing about 20 for a 3.3 stop), limit entry filled, the
// LimitP stop accepted AT the field price, $M3_STOP and $M3_R recorded as
// that price and that distance, field emptied. A stop on the wrong side of
// the bid was refused.
// UNTESTED [I]: block A (LONG), the buttons, the 4 x ATR refusal, and
// anything outside replay.
// ==========================================================
// ==========================================================
// BLOCK A - LONG
// ==========================================================
$stopMult  = 1.0;
$limitSlip = 0.20;
$entrySlip = 0.05;

$c = GetWindowObj("montage3_chart1");
$m = GetWindowObj("montage3");
if (isObject($c) == 0) { MsgBox("no montage3_chart1"); return; }
if (isObject($m) == 0) { MsgBox("no montage3"); return; }

$atr  = $c.GetStudyVal("ATR(14)");
$sym  = $m.GetTicker();
$px   = $m.ASK;
$rt   = $m.Route;
$acct = $m.Account;

if ($atr == 0)   { MsgLog("LONG refused: no ATR(14)"); MsgBox("no ATR(14) - check study"); return; }

// ---- refuse a stale chart (added 2026-11-29) ----------------
// 11-23 the chart still showed Fri 11-20 19:54 bars at the open: ATR(14)
// read about 0.6 against a live 2.3-6.8, so size came out 4-8x and every
// stop sat inside the noise. The last bar on the chart must be from the last
// $staleSec seconds by the DAS clock. Bar Time reads "YYYYMMDD HH:MM:SS";
// SubString is 0-based, end exclusive [D hotkeys guide p.27]. GetSecond() is
// seconds since midnight on the same ET clock as the log [V LOG/261123: log
// 09:45:11, bar 20261120 19:54:00]. On a live chart GetBar(-1) runs a few
// minutes behind [V LOG/261124: 09:33:08, GetBar(-2) 09:28], so 600 s.
// Time of day only: there is no date function. A chart frozen at the prior
// close (16:00-20:00) fails in regular hours; it could pass only in that
// same window the next evening. Thin after-hours tape can trip it: that is
// a refusal, nothing is sent. Replay: set $M3_STALE_OK = 1 by hand first.
// UNTESTED [I]: SubString-to-number, and the age on a live paper chart.
$staleSec = 600;
$bt  = "" + $c.GetBar(-1).Time;
$bts = SubString($bt, 9, 11) * 3600;
$bts = $bts + SubString($bt, 12, 14) * 60;
$bts = $bts + SubString($bt, 15, 17) * 1;
$age = GetSecond() - $bts;
if ($M3_STALE_OK != 1) {
  if ($age > $staleSec) { MsgLog("LONG refused: chart stale, last bar ", $bt, " age ", $age, " s"); MsgBox("montage3_chart1 is stale (" + $bt + ") - reload the chart"); return; }
  if ($age < -60) { MsgLog("LONG refused: chart stale, last bar ", $bt, " age ", $age, " s"); MsgBox("montage3_chart1 is stale (" + $bt + ") - reload the chart"); return; }
}
if ($sym == "")  { MsgLog("LONG refused: no symbol"); MsgBox("no symbol"); return; }
if ($px == 0)    { MsgLog("LONG refused: no ASK"); MsgBox("no ASK"); return; }
if ($rt == "")   { MsgLog("LONG refused: no route"); MsgBox("no route on montage3"); return; }
if ($acct == "") { MsgLog("LONG refused: no account"); MsgBox("no account on montage3"); return; }
if ($rt == "MARKET") { MsgLog("LONG refused: route MARKET"); MsgBox("montage3 route is MARKET - pick a limit route"); return; }
// 2026-11-22: after a DAS restart the montage came back on route STOP; the
// entry went out as "... STOP L <px>", which DAS turned into its order dialog
// and a trailing order. A limit entry needs a limit route.
if ($rt == "STOP") { MsgLog("LONG refused: route STOP"); MsgBox("montage3 route is STOP - pick a limit route"); return; }
if ($m.POS != 0) { MsgLog("LONG refused: ", $sym, " POS ", $m.POS, ", not flat"); MsgBox("not flat - " + $sym); return; }

// the stop is the price in the montage PRICE field, not a multiple of ATR
$sp = Round($m.Price, 2);
if ($sp <= 0) { MsgLog("LONG refused: no stop price in the montage price field"); MsgBox("put the STOP price in the PRICE field first"); return; }
$stopDist = Round($px - $sp, 2);
if ($stopDist < 0.02) { MsgLog("LONG refused: stop ", $sp, " is not on the stop side of the ASK ", $px); MsgBox("the stop is on the wrong side - " + $sym); return; }
// a leftover number in the field must not become a stop: refuse past 4 ATRs
$maxDist = $atr * 4;
if ($stopDist > $maxDist) { MsgLog("LONG refused: stop ", $sp, " is ", $stopDist, " away, more than 4 x ATR ", $atr); MsgBox("stop is too far - check the PRICE field"); return; }

// ---- R for this account, in money (from baf-rconfig.das) ----
$r = 0;
if ($acct == $BAF_ACCT1) { $r = $BAF_R1; }
if ($acct == $BAF_ACCT2) { $r = $BAF_R2; }
if ($acct == $BAF_ACCT3) { $r = $BAF_R3; }
if ($r <= 0) { MsgLog("LONG refused: no R for the montage3 account (R-CONFIG not loaded?)"); MsgBox("no R for this account - load R-CONFIG"); return; }

// ---- size: the most shares that lose no more than 1R at the stop limit ----
$riskPer = $stopDist + $entrySlip;
$riskPer = $riskPer + $limitSlip;
$qty = 0;
while ((($qty + 10) * $riskPer) <= $r) {
  $qty = $qty + 10;
}
while ((($qty + 1) * $riskPer) <= $r) {
  $qty = $qty + 1;
}
if ($qty < 1) { MsgLog("LONG refused: 1R buys 0 shares at stop distance ", $stopDist); MsgBox("1R is under one share"); return; }
$bp = GetAccountObj($acct).BP;
if ($qty * $px > $bp) { MsgLog("LONG refused: ", $qty, " shares is over buying power"); MsgBox("over buying power"); return; }

$entry   = Round($px + $entrySlip, 2);
$trigger = Round($px - $stopDist, 2);
$limit   = Round($trigger - $limitSlip, 2);

// ---- entry: no MsgBox from here until the stop is out ----
$oe = "B " + $qty;
$oe = $oe + " " + $sym;
$oe = $oe + " " + $rt;
$oe = $oe + " L " + $entry;
$oe = $oe + " D+";
$M3_SYM = $sym;
$M3_SIDE = "L";
$M3_STOP = $trigger;
$M3_BUSY = 0;
$M3_TGT = 0;
$M3_CONF = 0;
$M3_OA = 0;
$M3_OB = 0;
$M3_OC = 0;
MsgLog("LONG ENTRY SENT [", $oe, "] stop will be ", $trigger);
$m.Price = 0;
$o = NewOrderObj($oe);
$o.account = $acct;
$o.Send();

// ---- wait for the fill, up to 10 s -----------------------
$i = 0;
while ($i < 20) {
  Wait(500);
  if ($m.GetTicker() != $sym) {
    $m.SYMBOL = $sym;
    Wait(700);
  }
  if ($m.POS >= $qty) { $i = 20; }
  $i = $i + 1;
}

// ---- cancel what is left of the entry, then read the size --
GetAccountObj($acct).CancelOrder("BUY|SELL", $sym);
Wait(1100);
if ($m.GetTicker() != $sym) {
  $m.SYMBOL = $sym;
  Wait(700);
}
$pos = $m.POS;
if ($pos < 1) {
  MsgLog("LONG unfilled ", $sym, ": entry cancelled, no stop needed");
  return;
}

$M3_ENTRY = $m.AvgCost;
$M3_R = $stopDist;
// ---- stop on the filled quantity -------------------------
$os = "S " + $pos;
$os = $os + " " + $sym;
$os = $os + " SLP " + $trigger;
$os = $os + " " + $limit;
$os = $os + " D+";
$o = NewOrderObj($os);
$o.account = $acct;
$o.Send();
MsgLog("LONG STOP SENT [", $os, "]");

// ---- a fill after the read leaves shares without a stop --
Wait(1100);
if ($m.GetTicker() != $sym) {
  $m.SYMBOL = $sym;
  Wait(700);
}
if ($m.POS != $pos) {
  MsgLog("LONG NOSTOP MISMATCH ", $sym, " POS ", $m.POS, " stop for ", $pos);
  MsgBox("CHECK STOP - " + $sym);
  return;
}
// DAS fills in the order id on the object once it accepts the order
if ($o.oid == 0) {
  MsgLog("LONG NOSTOP NOT ACCEPTED ", $sym, ": no order id for the stop, ", $pos, " shares unprotected");
  MsgBox("NO STOP - " + $sym + " - stop was not accepted");
  return;
}
MsgLog("LONG DONE ", $sym, " ", $pos, " of ", $qty, " stop ", $trigger, " oid ", $o.oid);

// ---- placeholder rays at 1R, 2R, 3R on the chart ---------
// Last on purpose: the stop is already accepted, so a drawing fault cannot
// leave shares unprotected. Each ray is named (M3_1R, M3_2R, M3_3R), so the
// next entry on this symbol deletes its own three and leaves every other
// line alone. A ray needs two points: it starts one bar before the newest
// bar and passes through the newest bar at the same price.
$r2 = $stopDist + $stopDist;
$r3 = $r2 + $stopDist;
$l1 = $M3_ENTRY + $stopDist;
$l2 = $M3_ENTRY + $r2;
$l3 = $M3_ENTRY + $r3;
$l1 = Round($l1, 2);
$l2 = Round($l2, 2);
$l3 = Round($l3, 2);
$b1 = $c.GetBar(-1);
$b2 = $c.GetBar(-2);
$t = $c.GetTrendline("M3_1R");
if (isObject($t) == 1) { $t.Delete(); }
$t = $c.CreateTrendLine("rayline");
$t.Name = "M3_1R";
$t.Price = $l1;
$t.Price1 = $l1;
$t.Time = $b2.Time;
$t.Time1 = $b1.Time;
$t.color = 7915640;
$t.LineWidth = 2;
$t = $c.GetTrendline("M3_2R");
if (isObject($t) == 1) { $t.Delete(); }
$t = $c.CreateTrendLine("rayline");
$t.Name = "M3_2R";
$t.Price = $l2;
$t.Price1 = $l2;
$t.Time = $b2.Time;
$t.Time1 = $b1.Time;
$t.color = 3978300;
$t.LineWidth = 2;
$t = $c.GetTrendline("M3_3R");
if (isObject($t) == 1) { $t.Delete(); }
$t = $c.CreateTrendLine("rayline");
$t.Name = "M3_3R";
$t.Price = $l3;
$t.Price1 = $l3;
$t.Time = $b2.Time;
$t.Time1 = $b1.Time;
$t.color = 38400;
$t.LineWidth = 2;
MsgLog("LONG RAYS ", $sym, " 1R ", $l1, " 2R ", $l2, " 3R ", $l3, " from ", $b2.Time);

// ==========================================================
// BLOCK B - SHORT
// ==========================================================
$stopMult  = 1.0;
$limitSlip = 0.20;
$entrySlip = 0.05;

$c = GetWindowObj("montage3_chart1");
$m = GetWindowObj("montage3");
if (isObject($c) == 0) { MsgBox("no montage3_chart1"); return; }
if (isObject($m) == 0) { MsgBox("no montage3"); return; }

$atr  = $c.GetStudyVal("ATR(14)");
$sym  = $m.GetTicker();
$px   = $m.BID;
$rt   = $m.Route;
$acct = $m.Account;

if ($atr == 0)   { MsgLog("SHORT refused: no ATR(14)"); MsgBox("no ATR(14) - check study"); return; }

// ---- refuse a stale chart (added 2026-11-29) ----------------
// 11-23 the chart still showed Fri 11-20 19:54 bars at the open: ATR(14)
// read about 0.6 against a live 2.3-6.8, so size came out 4-8x and every
// stop sat inside the noise. The last bar on the chart must be from the last
// $staleSec seconds by the DAS clock. Bar Time reads "YYYYMMDD HH:MM:SS";
// SubString is 0-based, end exclusive [D hotkeys guide p.27]. GetSecond() is
// seconds since midnight on the same ET clock as the log [V LOG/261123: log
// 09:45:11, bar 20261120 19:54:00]. On a live chart GetBar(-1) runs a few
// minutes behind [V LOG/261124: 09:33:08, GetBar(-2) 09:28], so 600 s.
// Time of day only: there is no date function. A chart frozen at the prior
// close (16:00-20:00) fails in regular hours; it could pass only in that
// same window the next evening. Thin after-hours tape can trip it: that is
// a refusal, nothing is sent. Replay: set $M3_STALE_OK = 1 by hand first.
// UNTESTED [I]: SubString-to-number, and the age on a live paper chart.
$staleSec = 600;
$bt  = "" + $c.GetBar(-1).Time;
$bts = SubString($bt, 9, 11) * 3600;
$bts = $bts + SubString($bt, 12, 14) * 60;
$bts = $bts + SubString($bt, 15, 17) * 1;
$age = GetSecond() - $bts;
if ($M3_STALE_OK != 1) {
  if ($age > $staleSec) { MsgLog("SHORT refused: chart stale, last bar ", $bt, " age ", $age, " s"); MsgBox("montage3_chart1 is stale (" + $bt + ") - reload the chart"); return; }
  if ($age < -60) { MsgLog("SHORT refused: chart stale, last bar ", $bt, " age ", $age, " s"); MsgBox("montage3_chart1 is stale (" + $bt + ") - reload the chart"); return; }
}
if ($sym == "")  { MsgLog("SHORT refused: no symbol"); MsgBox("no symbol"); return; }
if ($px == 0)    { MsgLog("SHORT refused: no BID"); MsgBox("no BID"); return; }
if ($rt == "")   { MsgLog("SHORT refused: no route"); MsgBox("no route on montage3"); return; }
if ($acct == "") { MsgLog("SHORT refused: no account"); MsgBox("no account on montage3"); return; }
if ($rt == "MARKET") { MsgLog("SHORT refused: route MARKET"); MsgBox("montage3 route is MARKET - pick a limit route"); return; }
// 2026-11-22: after a DAS restart the montage came back on route STOP; the
// entry went out as "... STOP L <px>", which DAS turned into its order dialog
// and a trailing order. A limit entry needs a limit route.
if ($rt == "STOP") { MsgLog("SHORT refused: route STOP"); MsgBox("montage3 route is STOP - pick a limit route"); return; }
if ($m.POS != 0) { MsgLog("SHORT refused: ", $sym, " POS ", $m.POS, ", not flat"); MsgBox("not flat - " + $sym); return; }

// the stop is the price in the montage PRICE field, not a multiple of ATR
$sp = Round($m.Price, 2);
if ($sp <= 0) { MsgLog("SHORT refused: no stop price in the montage price field"); MsgBox("put the STOP price in the PRICE field first"); return; }
$stopDist = Round($sp - $px, 2);
if ($stopDist < 0.02) { MsgLog("SHORT refused: stop ", $sp, " is not on the stop side of the BID ", $px); MsgBox("the stop is on the wrong side - " + $sym); return; }
// a leftover number in the field must not become a stop: refuse past 4 ATRs
$maxDist = $atr * 4;
if ($stopDist > $maxDist) { MsgLog("SHORT refused: stop ", $sp, " is ", $stopDist, " away, more than 4 x ATR ", $atr); MsgBox("stop is too far - check the PRICE field"); return; }

// ---- R for this account, in money (from baf-rconfig.das) ----
$r = 0;
if ($acct == $BAF_ACCT1) { $r = $BAF_R1; }
if ($acct == $BAF_ACCT2) { $r = $BAF_R2; }
if ($acct == $BAF_ACCT3) { $r = $BAF_R3; }
if ($r <= 0) { MsgLog("SHORT refused: no R for the montage3 account (R-CONFIG not loaded?)"); MsgBox("no R for this account - load R-CONFIG"); return; }

// ---- size: the most shares that lose no more than 1R at the stop limit ----
$riskPer = $stopDist + $entrySlip;
$riskPer = $riskPer + $limitSlip;
$qty = 0;
while ((($qty + 10) * $riskPer) <= $r) {
  $qty = $qty + 10;
}
while ((($qty + 1) * $riskPer) <= $r) {
  $qty = $qty + 1;
}
if ($qty < 1) { MsgLog("SHORT refused: 1R buys 0 shares at stop distance ", $stopDist); MsgBox("1R is under one share"); return; }
$bp = GetAccountObj($acct).BP;
if ($qty * $px > $bp) { MsgLog("SHORT refused: ", $qty, " shares is over buying power"); MsgBox("over buying power"); return; }

$negStop = 0 - $stopDist;
$negSlip = 0 - $limitSlip;
$entry   = Round($px - $entrySlip, 2);
$trigger = Round($px - $negStop, 2);
$limit   = Round($trigger - $negSlip, 2);

// ---- entry: no MsgBox from here until the stop is out ----
$oe = "SS " + $qty;
$oe = $oe + " " + $sym;
$oe = $oe + " " + $rt;
$oe = $oe + " L " + $entry;
$oe = $oe + " D+";
$M3_SYM = $sym;
$M3_SIDE = "S";
$M3_STOP = $trigger;
$M3_BUSY = 0;
$M3_TGT = 0;
$M3_CONF = 0;
$M3_OA = 0;
$M3_OB = 0;
$M3_OC = 0;
MsgLog("SHORT ENTRY SENT [", $oe, "] stop will be ", $trigger);
$m.Price = 0;
$o = NewOrderObj($oe);
$o.account = $acct;
$o.Send();

// ---- wait for the fill, up to 10 s -----------------------
$i = 0;
while ($i < 20) {
  Wait(500);
  if ($m.GetTicker() != $sym) {
    $m.SYMBOL = $sym;
    Wait(700);
  }
  if ($m.POS >= $qty) { $i = 20; }
  $i = $i + 1;
}

// ---- cancel what is left of the entry, then read the size --
GetAccountObj($acct).CancelOrder("BUY|SELL", $sym);
Wait(1100);
if ($m.GetTicker() != $sym) {
  $m.SYMBOL = $sym;
  Wait(700);
}
$pos = $m.POS;
if ($pos < 1) {
  MsgLog("SHORT unfilled ", $sym, ": entry cancelled, no stop needed");
  return;
}

$M3_ENTRY = $m.AvgCost;
$M3_R = $stopDist;
// ---- stop on the filled quantity -------------------------
$os = "B " + $pos;
$os = $os + " " + $sym;
$os = $os + " SLP " + $trigger;
$os = $os + " " + $limit;
$os = $os + " D+";
$o = NewOrderObj($os);
$o.account = $acct;
$o.Send();
MsgLog("SHORT STOP SENT [", $os, "]");

// ---- a fill after the read leaves shares without a stop --
Wait(1100);
if ($m.GetTicker() != $sym) {
  $m.SYMBOL = $sym;
  Wait(700);
}
if ($m.POS != $pos) {
  MsgLog("SHORT NOSTOP MISMATCH ", $sym, " POS ", $m.POS, " stop for ", $pos);
  MsgBox("CHECK STOP - " + $sym);
  return;
}
// DAS fills in the order id on the object once it accepts the order
if ($o.oid == 0) {
  MsgLog("SHORT NOSTOP NOT ACCEPTED ", $sym, ": no order id for the stop, ", $pos, " shares unprotected");
  MsgBox("NO STOP - " + $sym + " - stop was not accepted");
  return;
}
MsgLog("SHORT DONE ", $sym, " ", $pos, " of ", $qty, " stop ", $trigger, " oid ", $o.oid);

// ---- placeholder rays at 1R, 2R, 3R on the chart ---------
// Last on purpose: the stop is already accepted, so a drawing fault cannot
// leave shares unprotected. Each ray is named (M3_1R, M3_2R, M3_3R), so the
// next entry on this symbol deletes its own three and leaves every other
// line alone. A ray needs two points: it starts one bar before the newest
// bar and passes through the newest bar at the same price.
$r2 = $stopDist + $stopDist;
$r3 = $r2 + $stopDist;
$l1 = $M3_ENTRY - $stopDist;
$l2 = $M3_ENTRY - $r2;
$l3 = $M3_ENTRY - $r3;
$l1 = Round($l1, 2);
$l2 = Round($l2, 2);
$l3 = Round($l3, 2);
$b1 = $c.GetBar(-1);
$b2 = $c.GetBar(-2);
$t = $c.GetTrendline("M3_1R");
if (isObject($t) == 1) { $t.Delete(); }
$t = $c.CreateTrendLine("rayline");
$t.Name = "M3_1R";
$t.Price = $l1;
$t.Price1 = $l1;
$t.Time = $b2.Time;
$t.Time1 = $b1.Time;
$t.color = 7915640;
$t.LineWidth = 2;
$t = $c.GetTrendline("M3_2R");
if (isObject($t) == 1) { $t.Delete(); }
$t = $c.CreateTrendLine("rayline");
$t.Name = "M3_2R";
$t.Price = $l2;
$t.Price1 = $l2;
$t.Time = $b2.Time;
$t.Time1 = $b1.Time;
$t.color = 3978300;
$t.LineWidth = 2;
$t = $c.GetTrendline("M3_3R");
if (isObject($t) == 1) { $t.Delete(); }
$t = $c.CreateTrendLine("rayline");
$t.Name = "M3_3R";
$t.Price = $l3;
$t.Price1 = $l3;
$t.Time = $b2.Time;
$t.Time1 = $b1.Time;
$t.color = 38400;
$t.LineWidth = 2;
MsgLog("SHORT RAYS ", $sym, " 1R ", $l1, " 2R ", $l2, " 3R ", $l3, " from ", $b2.Time);
