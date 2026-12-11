# Default Desktop — `montage1` and `hidden_chart1`

Two windows every advanced script in this repo can address by name. This is the base
layer; the Fashionably Late layout in `DESKTOP-FASHIONABLY-LATE.md` sits on top of it and
uses its own `fl*` names.

| Window | Type | Where | Purpose |
|---|---|---|---|
| `montage1` | Montage | popped out, top-left | The montage scripts trade through. `GetWindowObj("montage1")` |
| `hidden_chart1` | Chart | popped out, parked off-screen | A chart nobody looks at. Scripts read its studies: `GetWindowObj("hidden_chart1").GetStudyVal("...")` |

Names are exact: lowercase, underscore, no spaces. Window-name case sensitivity is not
documented, so do not rely on `Montage1` matching.

## Why a script can do this at all

Naming a window used to mean right-clicking its title bar. The advanced guide shows it is a
writable property on the window object:

```
NewWindow Montage;
$myMontage = GetWindowObj();
$myMontage.name = "montageWindow";
```
— *das-advanced-hotkey-guide.pdf p.13*

`GetWindowObj()` with no argument is documented to return the window just created, and
until 2026-12-11 `10-ensure-default-desktop.das` was built on that. On the build it is a
race (see *2026-12-11* below): the name can land on an existing window. HOTKEY A now only
checks and parks; the two windows are created and named by hand. Renaming a window that you
address **by name** is safe.

## What "hidden" means

DAS has its own definition, and it is geometric:

> "Hidden windows include child windows that are out of the main window display area and
> pop out windows that are out of the monitor display area."
> — *das-hotkeys-guide.pdf p.21*

So `hidden_chart1` is a popped-out chart moved past the edge of every monitor with
`WPos 10000 10000`. It keeps updating. `StopChartUpdate` was rejected because the chart
exists precisely to feed `GetStudyVal()`.

To get it back on screen:

```
ShowAllHiddenWindows;
```
> "Move all hidden windows to the center of the screen." — *das-hotkeys-guide.pdf p.21*

Re-run HOTKEY A of `10` to park it again. It checks first that `hidden_chart1` really is a
chart and `montage1` is not, and refuses to park otherwise.

## Verified on David's build, 2026-09-20

HOTKEY A and HOTKEY B both produced the expected results. That settles the three questions
the manuals leave open:

| Question | Answer |
|---|---|
| `GetWindowObj("missing")` | Returns a non-object. `isObject()` is `0`, no script error. The guards in `00`, `06`, `07`, `08`, `10` are sound; the old comment in `02` saying it errors was wrong and has been corrected. |
| `GetWindowObj()` right after `NewWindow` | **Failed on first run**: `ScriptError:100 Missing Object` at the `.name` line, leaving an unnamed montage. `NewWindow` is asynchronous. `10` now does `Wait(500)` between the two, then checks `isObject` and stops with instructions instead of a raw error. |
| `.name` on a chart window | Writable, same as the montage. `hidden_chart1` came back by name. |
| `WPos 10000 10000` | Y held (10063), X was clamped to 6162, the virtual desktop edge. Off-screen either way, so hidden. `GetRect` reports left,top,right,bottom in a popup. |
| `WSize` after an off-screen `WPos` | Did not take: the window measured 135 × 62. `10` now sizes before it moves. |

## Procedure

1. **Enable advanced scripting.** Setup → Other Configuration → *Hotkey Advanced Script*.
2. **Bind the three blocks of `scripts/10-ensure-default-desktop.das`** to three hotkeys. A and B
   can be throwaway keys; keep C (`ShowAllHiddenWindows`) bound for good.
3. **If an earlier run left an unnamed montage or chart behind**, close it first, or name it
   by hand (right-click title bar → Name). Otherwise you end up with a spare window.
4. **Create the two windows by hand.** Open a montage and a chart; right-click each title bar
   → Name → `montage1` and `hidden_chart1`. Link both to the same colour so the chart follows
   the montage's symbol; a chart with no symbol reads 0 from every study.
5. **File → Save Desktop.** Not optional:
   > "Give Montage window a name and then save desktop so restarting DAS will keep montage
   > name" — *das-advanced-hotkey-guide.pdf p.35*
6. **Add studies to `hidden_chart1`.** Press HOTKEY C to bring it on screen, then Chart →
   Study Config.
   Study configuration is not scriptable. Name each study in the Name field; that string
   is what `GetStudyVal()` resolves.
7. **Press HOTKEY A.** It checks both windows by type and parks the chart, or logs what is
   wrong and stops. Then **File → Save Desktop** again.
8. **Press HOTKEY B** whenever you want proof: it logs `isObject`, title, and name for both
   windows and runs `GetRect` on the chart. The title and name lines must say `montage1`
   and `hidden_chart1`.

`00-fl-desktop-load.das` checks for both names on every startup and reports whichever is
missing. It never creates them.

## Constraints specific to this feature

- Unique names. "We cannot use the same name for different windows." — *adv guide p.13*
- Geometry is literal in `10`. Whether `WPos` expands `$variables` is still undocumented and
  untested; every manual example uses literals.
- Repo-wide rules (no single quotes, parenthesised `&&`/`||`, `SetPopOut Y` before `WPos`)
  are in `docs/CONSTITUTION.md` §10 and `docs/spec/grammar.md`.

## Open naming split — decide before building on this

`06`/`07`/`08` and `04` F1 already address `montage1`. `01` builds a montage at the same
0,0 520×900 geometry and asks you to hand-name it `flMontage`, which `04` F11/F12 read.
Run both `01` and `10` and you get two montages stacked at the same pixel under two names.
`10` proves naming is scriptable, so the clean fix is for `01` to set `.name` itself and
for one name to win. That is a separate change; nothing here decides it.

## 2026-09-28 — what a crash-restart does to the names

DAS crashed at about 08:20 ET and was restarted. Afterwards `hidden_chart1` (saved with the
desktop on 09-20) was present and `montage1` was not: the montage had been named after the last
Save Desktop. The name was restored by hand (right-click the title bar > Name) and verified over
the CMD API; the desktop was then saved. Two script-language facts came out of the same morning
and are now baked into the scripts: a variable initialised to an empty string does not exist as
far as DAS is concerned, and a one-line `} else {` fails to load. Neither window needs to be
popped out for the scripts to find it; only the off-screen parking of `hidden_chart1` does.

## 2026-12-11 — the naming race (DAS 5.8.5.1)

`hidden_chart1` was missing, so HOTKEY A was run: first injected with `SCRIPT montage1`, then
pressed by hand after a restart. Each time, `GetWindowObj()` after `NewWindow Chart; Wait(500)`
returned an existing window, and the `.name` line renamed it. By the end the montage was named
`hidden_chart1`, a non-chart window was named `montage1`, and the park step had sent the
montage to `WPos 10000 10000` with its title bar off, so it appeared and vanished. A guard
on `GetWindowTitle()` missed it because 5.8.5.1 returns the real title text.

Repaired without restarting the build: rename by name through a temporary name
(`hidden_chart1` → `swap_tmp`, `montage1` → `hidden_chart1`, `swap_tmp` → `montage1`),
`FocusWindow montage1; TitleBar Y; ShowAllHiddenWindows;`, rename the stray window out of the
way, then a chart opened and named by hand, `LoadSetting` of a `.cst` whose studies carry the
names the scripts use, and Save Desktop. Evidence and the probes behind it are in
`docs/CMD-API-TESTING.md`. HOTKEY A was rewritten the same night to check, type-test with
`.Route`, and park; it no longer creates anything. Not yet run live after the rewrite.
