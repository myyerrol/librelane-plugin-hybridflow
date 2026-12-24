"""Render the standard CommercialSignoff report for every layout."""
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


def table(title, values, *, heading="###", folded=False):
    """Emit a two-column table with a unique section title for the layout comparison."""
    if not values:
        return []
    lines = ["<details>", f"<summary>{title}</summary>", ""] if folded else []
    lines += [f"{heading} {title}", "", "| Measurement | Result |", "| --- | ---: |"]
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
        "Calibre": evidence.calibre,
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
    }, heading="##")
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


def rule_tables(evidence):
    lines = []
    for check, rules in evidence.rules.items():
        markers = {f"`{name}`": value for name, value in sorted(rules.items())
                   if isinstance(value, int) and value > 0}
        lines += table(f"Calibre {check} rules with markers", markers)
    if evidence.densities:
        lines += table("Worst reported density by failing rule", {
            f"`{name}` (%)": value for name, value in sorted(evidence.densities.items())
        })
        lines += ["Minimum rules use the lowest reported window and maximum rules use the highest.", ""]
    return lines


def timing_tables(evidence):
    lines = ["## Extracted timing", "",
             "Tempus uses the final Classic SDC. FEP counts failing endpoints. The SDC issue flag "
             "is 1 when check_timing reports issues.", ""]
    fields = [
        ("Constrained clocks", "clocks"), ("SDC issue flag", "sdc_issues"),
        ("Setup worst slack (ns)", "setup_slack_ns"), ("Hold worst slack (ns)", "hold_slack_ns"),
        ("Setup TNS (ns)", "setup_tns_ns"), ("Hold TNS (ns)", "hold_tns_ns"),
        ("Setup violations (FEP)", "setup_violations"), ("Hold violations (FEP)", "hold_violations"),
        ("Annotated nets", "annotated_nets"), ("Total nets", "total_nets"),
        ("Max transition violations", "max_transition"),
        ("Max capacitance violations", "max_capacitance"),
        ("Max fanout violations", "max_fanout"),
        ("Unconstrained paths, all endpoints", "unconstrained_paths"),
        ("Unconstrained data paths", "unconstrained_data_paths"),
        ("Violated timing checks", "checks_violated"),
        ("Untested checks excluding pulse width", "checks_untested"),
        ("Untested pulse widths", "pulse_width_untested"),
    ]
    for corner, rc in CORNERS:
        data = {"Extracted SPEF nets": evidence.metrics.get(f"{rc}_nets")}
        data.update({name: evidence.metrics.get(f"{corner}_{key}") for name, key in fields})
        lines += table(f"Tempus {corner} / xRC {rc}", data)
    return lines


def audit_tables(evidence):
    lines = ["## Signoff evidence", ""]
    hashes = {f"`{name}`": value for name, value in sorted(evidence.hashes.items())}
    lines += table("Classic input SHA-256", hashes or {"GDS": evidence.metrics.get("classic_gds_sha256")})

    record = dict(evidence.metrics)
    for key, (status, checked) in evidence.checks.items():
        record[key] = f"{status} · {checked}"
    lines += ["PASS, FAIL and INFO come from `signoff.rpt`. The checker reports the all-endpoint "
              "path count and untested pulse widths as information.", ""]
    lines += table("Checker record", {f"`{key}`": value for key, value in sorted(record.items())}, folded=True)
    for check, rules in evidence.rules.items():
        lines += table(f"{check} markers", {f"`{name}`": value for name, value in sorted(rules.items())},
                       folded=True)
    for title, rows in evidence.appendices.items():
        lines += table(title, rows, folded=True)
    lines += [
        "<details>", "<summary>Original evidence in each commercial run</summary>", "",
        "| Step | Files |", "| --- | --- |",
        "| Classic import | `inputs.json` |",
        "| Calibre DRC | `drc_CAL.SUM`, `drc_CAL.OUT` and density logs |",
        "| Calibre antenna | `antenna_CAL.SUM` and `antenna_CAL.OUT` |",
        "| Calibre LVS | `lvs.rep`, `erc.summary` and `erc.results` |",
        "| Device LVS | `excluded-instances.rpt` and the comparison reports when cells were excluded |",
        "| Calibre xRC | `RCworst/` and `RCbest/` contain extraction LVS, ERC and SPEF files |",
        "| Tempus SS and FF | `signoff.sdc`, `check.rpt`, `clocks.rpt`, `parasitics.rpt`, "
        "`setup.rpt`, `hold.rpt`, `summary.rpt`, `constraints.rpt`, `coverage.rpt`, "
        "`untested.rpt`, `unconstrained.rpt`, `unconstrained_data.rpt` and SDF |",
        "| Signoff decision | `signoff.rpt` and `final/metrics.json` |",
        "", "</details>", "",
    ]
    return lines


def commercial_tables(evidence):
    metrics = evidence.metrics
    failed = sorted(key for key, (status, _) in evidence.checks.items() if status == "FAIL")
    lines = table("Commercial signoff decision", {
        "Verdict": verdict(metrics.get("signoff_passed")),
        "Failed signoff checks": metrics.get("signoff_failure_count"),
        "Failed checker entries": (", ".join(failed) or "None") if evidence.checks else None,
    }, heading="##")
    lines += table("Commercial physical verification", {
        "DRC markers": metrics.get("drc_results"),
        "Antenna markers": metrics.get("ant_results"),
        "Original ERC markers": metrics.get("erc_results"),
        "Original LVS": metrics.get("lvs_correct"),
        "Diagnostic device LVS": metrics.get("device_lvs_correct"),
        "Diagnostic ERC markers": metrics.get("device_erc_results"),
        "Excluded empty physical cells": metrics.get("empty_cells"),
    }, heading="##")
    lines += ["Signoff requires the original LVS comparison to pass. Device LVS excludes only empty "
              "supply-only instances from the CDL copy. With zero exclusions it reuses original LVS and ERC.",
              ""]
    lines += rule_tables(evidence)
    lines += timing_tables(evidence)
    lines += ["## Verification details", "",
              "N/A marks unavailable measurements. NOT EXECUTED identifies rules explicitly skipped by "
              "Calibre. PATHCHK statistics describe ERC operations. The marker count comes from ERC "
              "RuleCheck results.", ""]
    for title, rows in evidence.details.items():
        lines += table(title, rows)
    lines += table("Commercial configuration", configuration(evidence), heading="##")
    lines += audit_tables(evidence)
    return lines


def comparison(classic, commercial):
    """Compare Classic worst slacks with each commercial extraction corner."""
    lines = [
        "## Physical verification", "",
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
        "## Timing",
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
    evidence_link = "./" if run == report.parent else "runs/"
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
    lines += comparison(classic, evidence.metrics)
    lines += layout_tables(snapshot, metadata, classic)
    lines += commercial_tables(evidence)
    report.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return report
