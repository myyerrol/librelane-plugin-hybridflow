<div align="center">

# LibreLane Plugin HybridFlow

**Run commercial and open-source EDA tools from RTL simulation to GDSII signoff with LibreLane.**

Synopsys · Cadence · Siemens EDA · Yosys · OpenROAD · KLayout · Magic · and more

[Installation](#installation) · [Quick Start](#quick-start) · [Usage](#usage) · [License](#license)

</div>

---

HybridFlow adds two flows to LibreLane. [Commercial](librelane_plugin_hybridflow/flows/commercial.py) takes a Verilog design through simulation, synthesis, physical implementation and signoff. `OpenInCalibre` opens the resulting GDSII layout in Calibre DESIGNrev with the technology's layer names and colors.

Both flows use the LibreLane CLI and project configuration. For an open-source implementation, LibreLane's built-in `Classic` flow uses Yosys, OpenROAD, KLayout and Magic.

<details>
<summary>More about the 17 flow steps and signoff checks</summary>

The full flow runs these steps in order with simulation, clock tree synthesis and Calibre xRC enabled.

| Step IDs | Operation |
| --- | --- |
| `VCS` | Simulate the RTL |
| `DC` | Synthesize the design and check the mapped netlist |
| `Innovus.Floorplan`, `Innovus.Placement` | Plan the die, place pins, build the power grid and place cells |
| `Innovus.CTS`, `Innovus.Routing` | Build the clock tree, repair timing, route and export GDSII |
| `Calibre.Fill`, `Calibre.DRC`, `Calibre.Antenna`, `Calibre.LVS` | Add dummy fill and check design rules, antenna effects, connectivity and electrical rules |
| `Calibre.XRC` | Extract parasitics from the filled layout |
| `Tempus.SS`, `Tempus.FF` | Analyze timing and write SDF at both corners |
| `VCS.Gate`, `VCS.SDF.SS`, `VCS.SDF.FF` | Simulate the routed netlist at zero, maximum and minimum delay |
| `Checker.Signoff` | Check synthesis, physical verification, timing and simulation results |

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

Run the full commercial flow with the tag `baseline`. LibreLane saves the resolved configuration, logs and numbered step directories under `$PROJECT/runs/baseline/`. Give later experiments distinct tags to compare their timing and physical verification reports against this run.

```bash
librelane --manual-pdk --flow Commercial --run-tag baseline \
  "$PROJECT/config.yaml"
```

After the flow finishes, use the same tag to open the final GDSII layout in read-only mode. Calibre DESIGNrev loads the layer names, colors and display patterns from the technology files so you can inspect individual layers and routes.

```bash
librelane --manual-pdk --flow OpenInCalibre --run-tag baseline "$PROJECT/config.yaml"
```

## Usage

The examples use the Bash variables from [Quick Start](#quick-start). By default, LibreLane creates `$PROJECT/runs/RUN_YYYY-MM-DD_HH-MM-SS/`. A named run uses `$PROJECT/runs/<tag>/`. With `OpenInCalibre`, `--last-run` selects the most recently modified matching run that contains a final GDSII file.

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

For a read-only design checkout or a shared build workspace, create a dedicated directory for each run. LibreLane 3.0.19 accepts `--force-run-dir` as a hidden CLI option and writes the numbered steps and `final/` directly into that directory. Pass the same path when resuming the flow or opening the layout.

```bash
export RUN_DIR="$PWD/results/trial-01"
mkdir -p "$RUN_DIR"
librelane --manual-pdk --flow Commercial --force-run-dir "$RUN_DIR" "$PROJECT/config.yaml"
librelane --manual-pdk --flow OpenInCalibre --force-run-dir "$RUN_DIR" "$PROJECT/config.yaml"
```

### Stop and Resume a Run

Stop after Design Compiler to review the synthesized netlist before placement and routing. The quality of results report includes cell count, area and timing estimates. The wildcard matches the synthesis step whether or not RTL simulation ran first.

```bash
librelane --manual-pdk --flow Commercial --run-tag review --to DC "$PROJECT/config.yaml"
cat "$PROJECT"/runs/review/*-dc/qor.rpt
```

Resume with the same tag, PDK, standard cell library and extraction settings. LibreLane loads the latest saved `state_out.json` from that run. In this example, Innovus starts floorplanning with the netlist produced by Design Compiler.

```bash
librelane --manual-pdk --flow Commercial --run-tag review \
  --from Innovus.Floorplan "$PROJECT/config.yaml"
```

### Select a Parasitic Extractor

By default, Calibre xRC extracts parasitics from the filled GDSII and CDL after LVS. Tempus reads the RCworst SPEF for the slow corner (SS) and the RCbest SPEF for the fast corner (FF). The resulting timing reports and SDF files capture the effect of interconnect resistance and capacitance at each corner.

To extract from the Innovus routing checkpoint before dummy fill, start a separate run with `RCX_TOOL=Innovus`. When comparing this run with `baseline`, account for both the extraction tool and the presence of dummy fill in the layout.

```bash
librelane --manual-pdk --flow Commercial --run-tag prefill \
  -c RCX_TOOL=Innovus "$PROJECT/config.yaml"
```

### Inspect Outputs and Signoff

For the quick-start run, read the signoff report and the combined metrics. For an external run, keep the `RUN_DIR` value you passed to `--force-run-dir` and skip the first line.

```bash
export RUN_DIR="$PROJECT/runs/baseline"
cat "$RUN_DIR"/*-checker-signoff/signoff.rpt
python3 -m json.tool "$RUN_DIR/final/metrics.json"
```

The report marks failed checks with `FAIL` and diagnostic measurements with `INFO`. For a timing failure, identify the corner and check type in the report, then open `setup.rpt` or `hold.rpt` in the corresponding Tempus step directory. Use `resolved.json` to confirm the clock period, PDK and standard cell library used for that run.

The `final/` directory contains the exported files available at the last completed stage. A full run includes the following files and directories.

```text
final/
├── gds/          GDSII layout
├── def/          Routed design
├── nl/           Gate-level netlist
├── sdc/          Timing constraints
├── spef/         Extracted parasitics by RC corner
├── sdf/          Delays by timing corner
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
