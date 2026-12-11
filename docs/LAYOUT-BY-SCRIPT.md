# Building windows by script

The CMD API does two things: FIX-style order and account calls, and executing scripts and
hotkeys. Building a desktop uses only the second. Every window, its place on screen and its
content come from hotkey script text sent with `SCRIPT`. The tool is `tools/das_layout.py`.
Layout files live in `scripts/layout/` (the example) or the gitignored `scripts/local/`.

Evidence labels follow `docs/spec/REQUIREMENTS.md`: **[V]** seen on a build with the source
named, **[D]** documented in a manual, **[I]** inferred and untested.

## What a script builds

| Part | Script | Evidence |
|---|---|---|
| A window of any type | `NewWindow Montage` (or Chart, TimeSale, MarketView, Position, …) | **[V]** 2026-09-20, `10-ensure-default-desktop.das` |
| Its name | **Not by script.** `$w = GetWindowObj(); $w.name = "x";` after `NewWindow` put the name on an existing window: over the CMD API on 2026-11-19 (three names one window late, one on DAS's Internal Message window), and from pressed hotkeys on 2026-12-11 (the montage renamed `hidden_chart1`). The tool creates and names nothing; the operator opens each window and names it by hand (right-click title bar → Name). Renaming a window addressed **by name** is safe | **[V]** 2026-11-19 10:19, 2026-12-11 (`docs/DEFAULT-DESKTOP.md`) |
| Size and place | `SetPopOut Y; WSize w h; WPos x y;`. Size before move | **[V]** 2026-09-20 |
| Title bar | `TitleBar Y` or `TitleBar N` | **[D]** adv guide p.9 |
| Montage symbol | `$w.SYMBOL = "SPY";` | **[V]** `10-ensure` |
| Chart symbol | `Symbol SPY` | **[D]** hotkeys guide p.15 |
| Chart timeframe | `MinuteChart 5 10d`, `DayChart 1d 150d` | **[D]** hotkeys guide p.15 |
| Chart studies, colours, panes | `LoadSetting ema9-and-sma34.cst`, a file saved from the chart's menu. `.cst` is binary, so the tool loads files you already saved and never writes one | **[D]** p.15. The install holds 9 `.cst` files |
| A montage with its buttons and their scripts | `DuplicateWindow` on a template window, then name the copy by hand: renaming it by script has the same race | **[D]** hot buttons guide p.12–13 |
| A button's face | `GetCustButObj("dash_box")`, then `.text`, `.BkColor`, `.FgColor` | **[V]** 2026-11-18 |
| A button's action | The button runs `ExecHotkey("name");`, and `tools/gen_htk.py` writes that hotkey | **[V]** format 2026-11-19; loading it is L3 |
| Linking windows | `$w.LinkColor = "Blue";` on each window. Same colour means linked: a montage symbol change moved the chart, and after the chart was set to Green it stayed put. `LinkTo` (mouse drag) is not needed | **[V]** 2026-11-19, drill windows with a control |
| Closing a window | `SCRIPT <name> Close;`. DAS refuses an unknown name, so nothing else closes | **[D]** adv guide p.9; the refusal is **[V]** |

## What a script cannot do

- **Create a button by command.** No command does it **[V 2026-11-18]**. But a whole button
  panel is a `.cbf` file that `tools/gen_htk.py cbf` writes, and DAS loads it from the button
  window's menu (one click) **[V 2026-11-19]**. See *Button panels* below.
- **Keep names across a restart.** Only File > Save Desktop does **[V 2026-09-28]**. The tool
  never saves the desktop, because that overwrites the operator's saved layout.

## Button panels (`.cbf`)

A montage's hot buttons save and load as one `.cbf` file from the button window's menu. The
format, read from a DAS 5.8.4.8 export and rewritten byte for byte: `cbffile`, version 36,
length, button count, then per button its name, text, script, type, width, text colour and
background colour (Windows BGR), and a 9-byte tail. `gen_htk.py cbf scripts/htk/montage3.json`
writes `scripts/local/montage3-montage3.cbf` from the manifest: each `button` entry becomes a
button running `ExecHotkey("<hotkey>");`, and `panels` adds display-only buttons such as
`dash_box`. **[V 2026-11-19]** the operator loaded a generated panel into montage3, and
`GetCustButObj` found all four buttons by name with their generated text.

## Chart settings (`.cst`)

Studies reach a chart only as a whole `.cst` (`LoadSetting X.cst`). No command adds one study;
`StudyConfig` only opens the dialog. `tools/gen_cst.py` copies
a `.cst` you saved and patches moving averages and study names:

```sh
tools/gen_cst.py list ema9-and-ema21.cst                      # studies: type, name, MA period/type
tools/gen_cst.py make ema9-and-ema21.cst --ma 2:sma:50 --name 1:EMA9 --name 2:SMA50 \
    -o scripts/local/ema9-sma50.cst --install
```

- A study record is u32 LEN, u32 2, a 20-byte **type** (`Moving Average`, `Price`), then the
  study's **name** as a NUL-terminated string, defaulting to the class (`StudyMovingAvg`).
  A moving average's name is followed by a u32 period and a u32 type (0 = SMA, 2 = EMA).
- **[V 2026-11-21]**, on paper:
  - patching EMA 21 to SMA 50 loaded and drew (t2);
  - writing a name into the *type* field loaded with no error, but the study vanished (t3);
  - renaming in Study Config changed only the name string and LEN, by the length
    difference (107 to 97), and the tool's rename produces that record byte for byte.
  - t5 (EMA 9 named `EMA9`, SMA 50 named `SMA50`, both generated) loaded and drew; Study
    Config listed `EMA9 / Moving Average / Expone@9` and `SMA50 / Moving Average / Simple@50`.
- **[V 2026-11-21 08:44 ET]** `GetStudyVal` reads generated names: on montage3_chart1 with
  t5 loaded, `SMA50` and `EMA9` each returned a price-level number. A name not on the chart (`ATR(14)`)
  returns **0 with no script error**, so a script must treat 0 as "study missing".
- While a chart's Configuration dialog is open, scripts sent over the API wait. Three sent
  from short-lived connections were never run after it closed; resent, they ran at once.
- A study missing from the template (VWAP, ATR) cannot be added: save a template that has it.
- A `.cst` holds an account ID and symbol history, so `*.cst` is gitignored and `list` prints
  neither.

## Lines on a chart (trend-line objects)

The manuals give one drawing call that takes a price, `DrawHorzLineWithPrice(price, color)`
**[D adv p.37]**. The chart object has more, in no manual, found with `ShowObject()` on
DAS 5.8.4.8 **[V 2026-11-21, replay]**:

- `$t = $chart.CreateTrendLine("rayline");` returns a trend-line object. `"horizline"` and
  `"trendline"` also work; `"ray"` returns no object.
- Its properties: `Name`, `Type` (read back as `Ray Line`), `Price`, `Time`, `Price1`, `Time1`,
  `color` (a BGR integer: 65280 is green), `LineStyle`, `LineWidth`, `Visible`, `Global`,
  `LabelTextColor`, `LabelBgColor`. Functions: `Delete()`, `SendToGlobal()`, `SendToGlobalTF()`.
- The line exists as soon as it is created. There is no save call: `save()`, used in examples
  on the web, raised `Function save not exist for Object!`.
- A ray needs two points. `$chart.GetBar(-1).Time` (text like `20261120 05:48:00`) can be
  assigned to `Time` as it is; it reads back as `2026/11/20 05:48:00`.
- `$chart.GetTrendline("name")` finds a line by name, and returns no object for a name that is
  not there. That gives delete-then-redraw without `RemoveAllTrendLines`, which would also
  delete the operator's own lines.
- Lines drawn by hand or by `DrawHorzLineWithPrice` carry a default name (`TrendLineHoriz`,
  `TrendLineRay`), so they cannot be told apart by name. Name every line a script draws.
- A montage hotkey can draw on a chart through the chart's window object; no focus change is
  needed.

`scripts/41-montage3-atr-entry.das` uses this to draw rays at 1R, 2R and 3R from the entry bar,
named `M3_1R`, `M3_2R`, `M3_3R`, replaced on the next entry on that symbol.

The same `ShowObject()` list shows an `AddStudy` chart command. It is untested **[I]**, and it
may contradict the statement above that no command adds a study.

## The tool

```sh
tools/das_layout.py build scripts/layout/example.json          # dry run: every SCRIPT line
tools/das_layout.py build FILE --send                          # report missing, configure new ones
tools/das_layout.py build FILE --send --reconfigure            # also re-apply place and content
tools/das_layout.py check FILE                                 # which windows exist
tools/das_layout.py close FILE --send                          # close this file's windows only
tools/das_layout.py script FILE -o scripts/local/layout.das    # one script for a hotkey
```

- `--send` never creates or names a window. A missing name is reported with what to open and
  what to name it. A present window is configured only once (again with `--reconfigure`), and
  only after its kind is checked by name; the DAS log is read for script errors.
- It refuses order tokens, and the commands `SaveDesktop`, `SaveLayout`, `ClearDesktop`,
  `SwitchDesktop` and `Close`, in any payload it builds.
- The `.cst` names are checked against the install before anything is sent.
- `script` writes the same layout as one hotkey script, for the Desktop Load Script or a key:
  it logs each missing window and configures each present one.

## Live drills (paper, and not while trading: every new window takes focus)

1. `build scripts/layout/example.json --send` with nothing open. Expect four `MISSING` lines,
   each saying what to open and what to name it, and nothing created.
2. Open and name `lay_m1`, `lay_c1`, `lay_c5` by hand; duplicate `montage1` and name the copy
   `lay_m2`. Run again: expect `updated` for each, and the charts showing their `.cst` studies.
3. Run it again. Expect `present` for every window. Does the `lay_m2` copy keep its buttons?
4. `close scripts/layout/example.json --send`. Expect every `lay_` window gone and
   `montage1` untouched.
