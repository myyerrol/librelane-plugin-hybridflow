"""Render the standard CommercialSignoff report for every layout."""
from collections import Counter
from decimal import Decimal
import math
import os
from pathlib import Path

from .signoff_evidence import CORNERS, SignoffEvidence, basename, read_json


def slack(value):
    if isinstance(value, (float, int)) and math.isfinite(value):
        return f"{value:+.6f}"
    return "N/A"


def verdict(passed):
    if passed is True:
        return "PASS"
    if passed is False:
        return "FAIL"
    return "INCOMPLETE"


def measurement(value):
    if value is None:
        return "N/A"
    if isinstance(value, bool):
        return verdict(value)
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value).replace("|", r"\|").replace("\n", " ")


def table(title, values, *, folded=False):
    """Table titles are unique within each category of the layout comparison."""
    if not values:
        return []
    lines = ["<details>", f"<summary>{title}</summary>", ""] if folded else []
    lines += [f"### {title}", "", "| Measurement | Result |", "| --- | ---: |"]
    lines.extend(f"| {measurement(key)} | {measurement(value)} |" for key, value in values.items())
    lines.append("")
    if folded:
        lines += ["</details>", ""]
    return lines


def classic_settings(source, config):
    """Use the floorplan step before filler insertion and the Classic clock driver fallback."""
    floorplan = min(source.glob("*-openroad-floorplan"), default=None)
    settings = dict(config)
    if floorplan:
        settings.update(read_json(floorplan / "state_out.json").get("metrics", {}))
        floorplan_config = read_json(floorplan / "config.json")
        settings["FP_CORE_UTIL"] = floorplan_config.get("FP_CORE_UTIL", config.get("FP_CORE_UTIL"))
    settings["clock_driver"] = config.get("SYNTH_CLK_DRIVING_CELL") or config.get("SYNTH_DRIVING_CELL")
    if isinstance(config.get("STA_CORNERS"), list):
        settings["corner_count"] = len(config["STA_CORNERS"])
    return settings


def configuration(evidence):
    config = evidence.config
    result = {
        "PDK": config.get("PDK"),
        "Standard cell library": config.get("STD_CELL_LIBRARY"),
        "DRC deck": basename(config.get("DRC")),
        "Antenna deck": basename(config.get("ANT")),
        "LVS deck": basename(config.get("LVS")),
        "Reference CDL": basename(config.get("CELL_CDLS")),
    }
    for corner, _ in CORNERS:
        result[f"{corner} Liberty"] = basename(config.get("LIB", {}).get(corner))
    return result


def layout_tables(source, metadata, classic):
    design = classic_settings(source, metadata)
    lines = table("Layout from Classic", {
        "Target core utilization (%)": design.get("FP_CORE_UTIL"),
        "Floorplan instances": design.get("design__instance__count"),
        "Floorplan instance area (µm²)": design.get("design__instance__area"),
        "Die area (µm²)": classic.get("design__die__area"),
        "Core area (µm²)": classic.get("design__core__area"),
        "Routed wire length (µm)": classic.get("route__wirelength"),
        "Instances including physical cells": classic.get("design__instance__count"),
        "Hold buffers": classic.get("design__instance__count__hold_buffer"),
    })
    lines += table("Classic configuration", {
        "PDK": metadata.get("PDK"),
        "Standard cell library": metadata.get("STD_CELL_LIBRARY"),
        "Clock period (ns)": design.get("CLOCK_PERIOD"),
        "Clock uncertainty (ns)": design.get("CLOCK_UNCERTAINTY_CONSTRAINT"),
        "Clock driver": design.get("clock_driver"),
        "Output load (fF)": design.get("OUTPUT_CAP_LOAD"),
        "Maximum fanout": design.get("MAX_FANOUT_CONSTRAINT"),
        "Configured STA corners": design.get("corner_count"),
    })
    return lines


def decision_tables(evidence):
    failed = sorted(key for key, (status, _) in evidence.checks.items() if status == "FAIL")
    totals = Counter(status for status, _ in evidence.checks.values())
    checked = totals["PASS"] + totals["FAIL"] + totals["REVIEW"]
    lines = table("Commercial signoff decision", {
        "Verdict": verdict(evidence.metrics.get("signoff_passed")),
        "Failed signoff checks": evidence.metrics.get("signoff_failure_count"),
        "Pass rate excluding INFO (%)": round(100 * totals["PASS"] / checked, 2) if checked else None,
        "Failed checker entries": (", ".join(failed) or "None") if evidence.checks else None,
    })
    lines += [
        "### Results by category", "",
        "| Category | Recorded metrics | Checks | PASS | FAIL | INFO |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, section in evidence.categories.items():
        keys = section.metric_keys
        recorded = sum(key in evidence.metrics for key in keys)
        counts = Counter(evidence.checks[key][0] for key in keys if key in evidence.checks)
        lines.append(f"| {name} | {recorded} | {sum(counts.values())} | {counts['PASS']} "
                     f"| {counts['FAIL']} | {counts['INFO']} |")
    lines += [
        f"| Total | {len(evidence.metrics)} | {len(evidence.checks)} | {totals['PASS']} "
        f"| {totals['FAIL']} | {totals['INFO']} |", "",
        "Counts cover the recorded metrics and checker entries. Zero entries indicate no recorded "
        "results for that column. N/A marks unavailable measurements. NOT EXECUTED identifies rules "
        "explicitly skipped by Calibre.", "",
    ]
    return lines


def metric_table(evidence, keys):
    """Preserve the measured value and the exact value evaluated by the checker."""
    lines = [
        "<details>", "<summary>Metrics and checker decisions</summary>", "",
        "### Metrics and checker decisions", "",
        "| Metric | Recorded value | Checker status | Checked value |",
        "| --- | ---: | --- | ---: |",
    ]
    for key in keys:
        value = evidence.metrics.get(key)
        recorded = str(value) if isinstance(value, bool) else measurement(value)
        status, checked = evidence.checks.get(key, ("N/A", None))
        lines.append(f"| `{measurement(key)}` | {recorded} | {status} | {measurement(checked)} |")
    return lines + ["", "</details>", ""]


def category_tables(evidence, snapshot, metadata, classic):
    lines = []
    for category, section in evidence.categories.items():
        lines += [f"## {category}", ""]
        if section is evidence.summary:
            lines += decision_tables(evidence)
            lines += comparison(classic, evidence.metrics)
        elif section is evidence.inputs:
            lines += layout_tables(snapshot, metadata, classic)
            lines += table("Commercial configuration", configuration(evidence))
            hashes = {f"`{name}`": value for name, value in sorted(evidence.hashes.items())}
            lines += table("Classic input SHA-256", hashes or {"GDS": evidence.metrics.get("classic_gds_sha256")})
        elif category == "Calibre LVS":
            lines += ["Signoff requires the original LVS comparison to pass. Device LVS excludes only empty "
                      "supply-only instances from the CDL copy. With zero exclusions it reuses original LVS and ERC.", ""]
        elif category == "Calibre ERC":
            lines += ["PATHCHK counts describe connectivity operations. ERC violations come from RuleCheck results.", ""]
        elif category.startswith("Calibre xRC"):
            lines += ["PDB totals cover the extraction database. The timing SPEF excludes VDD and VSS. "
                      "Compare the timing SPEF net count with Tempus annotation for this corner.", ""]
        elif category.startswith("Tempus STA"):
            lines += ["WNS and TNS use the units reported for each check. FEP counts failing endpoints. "
                      "The SDC issue flag is 1 when check_timing reports issues.", ""]
        for title, rows in section.tables.items():
            lines += table(title, rows)
        lines += metric_table(evidence, section.metric_keys)
        for title, rows in section.appendices.items():
            lines += table(title, rows, folded=True)
    return lines


def evidence_index():
    return [
        "## Evidence index", "",
        "<details>", "<summary>Original evidence in each commercial run</summary>", "",
        "| Step | Files |", "| --- | --- |",
        "| Classic import | `inputs.json` |",
        "| Calibre DRC | `drc_CAL.SUM`, `drc_CAL.OUT` and density logs |",
        "| Calibre antenna | `antenna_CAL.SUM` and `antenna_CAL.OUT` |",
        "| Calibre LVS and ERC | `v2lvs.log`, `lvs.rep`, `erc.summary` and `erc.results` |",
        "| Device LVS | `excluded-instances.rpt` and the comparison reports when cells were excluded |",
        "| Calibre xRC | `RCworst/` and `RCbest/` contain LVS, ERC, `pdb.log`, `fmt.log` and SPEF files |",
        "| Tempus SS and FF | `signoff.sdc`, `check.rpt`, `clocks.rpt`, `parasitics.rpt`, "
        "`setup.rpt`, `hold.rpt`, `summary.rpt`, `constraints.rpt`, `coverage.rpt`, "
        "`untested.rpt`, `unconstrained.rpt`, `unconstrained_data.rpt` and SDF |",
        "| Signoff decision | `signoff.rpt` and `final/metrics.json` |",
        "", "</details>", "",
    ]


def comparison(classic, commercial):
    """Compare Classic worst slacks with each commercial extraction corner."""
    lines = [
        "### Physical verification", "",
        "| Check | Classic | Commercial |",
        "| --- | --- | --- |",
    ]
    for name, label, first, second, key in (
        ("DRC markers", "Magic / KLayout", "magic__drc_error__count", "klayout__drc_error__count", "drc_results"),
        ("Antenna violations", "nets / pins", "antenna__violating__nets", "antenna__violating__pins", "ant_results"),
    ):
        values = f"{measurement(classic.get(first))} / {measurement(classic.get(second))}"
        lines.append(f"| {name} | {label} {values} | Calibre {measurement(commercial.get(key))} |")
    lines.extend([
        f"| LVS | Netgen errors {measurement(classic.get('design__lvs_error__count'))} "
        f"| Calibre {measurement(commercial.get('lvs_correct'))} |",
        f"| ERC violations | N/A | Calibre {measurement(commercial.get('erc_results'))} |",
        "",
        "### Timing",
        "",
        "| Analysis | Worst setup slack (ns) | Worst hold slack (ns) |",
        "| --- | ---: | ---: |",
        f"| Classic worst across archived corners | {slack(classic.get('timing__setup__ws'))} "
        f"| {slack(classic.get('timing__hold__ws'))} |",
    ])
    for corner, rc in CORNERS:
        setup = slack(commercial.get(f"{corner}_setup_slack_ns"))
        hold = slack(commercial.get(f"{corner}_hold_slack_ns"))
        lines.append(f"| Tempus {corner} / xRC {rc} | {setup} | {hold} |")
    lines += ["", "Classic and commercial results can cover different extraction and timing corners.", ""]
    return lines


def write_report(snapshot: Path, run: Path | None, *, report: Path | None = None) -> Path:
    if report is None:
        if run is None:
            raise ValueError("A report path is required when the commercial run is unavailable.")
        report = run.parent.parent / "report.md"
    metadata = read_json(snapshot / "resolved.json")
    classic = read_json(snapshot / "final/metrics.json")
    evidence = SignoffEvidence(run)
    status = verdict(evidence.metrics.get("signoff_passed"))
    source_link = os.path.relpath(snapshot, report.parent)
    evidence_link = "runs/"
    if run and run.parent.name != "runs":
        evidence_link = os.path.relpath(run, report.parent) + "/"
    lines = [
        "# Classic vs. CommercialSignoff", "",
        f"**Commercial verdict: {status}**", "",
        f"Design: `{metadata.get('DESIGN_NAME', 'N/A')}`  ",
        f"Classic input: [{snapshot.name}]({source_link}/)  ",
        f"Commercial evidence: [LibreLane run files]({evidence_link})", "",
    ]
    if status == "INCOMPLETE":
        lines += ["The flow stopped before the final decision. Measurements from completed steps "
                  "are shown where available.", ""]
    lines += category_tables(evidence, snapshot, metadata, classic)
    lines += evidence_index()
    report.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return report
