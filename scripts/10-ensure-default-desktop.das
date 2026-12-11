// ============================================================================
// 10-ensure-default-desktop.das  —  make sure the default desktop carries
//                                    a montage named montage1 and a chart
//                                    named hidden_chart1
// ============================================================================
//
// THREE BLOCKS. Bind each to its own hotkey.
//
//   HOTKEY A — CHECK + PARK.  Never creates or names a window (see RACE
//              below). Checks that montage1 is a montage and hidden_chart1
//              is a chart, logs what is wrong if not, and only then parks
//              hidden_chart1 off-screen. Safe to press again.
//   HOTKEY B — VERIFY.  Read-only. Dumps both window objects and the real
//              geometry of the hidden chart.
//   HOTKEY C — SHOW.    One line. Brings every off-screen window, including
//              hidden_chart1, to the centre of the screen so you can work on
//              it. Press A afterwards to park it again.
//
// CREATING THE WINDOWS IS DONE BY HAND, once:
//   open a montage and a chart, right-click each title bar > Name =
//   montage1 / hidden_chart1, add studies to the chart, File > Save Desktop.
//   "Give Montage window a name and then save desktop so restarting DAS
//    will keep montage name"                — das-advanced-hotkey-guide.pdf p.35
//
// RACE (2026-12-11, DAS 5.8.5.1). Up to this date HOTKEY A created missing
// windows with NewWindow; Wait(500); GetWindowObj(); .name = "...". The
// no-argument GetWindowObj() does not reliably return the window just
// created: it handed back an existing window (the one with focus) three
// times in one evening, once injected via SCRIPT montage1 and twice pressed
// by hand. The montage was renamed hidden_chart1, a non-chart window became
// montage1, and the park step then threw the montage off-screen with its
// title bar off. No Wait() makes this safe, so no script here names a
// window it just created. docs/DEFAULT-DESKTOP.md has the account.
//
// TYPE CHECK. Reading .Route returns the route on a montage ("REB25L"), and
// the type string "Obj:ChartWindowObject" on a chart, with no script error
// [V 2026-12-11, 5.8.5.1, CMD API eval on two montages and two charts]. A
// window of another type logs ScriptError:1 and returns "Obj:WindowObject".
// HOTKEY A refuses to park anything that is not a chart.
//
// PREREQUISITE: Setup > Other Configuration > "Hotkey Advanced Script" ON.
//
// COMMANDS USED, WITH CITATIONS
//   GetWindowObj("name")      das-hotkeys-guide.pdf p.26
//   isObject($w)              "verify the object is valid or not"        p.26
//   FocusWindow name          das-hotkeys-guide.pdf p.21
//   SetPopOut Y               das-hotkeys-guide.pdf p.21
//   WPos X Y / WSize W H      p.20 — "can only be used with windows that pop out"
//   TitleBar N, GetRect       das-advanced-hotkey-guide.pdf p.9
//   ShowObject()              das-advanced-hotkey-guide.pdf p.14
//   GetWindowTitle()          das-advanced-hotkey-guide.pdf p.11
//   MsgBox / MsgLog           das-hotkeys-guide.pdf p.25
//
// HOTKEY A after this rewrite: static lint clean, NOT yet run live.
// ============================================================================


// ---- HOTKEY A : CHECK + PARK -----------------------------------------------

// Numeric flags, multi-line ifs, no else: DAS does not register a variable
// assigned "" and rejected a one-line "} else {" (2026-09-28).
$DD_BAD = 0;
$dd_m = GetWindowObj("montage1");
$dd_c = GetWindowObj("hidden_chart1");
if (isObject($dd_m) == 0) {
  MsgLog("10-ensure: montage1 MISSING. Name your montage montage1 by hand, then Save Desktop.");
  $DD_BAD = 1;
}
if (isObject($dd_c) == 0) {
  MsgLog("10-ensure: hidden_chart1 MISSING. Open a chart, name it hidden_chart1 by hand, add studies, then Save Desktop.");
  $DD_BAD = 1;
}
if ($DD_BAD == 1) {
  return;
}

$dd_mt = $dd_m.Route;
$dd_ct = $dd_c.Route;
if ($dd_mt == "Obj:ChartWindowObject") {
  MsgLog("10-ensure: montage1 is a CHART. Names are swapped; fix them by hand before pressing again.");
  $DD_BAD = 1;
}
if ($dd_ct != "Obj:ChartWindowObject") {
  MsgLog("10-ensure: hidden_chart1 is NOT a chart (", $dd_ct, "). Not parking it; fix the name by hand.");
  $DD_BAD = 1;
}
if ($DD_BAD == 1) {
  return;
}

// Park the chart. "Hidden windows include ... pop out windows that are out
// of the monitor display area."                     — das-hotkeys-guide.pdf p.21
// MEASURED on build 2026-09-20: X clamps to the virtual desktop edge (6162),
// Y holds (10063); WSize must run before WPos or the size collapses.
FocusWindow hidden_chart1;
SetPopOut Y;
WSize 800 600;
WPos 10000 10000;
TitleBar N;

// Give focus back to the montage so the next unqualified hotkey acts there.
FocusWindow montage1;
MsgLog("10-ensure: montage1 and hidden_chart1 checked; hidden_chart1 parked");


// ---- HOTKEY B : VERIFY ------------------------------------------------------
// Read-only. On a fresh desktop, run BEFORE A: if you get a script error and
// no log line at all, GetWindowObj throws on a missing name and the isObject
// guards in A and in 00 need rework. After A: confirms both exist and where
// the chart really is.

$dd_vm = GetWindowObj("montage1");
$dd_vc = GetWindowObj("hidden_chart1");

MsgLog("10-verify: isObject(montage1) = ", isObject($dd_vm));
MsgLog("10-verify: isObject(hidden_chart1) = ", isObject($dd_vc));

// If GetWindowObj("missing") ever falls back to "the most recently created
// window" (the no-arg behaviour, adv guide p.13), isObject would return 1 for
// a window that is NOT montage1 and HOTKEY A would never create anything.
// The title and name lines below expose that: they must say montage1.
if (isObject($dd_vm) == 1) {
  MsgLog("10-verify: montage1 title = ", $dd_vm.GetWindowTitle());
  MsgLog("10-verify: montage1 name  = ", $dd_vm.name);
  $dd_vm.ShowObject();
}

if (isObject($dd_vc) == 1) {
  MsgLog("10-verify: hidden_chart1 title = ", $dd_vc.GetWindowTitle());
  MsgLog("10-verify: hidden_chart1 name  = ", $dd_vc.name);
  FocusWindow hidden_chart1;
  GetRect;
  FocusWindow montage1;
  MsgBox("hidden_chart1 exists. GetRect popup = left,top,right,bottom." + "\n" +
         "Off-screen = hidden. On-screen = Windows clamped it; edit the" + "\n" +
         "WPos 10000 10000 line in HOTKEY A and press A again.");
} else {
  MsgBox("hidden_chart1 NOT found. Run HOTKEY A, then File > Save Desktop.");
}


// ---- HOTKEY C : SHOW --------------------------------------------------------
// "Move all hidden windows to the center of the screen. Hidden windows include
//  ... pop out windows that are out of the monitor display area."
//                                                    — das-hotkeys-guide.pdf p.21
// Keep this one bound permanently; it is how you reach hidden_chart1 to add or
// change studies. HOTKEY A re-parks it.
ShowAllHiddenWindows;
