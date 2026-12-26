<div align="center">

# LibreLane Plugin HybridFlow

**Run commercial and open-source EDA tools from RTL simulation to GDSII signoff with LibreLane.**

Synopsys · Cadence · Siemens EDA · Yosys · OpenROAD · KLayout · Magic · and more

[Installation](#installation) · [Quick Start](#quick-start) · [Usage](#usage) · [License](#license)

</div>

---

HybridFlow adds four flows to LibreLane. [Commercial](librelane_plugin_hybridflow/flows/commercial.py) takes a Verilog design through simulation, synthesis, physical implementation and signoff. [CommercialSignoff](#check-a-classic-run) checks the final layout of an existing Classic run with Calibre and Tempus. [CommercialSignoffDiff](#compare-two-classic-layouts) compares two layouts using the same commercial adapter. `OpenInCalibre` opens a Commercial GDSII layout in Calibre DESIGNrev with the technology's layer names and colors.

The flows use LibreLane's configuration and flow APIs. For an open-source implementation, LibreLane's built-in `Classic` flow uses Yosys, OpenROAD, KLayout and Magic.

<details>
<summary>More about the Commercial steps and signoff checks</summary>

The default five-view Commercial flow runs 30 steps with simulation and clock tree synthesis enabled. Enabling timing correlation adds five Tempus views and one comparison step.

| Step IDs | Operation |
| --- | --- |
| `SpyGlass` | Check the RTL with the `lint/lint_rtl` goal |
| `VCS` | Simulate the RTL |
| `DC` | Synthesize the design and check the mapped netlist |
| `Formality` | Verify the synthesized netlist against the RTL using DC's SVF guidance |
| `Innovus.Floorplan`, `Innovus.Placement` | Plan the die, place pins, build the power grid and place cells |
| `Innovus.CTS`, `Innovus.Routing` | Build the clock tree, repair timing, route and export GDSII |
| `Formality.PostRoute` | Compare the mapped DC netlist with the routed Innovus netlist |
| `Calibre.Fill`, `Calibre.DRC`, `Calibre.Antenna`, `Calibre.LVS` | Add dummy fill and check design rules, antenna effects, connectivity and electrical rules |
| `Calibre.XRC` | Extract parasitics from the filled layout |
| `Calibre.XRC.Typical` | Extract the nominal 25 °C SPEF when TT is selected |
| `Tempus.*` | Optional timing analysis for comparison or as the primary STA and SDF engine |
| `PrimeTime.*` | Check setup, hold, constraints, coverage and parasitic annotation and write SDF by default |
| `Checker.TimingCorrelation` | Compare both tools when `RUN_STA_CORRELATION` is enabled |
| `PrimeTime.SI.SS`, `PrimeTime.SI.FF` | Retain coupling for crosstalk delay and static noise analysis |
| `VCS.Gate`, `VCS.SDF.SS`, `VCS.SDF.FF` | Simulate the routed netlist at zero, maximum and minimum delay |
| `PrimePower.SS`, `PrimePower.FF` | Calculate average internal, switching, leakage and total power at both corners |
| `Voltus.StaticPower` | Calculate per-instance loads at SS using the extracted timing network and SDF simulation activity when available |
| `Spectre.StaticRail` | Solve the xRC VDD and VSS networks and screen branch currents against conservative process limits |
| `Checker.Signoff` | Check lint, equivalence, implementation, timing, simulation and power results |

The [signoff checker](librelane_plugin_hybridflow/steps/checker.py) flags missing measurements and failed checks in `signoff.rpt`. To investigate a failure, open the corresponding numbered step directory and inspect its logs, reports and `state_out.json`.

</details>

## Installation

HybridFlow uses the Python environment provided by LibreLane 3.0.19. You can keep the two repositories in separate locations. Start in the HybridFlow repository root with Nix installed and the commercial tools and their licenses available in your shell.

Set `LIBRELANE_ROOT` to the absolute path of your LibreLane 3.0.19 checkout. The directory should contain both `shell.nix` and the `librelane/` Python package.

```bash
export LIBRELANE_ROOT="/path/to/librelane"
nix-shell "$LIBRELANE_ROOT/shell.nix"
```

Inside the Nix shell, add the HybridFlow repository root to `PYTHONPATH`. LibreLane scans this path for plugin packages when it starts. Run both commands from the directory containing `librelane_plugin_hybridflow/`.

```bash
export PYTHONPATH="$PWD${PYTHONPATH:+:$PYTHONPATH}"
librelane --version
```

Check for the following entry in the version output. Keep this shell open for the remaining examples so the plugin and the exported paths stay available.

```text
Discovered plugins:
librelane_plugin_hybridflow -> 0.1.0
```

## Quick Start

Choose a LibreLane project and a PDK with a HybridFlow adapter. Set `PDK_ROOT` to the directory **containing** the PDK, `PDK` to its directory name and `PROJECT` to the directory containing `config.yaml`. The adapter supplies the selected technology's cell libraries, timing models, layer maps and verification rules.

```bash
export PDK_ROOT="/path/to/pdks"
export PDK="my_pdk"
export PROJECT="/path/to/design"
```

With `--manual-pdk`, LibreLane uses the local installation at `$PDK_ROOT/$PDK/`. The exported values provide defaults for `--pdk-root` and `--pdk`. Bash expands `$PROJECT` in the configuration file path. For a read-only project, follow [Run Outside the Design Directory](#run-outside-the-design-directory).

Run the full commercial flow. HybridFlow reserves a timestamped archive at the local start time. The numbered steps, logs, resolved configuration and final design views are in `out/`. The reproducible report lists implementation area, extracted timing, power, signoff decisions and links to each step. The pass percentage counts PASS over PASS + FAIL + REVIEW and excludes informational entries.

```bash
librelane --manual-pdk --flow Commercial \
  "$PROJECT/config.yaml"
```

```text
CXX_YYYY-MM-DD_HH-mm-SS/
├── out/
│   ├── 01-spyglass/
│   ├── ...
│   ├── resolved.json
│   └── final/
├── report.md
└── report_ai.md
```

An AI agent reads [AGENTS.md](AGENTS.md) before the run and writes the optional English engineering analysis after examining the native results. After the flow finishes, use the latest matching archive to open the final GDSII layout in read-only mode. Calibre DESIGNrev loads the layer names, colors and display patterns from the technology files so you can inspect individual layers and routes.

```bash
librelane --manual-pdk --flow OpenInCalibre --last-run "$PROJECT/config.yaml"
```

## Usage

The examples use the Bash variables from [Quick Start](#quick-start). Commercial creates `$PROJECT/runs/CXX_YYYY-MM-DD_HH-mm-SS/` by default. A named run uses `$PROJECT/runs/<tag>/`. With `OpenInCalibre`, `--last-run` selects the most recently modified matching run that contains a final GDSII file.

```bash
librelane --manual-pdk --flow OpenInCalibre --last-run "$PROJECT/config.yaml"
```

### Configure a Design

LibreLane's [`spm` example](https://github.com/librelane/librelane/tree/3.0.19/librelane/examples/spm) implements a 32-bit serial/parallel multiplier. It receives one operand a bit at a time on `x`, reads the other in parallel on `a` and shifts the product out on `y`. You can inspect its configuration and pin assignments directly in the LibreLane checkout selected during [Installation](#installation).

```bash
export SPM_DIR="$LIBRELANE_ROOT/librelane/examples/spm"
cat "$SPM_DIR/config.yaml"
cat "$SPM_DIR/pin_order.cfg"
```

The following fields from [`config.yaml`](https://github.com/librelane/librelane/blob/3.0.19/librelane/examples/spm/config.yaml) select the RTL, set a default 10 ns clock and specify separate constraints for implementation and signoff. LibreLane resolves `dir::` paths relative to the design directory. You can move the project as a unit and keep the same references to its sources, constraints and pin assignments.

```yaml
DESIGN_NAME: spm
VERILOG_FILES: dir::src/*.v
CLOCK_PERIOD: 10
CLOCK_PORT: clk
PNR_SDC_FILE: dir::src/impl.sdc
SIGNOFF_SDC_FILE: dir::src/signoff.sdc
IO_PIN_ORDER_CFG: dir::pin_order.cfg
```

The full configuration also defines the power grid and overrides selected defaults by PDK and standard cell library. The pin order file places the parallel input bus `a` on the north side, `rst` on the south, `clk` on the east and the serial ports `x` and `y` on the west.

<details>
<summary>More about testbenches and SDF simulation</summary>

HybridFlow discovers [`verify/spm_tb.v`](https://github.com/librelane/librelane/blob/3.0.19/librelane/examples/spm/verify/spm_tb.v) automatically. The testbench instantiates `spm` as `dut` and checks 20 products. To make these settings explicit in your own configuration, use the following values.

```yaml
TESTBENCH: dir::verify/spm_tb.v
TESTBENCH_TOP: spm_tb
SDF_INSTANCE: dut
TESTBENCH_COUNT: 20
```

The example testbench uses a 2 ns clock. For SDF simulation, supply a timed testbench that matches the selected clock period and input delays. The scoreboard expects lines of the form `expected <hex>, got <hex> (ok)`. The flow skips simulation when it finds no testbench or when `RUN_VCS` is false.

</details>

<details>
<summary>More about PDK and standard cell library selection</summary>

LibreLane reads the technology configuration from `$PDK_ROOT/$PDK/libs.tech/librelane/`. To select a library for the current shell, export `STD_CELL_LIBRARY` before running the flow. Use `--scl` to override it for a single command.

```bash
export STD_CELL_LIBRARY="my_cell_library"
```

When porting the flow to a new process, provide the [PDK variables](librelane_plugin_hybridflow/steps/variables.py), cell views, timing libraries, capacitance tables, verification decks and layer maps. Adapt the process settings, cell names, routing layers, fill rules and viewer paths in the [tool scripts](librelane_plugin_hybridflow/scripts/) to match the target technology.

</details>

### Run Outside the Design Directory

Use LibreLane's hidden `--force-run-dir` option with an existing output parent. For a fresh Commercial run the plugin creates a new `CXX_*` archive there. Supply an existing archive path to resume or view that exact run. Previous flat run directories also work.

```bash
export RESULTS="$PWD/results"
mkdir -p "$RESULTS"
librelane --manual-pdk --flow Commercial --force-run-dir "$RESULTS" "$PROJECT/config.yaml"
```

### Check a Classic Run

Select the commercial PDK adapter and cell library that match the layout. In the Bash and YAML examples below, replace `RUN_AAAA-AA-AA_AA-AA-AA` with the exact directory name of a completed Classic run. The plugin uses LibreLane's PDK and logging options.

```bash
export CLASSIC_RUN="/path/to/design/runs/RUN_AAAA-AA-AA_AA-AA-AA"
export SIGNOFF_PARENT="/path/to/reviews"
python3 -m librelane_plugin_hybridflow --manual-pdk \
  --signoff-src "$CLASSIC_RUN" --force-run-dir "$SIGNOFF_PARENT"
```

`--force-run-dir` selects the parent of the new signoff archive. By default, the parent is `runs/` under the design directory recorded in the Classic configuration. Use `--design-dir` to supply a local design directory when the archived path is unavailable.

```text
SIGNOFF_YYYY-MM-DD_HH-MM-SS/
├── src/
│   └── RUN_AAAA-AA-AA_AA-AA-AA/
└── out/
    ├── runs/
    │   └── RUN_YYYY-MM-DD_HH-MM-SS/
    ├── report.md
    └── report_ai.md
```

The signoff archive's timestamp comes from the current check's local start time. Each invocation copies the entire Classic directory under its original name and runs `CommercialSignoff` against the copy. The English report uses a fixed format, relative links and values from the saved verification reports and metrics. Identical measurements produce byte-identical reports. Exit status 2 indicates a failed commercial decision or a flow error. Check `report.md` for the verdict.

The plugin writes `report.md`. An AI agent following [AGENTS.md](AGENTS.md) writes a detailed English review in the adjacent `report_ai.md` after the run, including checks that report violations. The directory examples show both files for agent-assisted runs.

<details>
<summary>Run CommercialSignoff directly with the LibreLane CLI</summary>

Save this configuration as `$PROJECT/signoff.yaml` in a separate writable design directory.

```yaml
DESIGN_NAME: spm
CLASSIC_RUN: /path/to/design/runs/RUN_AAAA-AA-AA_AA-AA-AA
CLOCK_PORT: clk
CLOCK_PERIOD: 10
```

```bash
librelane --manual-pdk --flow CommercialSignoff --run-tag review-classic \
  "$PROJECT/signoff.yaml"
cat "$PROJECT/runs/review-classic/report.md"
```

The [flow](librelane_plugin_hybridflow/flows/commercial_signoff.py) snapshots `resolved.json`, `final/metrics.json` and the primary GDSII, unpowered and powered Verilog netlists and SDC from `final/{gds,nl,pnl,sdc}/`. The import step records SHA-256 hashes in `inputs.json`. Keep the output directory outside the source run. Calibre checks the submitted geometry directly, including its existing fill.

</details>

<details>
<summary>Reading the ten signoff steps</summary>

| Steps | Evidence |
| --- | --- |
| 01 | Classic input copies and hash manifest |
| 02–04 | Calibre DRC, antenna, raw LVS against the powered netlist and ERC |
| 05 | Diagnostic LVS and a list of excluded supply-only FILL and TAP instances with empty library CDL definitions |
| 06 | Calibre xRC SPEF at RCworst and RCbest after a successful device comparison |
| 07–08 | Tempus SS and FF timing, parasitic annotation, coverage, untested checks and SDF |
| 09–10 | Signoff report and the final pass or fail decision |

Tempus uses the archived OpenSTA constraints, including their original clock and I/O values. The importer accepts a declarative subset of `write_sdc` and reports unsupported commands with their line numbers. Review `untested.rpt` and `unconstrained.rpt` alongside the timing summaries.

Raw LVS remains a required check even when the diagnostic CDL matches. A completed check with violations returns a nonzero exit status and records `signoff_passed: false` in `final/metrics.json`. If extraction cannot start because device LVS failed, inspect the two LVS reports before resuming.

</details>

### Compare Two Classic Layouts

Choose two completed Classic runs with distinct directory names. Replace the A and B placeholders with their respective timestamps. Use the same commercial PDK and cell library for both. The plugin preserves the order of the arguments, so a positive difference means that B has a higher value than A.

```bash
export CLASSIC_RUN_A="/path/to/design/runs/RUN_AAAA-AA-AA_AA-AA-AA"
export CLASSIC_RUN_B="/path/to/design/runs/RUN_BBBB-BB-BB_BB-BB-BB"
export SIGNOFF_PARENT="/path/to/reviews"
python3 -m librelane_plugin_hybridflow --manual-pdk \
  --signoff-src-a "$CLASSIC_RUN_A" --signoff-src-b "$CLASSIC_RUN_B" \
  --force-run-dir "$SIGNOFF_PARENT"
```

The [comparison flow](librelane_plugin_hybridflow/flows/commercial_signoff_diff.py) copies both inputs into a new archive named for the local start time. The default parent is the first design's `runs/` directory. Supply `--design-dir` for a relocated design or `--force-run-dir` for a specific archive parent.

```text
SIGNOFF-DIFF_YYYY-MM-DD_HH-MM-SS/
├── src/
│   ├── RUN_AAAA-AA-AA_AA-AA-AA/
│   └── RUN_BBBB-BB-BB_BB-BB-BB/
└── out/
    ├── diff-a/
    │   ├── runs/RUN_YYYY-MM-DD_HH-MM-SS/
    │   ├── report.md
    │   └── report_ai.md
    ├── diff-b/
    │   ├── runs/RUN_YYYY-MM-DD_HH-MM-SS/
    │   ├── report.md
    │   └── report_ai.md
    ├── report.md
    └── report_ai.md
```

Each side runs `CommercialSignoff` with its own archived SDC and produces the standard Classic versus commercial report. The flow continues to B after signoff violations on A. A completed comparison with failed checks exits with status 2.

The English `out/report.md` reads the tables in `diff-a/report.md` and `diff-b/report.md` and aligns measurements by section and name. It shows both values and the difference B minus A for numeric measurements. Missing values appear as `N/A`. An AI agent following [AGENTS.md](AGENTS.md) writes an independent `report_ai.md` beside each layout report and a comparative review in `out/report_ai.md`.

### Stop and Resume a Run

Stop after Design Compiler to review the synthesized netlist before placement and routing. The quality of results report includes cell count, area and timing estimates. The wildcard matches the synthesis step whether or not RTL simulation ran first.

```bash
librelane --manual-pdk --flow Commercial --run-tag review --to DC "$PROJECT/config.yaml"
cat "$PROJECT"/runs/review/out/*-dc/qor.rpt
```

Resume with the same tag, PDK, standard cell library and extraction settings. LibreLane loads the latest saved `state_out.json` from that run. Formality checks the mapped netlist against the input RTL before Innovus starts floorplanning.

```bash
librelane --manual-pdk --flow Commercial --run-tag review \
  --from Formality "$PROJECT/config.yaml"
```

### Size the Core and Select Timing Views

For relative sizing, Innovus derives dimensions from the design, `FP_CORE_UTIL` (percent) and `FP_ASPECT_RATIO` (height divided by width). The adapter supplies `FP_DEFAULT_UTIL` when the project omits utilization. `FP_CORE_MARGINS` sets left, bottom, right and top clearance in microns. For fixed bounds, specify `DIE_AREA` and optionally `CORE_AREA`. The floorplan step records the snapped boxes in `geometry.rpt` and the achieved area and utilization in the metrics.

`STA_CORNERS` selects post-route timing views. SS and FF drive implementation and gate simulations. The default adapter also provides two cross-corner stress checks and a nominal view. The stress checks reuse the opposite extracted RC network with its original extraction temperature.

| View | Cell library | SPEF and extraction temperature |
| --- | --- | --- |
| `SS` | SS | RCworst, 125 °C |
| `FF` | FF | RCbest, −40 °C |
| `SS_RCbest` | SS | RCbest, −40 °C |
| `FF_RCworst` | FF | RCworst, 125 °C |
| `TT` | TT | TYP, 25 °C, Calibre xRC only |

### Select the Timing Engine

Calibre xRC extracts signoff parasitics from the filled GDSII and CDL after LVS. Innovus estimates RC during implementation. Existing projects may specify `RCX_TOOL: XRC` or omit it. The PDK adapter supplies `SS_DB` and `FF_DB` matching the Liberty views, plus `TT_DB` for nominal PrimeTime timing.

The primary engine writes one SDF per selected view. VCS uses the SS maximum and FF minimum delays. PrimeTime includes preset and clear delays and preserves negative timing checks with SDF 3.0 SETUPHOLD and RECREM records. The default project settings are

```yaml
STA_TOOL: PrimeTime
RUN_STA_CORRELATION: false
```

| `STA_TOOL` | `RUN_STA_CORRELATION` | STA engines | VCS SDF source | PrimeTime SI |
| --- | --- | --- | --- | --- |
| `PrimeTime` | `false` | PrimeTime | PrimeTime | SS and FF |
| `Tempus` | `false` | Tempus | Tempus | Skipped |
| `PrimeTime` | `true` | Tempus and PrimeTime | PrimeTime | SS and FF |
| `Tempus` | `true` | Tempus and PrimeTime | Tempus | SS and FF |

Use a fresh run when changing the timing engine or enabling comparison. PrimePower uses `pt_shell` in every configuration. To compare both engines with the default SDF source, run

```bash
librelane --manual-pdk --flow Commercial -c RUN_STA_CORRELATION=true "$PROJECT/config.yaml"
```

To run Tempus as the sole STA engine, use

```bash
librelane --manual-pdk --flow Commercial -c STA_TOOL=Tempus "$PROJECT/config.yaml"
```

With comparison enabled, `correlation.tsv` records PrimeTime minus Tempus in picoseconds, critical path identity, failing endpoints, clock counts and annotation coverage. Set `STA_CORRELATION_LIMIT_PS` only in this mode. The limit applies to slack when the reported path group, startpoint, endpoint and endpoint transition agree. Differences between distinct worst paths are listed separately. Both engines contribute to the signoff decision.

### Review Signal Integrity and Power

PrimePower uses the gate-level VCD from each corner's SDF simulation. The flow derives the DUT scope from `TESTBENCH_TOP` and `SDF_INSTANCE`. When VCS is disabled, PrimePower estimates switching activity without simulation vectors. The activity report records how many nets received activity from a file. The checker validates the measurements and their inputs. Set `POWER_BUDGET_UW` to enforce a maximum average power in each view, and `POWER_MIN_ACTIVITY_PCT` to enforce the fraction of nets with file activity. Both thresholds are optional. A positive activity threshold requires simulation data.

When enabled, PrimeTime SI reads each primary SPEF with coupling retained. The step records coupled net counts, timing changes, early and late bottleneck rankings, internal victim and aggressor details, and static noise violations. Default noise margins trigger `REVIEW`. Missing margins and violations fail the checker. The following example applies project limits in microwatts and percent.

```bash
librelane --manual-pdk --flow Commercial \
  -c POWER_BUDGET_UW=200 -c POWER_MIN_ACTIVITY_PCT=95 "$PROJECT/config.yaml"
```

With Calibre xRC, keep the original `RCworst/raw.spef` beside the timing SPEF when resuming. The rail check uses its supply ports as ideal sources, the extracted resistances at 125 °C and constant loads derived from Voltus at 1.08 V. Spectre computes the DC operating point. `voltage.tsv` lists effective supply by instance and `branches.tsv` lists absolute branch currents. Set `RAIL_MIN_VOLTAGE` in volts to enforce an effective supply floor.

The adapter reads the 110 °C DC limits from `RAIL_EM_MANUAL` with `pdftotext`. SPEF omits layer and cut geometry, so the screen compares every branch against the minimum-width metal bound and the single-cut via limit. Exceedances require geometry review. This block-level estimate excludes package impedance, dynamic droop, temperature extrapolation and foundry EM qualification.

### Inspect Outputs and Signoff

Set `RUN_DIR` to the output printed by Commercial. For example, the named run above uses

```bash
export RUN_DIR="$PROJECT/runs/review/out"
cat "$RUN_DIR"/*-checker-signoff/signoff.rpt
python3 -m json.tool "$RUN_DIR/final/metrics.json"
```

A clock or asynchronous reset path is listed separately from an unconstrained data endpoint. Each active STA engine lists affected pins in `review.rpt`. PrimeTime records edge and delay details in `unconstrained.rpt` and counts distinct startpoint and endpoint pairs. The checker reports `REVIEW` while any pulse checks remain unresolved. In that state `signoff_passed` is false. For an independently verified asynchronous reset, `STA_PULSE_WAIVERS` maps an exact `corner:instance/pin` to its review reason. A waiver only applies to that reset pin and the missing endpoint clock diagnosis. The original counts stay visible.

The run-level `report.md` summarizes each category, lists every recorded measurement and decision, and links to native evidence and deliverables. A failed signoff returns a nonzero exit code and preserves the decision in `final/metrics.json`. A partial run has an `INCOMPLETE` report. The optional English `report_ai.md` is a separate engineering review written by an agent following [AGENTS.md](AGENTS.md).

The report marks failed checks with `FAIL` and diagnostic measurements with `INFO`. For a timing failure, identify the corner and check type in the report, then open `setup.rpt` or `hold.rpt` in the corresponding Tempus or PrimeTime step directory. Review `verification.rpt` in the Formality directory for compare points and `activity.rpt` and `power.rpt` in each PrimePower directory for power estimates. Use `resolved.json` to confirm the clock period, PDK and standard cell library used for that run.

The `final/` directory contains the exported files available at the last completed stage. A full run includes the following files and directories.

```text
final/
├── gds/          GDSII layout
├── def/          Routed design
├── nl/           Gate-level netlist
├── sdc/          Timing constraints
├── spef/         Extracted parasitics by RC corner
├── sdf/          Delays by timing corner
├── svf/          Synthesis guidance for Formality
├── vcd/          Switching activity by timing corner when VCS is enabled
├── metrics.json  Combined flow metrics
└── metrics.csv   The same metrics in CSV format
```

<details>
<summary>More about regression tests</summary>

Run the [plugin tests](test/) from the repository root inside the Nix shell. They cover plugin discovery, flow registration, pin placement, extraction and signoff checks.

```bash
python3 -m unittest discover -s test -v
```

</details>

## License

This repository is licensed under the [Apache License 2.0](LICENSE).
