"""Deterministic Markdown for the Commercial implementation flow."""
from collections import Counter
import json
from pathlib import Path
import re
from urllib.parse import quote

from .report import measurement, table
from .signoff_evidence import lvs_details, parasitics, read_text, rule_results, rule_summary
from .steps.variables import timing_engines


CATEGORIES = (
    ("RTL lint", ("spyglass_",)),
    ("Simulation and SDF annotation", ("vcs.", "vcs__")),
    ("Logic synthesis", ("dc_",)),
    ("Formal equivalence", ("formality_", "postroute_")),
    ("Floorplan and placement", ("floorplan_", "placement_")),
    ("Clock tree synthesis", ("cts_",)),
    ("Routing", ("routing_",)),
    ("Physical verification", ("drc_", "ant_", "erc_", "lvs_")),
    ("Extracted timing and coverage", ("SS_", "FF_", "TT_", "primetime_")),
    ("Timing correlation", ("correlation_",)),
    ("Signal integrity", ("si_",)),
    ("Average power", ("primepower_",)),
    ("Power integrity", ("rail_", "voltus_")),
    ("Signoff", ("signoff_",)),
)


def stage_directories(run):
    stages = {}
    directories = [d for d in run.iterdir() if d.is_dir() and re.match(r"^\d+-", d.name)]
    for directory in sorted(directories, key=lambda p: int(p.name.split("-")[0])):
        config = directory / "config.json"
        if config.is_file():
            step = json.loads(config.read_text()).get("meta", {}).get("step")
            if step:
                stages.pop(step, None)
                stages[step] = directory
    return stages


def tool_versions(stages):
    versions = {}
    for step, directory in stages.items():
        tool = step.split(".")[0]
        if tool in versions or tool == "Checker":
            continue
        for name in ("compile.log", "spectre.log", directory.name.split("-", 1)[1] + ".log"):
            path = directory / name
            if not path.is_file():
                continue
            with path.open(errors="replace") as stream:
                header = stream.read(12000)
            match = re.search(r"^(?:\s*Version:?\s+|//\s+Calibre\s+)([a-zA-Z0-9_.-]+)", header, re.M)
            if match:
                versions[tool] = match[1]
                break
    return versions


def timing_table(metrics, config):
    lines = ["## Extracted timing", "",
             "| View | Engine | Setup WNS (ns) | Hold WNS (ns) | Setup TNS (ns) | Hold TNS (ns) | Annotated nets |",
             "| --- | --- | ---: | ---: | ---: | ---: | ---: |"]
    engines = timing_engines(config)
    for corner in config["STA_CORNERS"]:
        tools = [(name, "primetime_" if name == "PrimeTime" else "") for name in engines]
        if "PrimeTime" in engines and corner in ("SS", "FF"):
            tools.append(("PrimeTime SI", "si_"))
        for engine, prefix in tools:
            key = prefix + corner + "_"
            nets = metrics.get(key + "nets")
            if engine == "Tempus":
                nets = metrics.get(key + "annotated_nets")
            elif nets is not None:
                nets -= metrics.get(key + "unannotated", 0)
            values = [metrics.get(key + mode + "_" + field + "_ns")
                      for field in ("slack", "tns") for mode in ("setup", "hold")]
            row = [corner, engine, *values, nets]
            lines.append("| " + " | ".join(map(measurement, row)) + " |")
    lines += ["", f"Primary STA and SDF source — {config['STA_TOOL']}.", ""]
    if "PrimeTime" not in engines:
        lines += ["PrimeTime SI crosstalk and noise analysis is disabled in Tempus-only mode.", ""]
    return lines


def power_table(metrics, config):
    if not any(f"primepower_{view}_total_uw" in metrics for view in ("SS", "FF")):
        return []
    lines = ["## Average power", "",
             "| View | Internal (µW) | Switching (µW) | Leakage (µW) | Total (µW) | Budget (µW) | File nets / total |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for view in ("SS", "FF"):
        prefix = f"primepower_{view}_"
        values = [metrics.get(prefix + name + "_uw") for name in ("internal", "switching", "leakage", "total")]
        activity = " / ".join(measurement(metrics.get(prefix + name)) for name in ("file_nets", "activity_nets"))
        row = [view, *values, config.get("POWER_BUDGET_UW"), activity]
        lines.append("| " + " | ".join(map(measurement, row)) + " |")
    return lines + [""]


def native_tables(stages):
    lines = []
    for step, title, filename in (("Calibre.DRC", "Design rules", "drc_CAL.SUM"),
                                  ("Calibre.Antenna", "Antenna rules", "antenna_CAL.SUM"),
                                  ("Calibre.LVS", "Electrical rules", "erc.summary")):
        text = read_text(stages.get(step), filename)
        if text:
            results = rule_results(text)
            lines += table(title, rule_summary(text, results))
            lines += table(title + " with markers or skipped checks",
                           {key: value for key, value in results.items() if value}, folded=True)
    lvs = read_text(stages.get("Calibre.LVS"), "lvs.rep")
    lines += table("LVS device comparison", lvs_details(lvs), folded=True)
    for step, path in stages.items():
        if step.startswith("Calibre.XRC"):
            for corner in sorted(path.glob("*/pdb.log")):
                counters = {}
                for filename in ("pdb.log", "fmt.log"):
                    text = read_text(corner.parent, filename)
                    for label, count in re.findall(r"^\s*xRC (Warnings|Errors)\s*=\s*(\d+)", text, re.M):
                        counters[f"{filename} {label.lower()}"] = int(count)
                lines += table(f"Calibre xRC {corner.parent.name}", counters)
        if step.startswith("Tempus."):
            values = parasitics(read_text(path, "parasitics.rpt"))
            lines += table(step + " parasitic annotation", values, folded=True)
    return ["## Physical verification and extraction", "", *lines] if lines else []


def evidence_index(run, stages, base):
    lines = ["## Evidence index", "", "| Step | State | Native reports and logs |", "| --- | --- | --- |"]
    for name, directory in stages.items():
        files = [path for path in directory.iterdir() if path.is_file() and
                 (path.suffix in (".rpt", ".tsv", ".SUM", ".summary") or path.name in
                  ("lvs.rep", "compile.log", "spectre.log", directory.name.split("-", 1)[1] + ".log"))]
        for pattern in ("*/fmt.log", "*/pdb.log", "*/lvs.rep"):
            files.extend(directory.glob(pattern))
        links = [f"[{path.relative_to(directory)}]({quote(str(path.relative_to(base)))})"
                 for path in sorted(files)]
        state = "Completed" if (directory / "state_out.json").is_file() else "Incomplete"
        if directory.is_symlink():
            state = f"Linked checkpoint · {state}"
        lines.append(f"| [{name}]({quote(str(directory.relative_to(base)))}/) | {state} | {' · '.join(links)} |")
    if not (run / "final").is_dir():
        return lines
    lines.extend(["", "## Deliverables", ""])
    final = run / "final"
    for path in sorted(final.rglob("*")):
        if path.is_file():
            relative = str(path.relative_to(run))
            lines.append(f"- [{relative}]({quote(str(path.relative_to(base)))})")
    return lines


def commercial_markdown(run: Path, *, completed: bool, report: Path) -> str:
    stages = stage_directories(run)
    config = json.loads((run / "resolved.json").read_text())
    # Older Commercial runs always compared both tools and used Tempus SDF.
    if "STA_TOOL" not in config:
        config.update(STA_TOOL="Tempus", RUN_STA_CORRELATION=True)
    if not stages:
        return ""
    last = next(reversed(stages.values()))
    state = last / "state_out.json"
    if not state.is_file():
        state = last / "state_in.json"
    metrics = json.loads(state.read_text())["metrics"] if state.is_file() else {}
    decisions = {}
    if last.name.endswith("-checker-signoff") and (last / "signoff.rpt").is_file():
        for line in (last / "signoff.rpt").read_text().splitlines():
            if " = " in line:
                status, key, _, value = line.split(maxsplit=3)
                decisions[key] = (status, value)
    verdict = metrics.get("signoff_status", "INCOMPLETE") if decisions else "INCOMPLETE"
    if not completed or not (last / "state_out.json").is_file():
        verdict = "INCOMPLETE"
    if not decisions:
        metrics = {key: value for key, value in metrics.items() if not key.startswith("signoff_")}
    counts = Counter(status for status, _ in decisions.values())
    lines = ["# Commercial implementation and signoff", "", "## Executive summary", "",
             f"**{config['DESIGN_NAME']} · {verdict}**", "",
             " · ".join(f"{counts[key]} {key}" for key in ("PASS", "FAIL", "REVIEW", "INFO")), "",
             f"Last stage in this run — {last.name}. "
             "Resumed flows may inherit measurements from an earlier checkpoint.", ""]
    checked = counts["PASS"] + counts["FAIL"] + counts["REVIEW"]
    if checked and verdict != "INCOMPLETE":
        lines += [f"Check pass rate: {counts['PASS']}/{checked} ({100 * counts['PASS'] / checked:.2f}%). "
                  "Each PASS, FAIL or REVIEW decision counts once. INFO is excluded. "
                  "Release requires all mandatory checks to pass.", ""]
    attention = {key: f"{status} · {value}" for key, (status, value) in decisions.items()
                 if status in ("REVIEW", "FAIL")}
    lines += table("Items requiring attention", attention)
    summary = {"Die area (µm²)": "floorplan_die_area_um2", "Core area (µm²)": "floorplan_core_area_um2",
               "Core utilization after synthesis (%)": "floorplan_util_pct", "Routed cell area (µm²)": "routing_area_um2",
               "DRC markers": "drc_results", "Antenna markers": "ant_results", "ERC markers": "erc_results",
               "LVS": "lvs_correct", "RTL to mapped equivalence": "formality_equivalent",
               "Mapped to routed equivalence": "postroute_equivalent", "Minimum supply (V)": "rail_min_voltage_v"}
    values = {name: metrics[key] for name, key in summary.items() if key in metrics}
    lines += table("Implementation highlights", {key: round(value, 6) if isinstance(value, float) else value
                                                 for key, value in values.items()})
    lines += ["## Design configuration", "", f"[Resolved inputs]({quote(str((run / 'resolved.json').relative_to(report.parent)))})", ""]
    settings = ("DESIGN_NAME", "PDK", "STD_CELL_LIBRARY", "CLOCK_PORT", "CLOCK_PERIOD",
                "FP_SIZING", "FP_CORE_UTIL", "FP_ASPECT_RATIO", "FP_CORE_MARGINS",
                "DIE_AREA", "CORE_AREA", "RCX_TOOL", "STA_TOOL", "STA_CORNERS", "RUN_CTS", "RUN_VCS",
                "RUN_STA_CORRELATION", "STA_PULSE_WAIVERS",
                "STA_CORRELATION_LIMIT_PS", "POWER_BUDGET_UW", "POWER_MIN_ACTIVITY_PCT", "RAIL_MIN_VOLTAGE")
    values = {key: config.get(key) for key in settings}
    for key in ("RUN_CTS", "RUN_VCS", "RUN_STA_CORRELATION"):
        if isinstance(values[key], bool):
            values[key] = "Enabled" if values[key] else "Disabled"
    lines += table("Project settings", values)
    versions = tool_versions(stages)
    versions["LibreLane"] = config.get("meta", {}).get("librelane_version")
    lines += table("Tool versions recorded locally", versions)
    lines += native_tables(stages)
    lines += timing_table(metrics, config)
    lines += power_table(metrics, config)
    lines += ["## Measurement and decision details", "",
              "REVIEW requires disposition before release.", ""]
    if config["RUN_STA_CORRELATION"]:
        lines += ["Timing differences use PrimeTime minus Tempus. Distinct critical paths are identified in "
                  "the correlation report.", ""]
    keys = set(metrics) | set(decisions)
    for name, prefixes in (*CATEGORIES, ("Additional measurements", ("",))):
        selected = sorted(key for key in keys if key.startswith(prefixes))
        if not selected:
            continue
        keys.difference_update(selected)
        lines.extend([f"### {name}", ""])
        if name == "Power integrity":
            lines += ["Voltus SS loads and ideal xRC supply ports feed a Spectre DC solve at RCworst. "
                      "The 110 °C single-cut and minimum-width current screens are conservative bounds. "
                      "Per-layer EM qualification and package effects remain outside this screen.", ""]
        if name == "Signal integrity":
            lines += ["Noise counts use the margins listed by check_noise. Default margins require review. "
                      "WNS changes compare SI with the baseline view and may involve different paths.", ""]
        if name == "Extracted timing and coverage":
            lines += ["Inspect review.rpt for pending and waived pulse checks per engine and view.", ""]
            if "PrimeTime" in timing_engines(config):
                lines += ["PrimeTime counts distinct unconstrained startpoint and endpoint pairs.", ""]
            if "Tempus" in timing_engines(config):
                lines += ["Tempus measurements use the view name as their prefix.", ""]
        if name == "Average power":
            source = "SDF simulation VCD" if config["RUN_VCS"] else "vectorless estimates"
            lines += [f"Activity source — {source}. A missing budget leaves power unbounded.", ""]
        lines += ["| Measurement | Result | Decision |", "| --- | ---: | --- |"]
        for key in selected:
            status, value = decisions.get(key, ("Measured", metrics.get(key)))
            if isinstance(value, bool):
                value = str(value)
            lines.append(f"| {measurement(key)} | {measurement(value)} | {status} |")
        lines.append("")
    lines += evidence_index(run, stages, report.parent)
    return "\n".join(lines).rstrip() + "\n"


def write_commercial_report(run: Path, *, completed: bool, report: Path | None = None):
    report = report or run / "report.md"
    text = commercial_markdown(run, completed=completed, report=report)
    if not text:
        return
    temporary = report.with_suffix(".md.tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(report)
