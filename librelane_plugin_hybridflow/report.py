"""Render a stable Classic versus CommercialSignoff comparison from saved evidence."""
import json
import math
from pathlib import Path
import re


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


def comparison(classic, commercial, run):
    """Use the archived Classic worst slacks and each extracted Tempus corner."""
    rows = [
        ("DRC markers", "magic__drc_error__count", "klayout__drc_error__count", "drc_results"),
        ("Antenna violations", "antenna__violating__nets", "antenna__violating__pins", "ant_results"),
    ]
    lines = [
        "## Physical verification",
        "",
        "| Check | Classic | Commercial |",
        "| --- | --- | --- |",
    ]
    for name, first, second, key in rows:
        label = "Magic / KLayout" if key == "drc_results" else "nets / pins"
        values = f"{classic.get(first, 'N/A')} / {classic.get(second, 'N/A')}"
        lines.append(f"| {name} | {label} {values} | Calibre {commercial[key]} |")
    lines.extend([
        f"| LVS | Netgen errors {classic.get('design__lvs_error__count', 'N/A')} "
        f"| Calibre {verdict(commercial.get('lvs_correct'))} |",
        f"| ERC violations | N/A | Calibre {commercial['erc_results']} |",
        "",
        f"Device LVS diagnostic: **{verdict(commercial['device_lvs_correct'])}**. "
        f"Excluded {commercial['empty_cells']} empty supply-only instances. "
        "The signoff decision requires the original LVS comparison to pass.",
        "",
    ])
    drc = next(run.glob("*-calibre-drc/drc_CAL.SUM")).read_text()
    violations = re.findall(r"^RULECHECK\s+(\S+).*?TOTAL Result Count =\s*([1-9]\d*)", drc, re.M)
    if violations:
        lines.extend(["### Calibre DRC markers by rule", "", "| Rule | Markers |", "| --- | ---: |"])
        lines.extend(f"| `{rule}` | {total} |" for rule, total in sorted(violations))
        lines.append("")

    lines.extend([
        "## Timing",
        "",
        "| Analysis | Worst setup slack (ns) | Worst hold slack (ns) |",
        "| --- | ---: | ---: |",
        f"| Classic worst across archived corners | {slack(classic.get('timing__setup__ws'))} "
        f"| {slack(classic.get('timing__hold__ws'))} |",
    ])
    for corner, rc in (("SS", "RCworst"), ("FF", "RCbest")):
        setup = slack(commercial.get(f"{corner}_setup_slack_ns"))
        hold = slack(commercial.get(f"{corner}_hold_slack_ns"))
        lines.append(f"| Tempus {corner} / xRC {rc} | {setup} | {hold} |")
    lines.extend([
        "",
        "Classic and commercial results can cover different extraction and timing corners.",
        "",
        "| Tempus | Annotated nets | Setup / hold violations | Max slew / cap / fanout violations "
        "| Unconstrained data paths | Untested pulse widths |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ])
    for corner in ("SS", "FF"):
        m = {key[3:]: value for key, value in commercial.items() if key.startswith(corner + "_")}
        lines.append(
            f"| {corner} | {m['annotated_nets']}/{m['total_nets']} "
            f"| {m['setup_violations']} / {m['hold_violations']} "
            f"| {m['max_transition']} / {m['max_capacitance']} / {m['max_fanout']} "
            f"| {m['unconstrained_data_paths']} | {m['pulse_width_untested']} |"
        )
    return lines


def write_report(snapshot: Path, run: Path) -> Path:
    report = run.parent.parent / "report.md"
    metadata = json.loads((snapshot / "resolved.json").read_text())
    config_path = run / "resolved.json"
    config = json.loads(config_path.read_text()) if config_path.exists() else {}
    metrics = run / "final/metrics.json"
    commercial = json.loads(metrics.read_text()) if metrics.exists() else {}
    status = verdict(commercial.get("signoff_passed"))
    lines = [
        "# Classic vs. CommercialSignoff",
        "",
        f"**Commercial verdict: {status}**",
        "",
        f"Design: `{metadata['DESIGN_NAME']}`  ",
        f"Clock period: {metadata.get('CLOCK_PERIOD', 'N/A')} ns  ",
        f"Classic input: [{snapshot.name}](../src/{snapshot.name}/)  ",
        f"Classic PDK / library: `{metadata.get('PDK', 'N/A')}` / "
        f"`{metadata.get('STD_CELL_LIBRARY', 'N/A')}`  ",
        f"Commercial PDK / library: `{config.get('PDK', 'N/A')}` / "
        f"`{config.get('STD_CELL_LIBRARY', 'N/A')}`  ",
        "Commercial evidence: [LibreLane runs](runs/)",
        "",
    ]
    if status == "INCOMPLETE":
        lines.append("The flow stopped before the final decision. Inspect the run log and step reports.")
    else:
        classic = json.loads((snapshot / "final/metrics.json").read_text())
        lines.append(f"GDS SHA-256: `{commercial['classic_gds_sha256']}`")
        lines.append("")
        lines.extend(comparison(classic, commercial, run))
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report
