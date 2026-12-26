"""Compare two complete implementation records without reinterpreting signoff."""
from decimal import Decimal
import math
import os
from pathlib import Path
import re
from urllib.parse import quote

from .commercial_report import commercial_markdown, stage_directories
from .diff_report import difference
from .report import classic_settings, measurement, table
from .signoff_evidence import read_json
from .steps.signoff import digest


def number(value, scale=1):
    if isinstance(value, (float, int)) and not isinstance(value, bool):
        if math.isfinite(value):
            return f"{Decimal(str(value)) * scale:.6f}".rstrip("0").rstrip(".")
        return "N/A"
    return measurement(value)


def classic_stages(source, root):
    lines = ["## Classic step evidence", "", "Values are taken from the saved state at each step. "
             "An unchanged value may come from an earlier step.", "",
             "| Step | State | Instances | Area (µm²) | Setup (ns) | Hold (ns) |",
             "| --- | --- | ---: | ---: | ---: | ---: |"]
    stages = {}
    paths = [path for path in source.glob("[0-9]*-*") if path.is_dir() and path.name.split("-")[0].isdigit()]
    for path in sorted(paths, key=lambda path: int(path.name.split("-")[0])):
        state = read_json(path / "state_out.json")
        values = state.get("metrics", {})
        if state:
            stages[path.name.split("-", 1)[1]] = values
        status = "Completed" if state else "No output state"
        row = [number(values.get(key)) for key in ("design__instance__count", "design__instance__area",
                                                  "timing__setup__ws", "timing__hold__ws")]
        link = quote(os.path.relpath(path, root))
        lines.append(f"| [{path.name}]({link}/) | {status} | " + " | ".join(row) + " |")
    return stages, lines + [""]


def write_comparison(root: Path, classic: Path, commercial: Path, failures, *, archived):
    report = root / "report.md"
    config = read_json(commercial / "resolved.json")
    reference = classic_settings(classic, read_json(classic / "resolved.json"))
    a = read_json(classic / "final/metrics.json")
    b = read_json(commercial / "final/metrics.json")
    stages, evidence = classic_stages(classic, root)
    status = b.get("signoff_status", "INCOMPLETE")
    outcome = "Completed with errors" if failures else "Completed"
    commercial_stages = stage_directories(commercial) if commercial.is_dir() else {}
    linked = [name for name, path in commercial_stages.items() if path.is_symlink()]
    if not a or status == "INCOMPLETE":
        outcome = "INCOMPLETE"
    elif linked:
        outcome += " using linked checkpoints"
    source = classic.name if archived else "new Classic run"
    link = quote(os.path.relpath(classic, root))
    lines = ["# CommercialVsClassicAll", "",
             f"**{outcome} · Commercial verdict {status}**", "",
             f"A — [{source}]({link}/) · B — [Commercial]({commercial.name}/)", "",
             "A and B are independently implemented layouts. Each result applies to its own layout and "
             "rule set. CommercialVsClassicSignoff evaluates an existing Classic GDS against commercial rules.", "",
             "B − A uses the displayed values. N/A denotes missing or nonnumeric evidence. "
             "Reported cell counts depend on buffering, physical cells and each tool's accounting.", ""]
    if archived:
        lines += ["The project was resolved locally for B. Matching top and clock settings alone cannot "
                  "establish the RTL revision used for A.", ""]
    if linked:
        lines += ["**Inherited commercial evidence** — " + ", ".join(linked) + ". "
                  "These measurements come from linked step directories. "
                  "The checker verdict includes these inherited results.", ""]
        if (commercial / "checkpoint.json").is_file():
            lines += [f"[Checkpoint provenance and input verification]({commercial.name}/checkpoint.json)", ""]
    if failures:
        lines += ["Execution errors in " + ", ".join(item.split(":", 1)[0] for item in failures)
                  + ". Review the corresponding flow and checker logs.", ""]

    def section(title, rows):
        lines.extend([f"## {title}", "", "| Measurement | Classic A | Commercial B | B − A |",
                      "| --- | ---: | ---: | ---: |"])
        for label, left, right in rows:
            x, y = number(left), number(right)
            lines.append(f"| {label} | {x} | {y} | {difference(x, y)} |")
        lines.append("")

    settings = ("DESIGN_NAME", "CLOCK_PORT", "CLOCK_PERIOD", "PDK", "STD_CELL_LIBRARY", "STA_CORNERS",
                "FP_CORE_UTIL", "MAX_FANOUT_CONSTRAINT", "OUTPUT_CAP_LOAD", "IO_DELAY_CONSTRAINT",
                "CLOCK_UNCERTAINTY_CONSTRAINT", "SYNTH_DRIVING_CELL", "SYNTH_CLK_DRIVING_CELL")
    section("Resolved configuration", [(key, reference.get(key), config.get(key)) for key in settings])
    lines += ["Project SDC commands can override configured defaults. Check the signoff constraints and "
              "actual timing reports before attributing slack differences to implementation.", ""]
    if a:
        lines += [f"[Classic metrics]({link}/final/metrics.json)", ""]
    for summary in sorted(classic.glob("[0-9]*-misc-reportmanufacturability/manufacturability.rpt")):
        lines += [f"[Classic manufacturability report]({quote(os.path.relpath(summary, root))})", ""]
    rows = [("RTL lint errors", a.get("design__lint_error__count"), b.get("spyglass_errors")),
            ("RTL lint warnings", a.get("design__lint_warning__count"), b.get("spyglass_warnings")),
            ("Unmapped instances", a.get("design__instance_unmapped__count"), b.get("dc_unmapped_cells")),
            ("Die area (µm²)", a.get("design__die__area"), b.get("floorplan_die_area_um2")),
            ("Core area (µm²)", a.get("design__core__area"), b.get("floorplan_core_area_um2"))]
    for stage, folder, key in (("Synthesis", "yosys-synthesis", "dc"),
                               ("Placement", "openroad-detailedplacement", "placement"),
                               ("CTS", "openroad-cts", "cts"),
                               ("Routing", "openroad-detailedrouting", "routing")):
        saved = stages.get(folder, {})
        rows += [(stage + " cells", saved.get("design__instance__count"), b.get(key + "_cells")),
                 (stage + " cell area (µm²)", saved.get("design__instance__area"), b.get(key + "_area_um2"))]
    section("Implementation", rows)
    base_area = a.get("design__die__area")
    die_area = b.get("floorplan_die_area_um2")
    if base_area and die_area:
        delta = 100 * (die_area - base_area) / base_area
        lines += [f"Commercial die area relative to Classic: {delta:+.2f}%. "
                  "Utilization targets, mapped area and die margins influence this difference.", ""]
    rows = []
    engine = "primetime_" if config.get("STA_TOOL") == "PrimeTime" else ""
    for check in ("setup", "hold"):
        for classic_key, field, unit in (("ws", "slack_ns", "worst slack (ns)"), ("tns", "tns_ns", "TNS (ns)")):
            values = [b.get(f"{engine}{view}_{check}_{field}") for view in config.get("STA_CORNERS", [])]
            worst = min(values) if values and None not in values else None
            rows.append((f"{check.title()} {unit}", a.get(f"timing__{check}__{classic_key}"), worst))
    section("Extracted timing across configured views", rows)
    lines += ["Timing extrema span each side's own corners. The commercial comparison uses the primary "
              "engine before SI. See the individual SI views and the checker for release decisions.", ""]
    section("Physical verification", [
        ("Classic routing DRC errors", a.get("route__drc_errors"), None),
        ("Classic GDS XOR differences", a.get("design__xor_difference__count"), None),
        ("Magic / Calibre DRC markers", a.get("magic__drc_error__count"), b.get("drc_results")),
        ("KLayout / Calibre DRC markers", a.get("klayout__drc_error__count"), b.get("drc_results")),
        ("Antenna nets / markers", a.get("antenna__violating__nets"), b.get("ant_results")),
        ("LVS", None if "design__lvs_error__count" not in a else a["design__lvs_error__count"] == 0,
         b.get("lvs_correct")),
        ("ERC markers", None, b.get("erc_results")),
    ])
    lines += ["Deck coverage and marker definitions differ. Inspect the rule summaries before interpreting "
              "counts. Power depends on activity, supply and corner. Static IR results use separate source "
              "and load models.", ""]
    section("Power and rail measurements", [
        ("Total power (µW), Classic aggregate / SS", number(a.get("power__total"), 1000000),
         b.get("primepower_SS_total_uw")),
        ("Total power (µW), Classic aggregate / FF", number(a.get("power__total"), 1000000),
         b.get("primepower_FF_total_uw")),
        ("Worst VDD drop (mV)", number(a.get("design_powergrid__drop__worst__net:VDD"), 1000),
         b.get("rail_VDD_max_mv")),
        ("Worst VSS rise (mV)", number(a.get("design_powergrid__drop__worst__net:VSS"), 1000),
         b.get("rail_VSS_max_mv")),
    ])
    lines += table("Classic routing", {
        "Wire length (µm)": a.get("route__wirelength"), "Vias": a.get("route__vias"),
        "Post-route hold buffers": a.get("design__instance__count__hold_buffer"),
    })
    hashes = {}
    for label, directory in (("Classic", classic), ("Commercial", commercial)):
        for path in sorted(directory.glob("final/gds/*.gds")):
            hashes[f"{label} {path.name}"] = digest(path)
    lines += table("GDS SHA-256", hashes)
    lines += evidence
    raw = {k: ("N/A" if isinstance(v, float) and not math.isfinite(v) else v) for k, v in sorted(a.items())}
    lines += table("Classic final metrics", raw, folded=True)
    implementation = commercial_markdown(commercial, completed=bool(b), report=report) if config else ""
    if implementation:
        lines.append(re.sub(r"^#", "##", implementation.rstrip(), flags=re.MULTILINE))
    tmp = report.with_suffix(".md.tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(report)
