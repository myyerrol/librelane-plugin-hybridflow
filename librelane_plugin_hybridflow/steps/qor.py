"""Extract QoR metrics from native tool reports."""
import gzip
import re

from librelane.steps import StepError

NUMBER = r"[-+]?\d+(?:\.\d*)?(?:[eE][-+]?\d+)?"


def required(pattern, report, label):
    match = re.search(pattern, report, re.M)
    if not match:
        raise StepError(f"Missing or malformed {label}")
    return match


def synthesis_metrics(directory, log):
    qor = (directory / "qor.rpt").read_text()
    power = (directory / "power.rpt").read_text()
    metrics = {}
    for name, field in [("unmapped_cells", "UNMAPPED_CELLS"), ("clocks", "CONSTRAINED_CLOCKS"),
                        ("check_design", "MAPPED_CHECK")]:
        metrics["dc_" + name] = int(required(rf"^{field} (\d+)$", log, field)[1])
    for name, label in [("cells", "Leaf Cell Count"), ("max_transition", "Max Trans Violations"),
                        ("max_capacitance", "Max Cap Violations"), ("violating_nets", "Nets With Violations")]:
        metrics["dc_" + name] = int(required(rf"{label}:\s+(\d+)", qor, label)[1])
    metrics["dc_area_um2"] = float(required(rf"Cell Area:\s+({NUMBER})", qor, "cell area")[1])
    for check, report, prefix in [("setup", "timing", "Design"), ("hold", "hold", r"Design \(Hold\)")]:
        timing = (directory / f"{report}.rpt").read_text()
        slacks = re.findall(rf"slack \([^)]+\)\s+({NUMBER})", timing)
        if not slacks:
            raise StepError(f"No constrained DC {check} paths")
        row = required(rf"{prefix}\s+WNS:.*?TNS:\s+({NUMBER})\s+Number of Violating Paths:\s+(\d+)",
                       qor, f"DC {check} summary")
        metrics[f"dc_{check}_slack_ns"] = min(map(float, slacks))
        metrics[f"dc_{check}_tns_ns"] = float(row[1])
        metrics[f"dc_{check}_violations"] = int(row[2])
    scale = {"W": 1e6, "mW": 1e3, "uW": 1, "nW": 1e-3, "pW": 1e-6}
    total = 0
    for field in ("Total Dynamic Power", "Cell Leakage Power"):
        row = required(rf"{field}\s+=\s+({NUMBER})\s+([munp]?W)", power, field)
        total += float(row[1]) * scale[row[2]]
    metrics["dc_power_uw"] = total
    return metrics


def implementation_metrics(directory, top, phase):
    """Read the final optDesign summaries and functional-cell area."""
    stage = {"placement": "preCTS", "cts": "postCTS", "routing": "postRoute"}[phase]
    reports = directory / "timingReports"
    metrics = {}
    for check in ("setup", "hold"):
        if check == "hold" and phase == "placement":
            continue
        suffix = "_hold" if check == "hold" else ""
        with gzip.open(reports / f"{top}_{stage}{suffix}.summary.gz", "rt") as stream:
            summary = stream.read()
        for field, name, cast in [(r"WNS \(ns\)", "slack_ns", float), (r"TNS \(ns\)", "tns_ns", float),
                                  ("Violating Paths", "violations", int), ("All Paths", "paths", int)]:
            row = required(rf"\|\s*{field}:\|\s*({NUMBER})\s*\|", summary, f"{stage} {check} {field}")
            metrics[f"{check}_{name}"] = cast(row[1])
        if check == "setup":
            metrics["density_pct"] = float(required(rf"Density: ({NUMBER})%", summary, "density")[1])
            for field, name in [("max_tran", "max_transition"), ("max_cap", "max_capacitance"),
                                ("max_fanout", "max_fanout")]:
                row = required(rf"\|\s*{field}\s*\|.*\|\s*(\d+) \(\d+\)\s*\|", summary, field)
                metrics[name] = int(row[1])
    area = (directory / "area.rpt").read_text()
    row = required(rf"^\s*{re.escape(top)}\s+(\d+)\s+({NUMBER})\s*$", area, "design area")
    metrics["cells"] = int(row[1])
    metrics["area_um2"] = float(row[2])
    power = (directory / "power.rpt").read_text()
    required(r"Power Units\s*=\s*1mW", power, "Innovus power unit")
    metrics["power_uw"] = 1000 * float(required(rf"^Total Power:\s+({NUMBER})", power, "total power")[1])
    if phase == "cts":
        skew = (directory / "skew.rpt").read_text()
        rows = re.findall(rf"^(?:late|early):\S+\s+\S+\s+\S+\s+{NUMBER}\s+({NUMBER})"
                          rf"\s+{NUMBER}\s+{NUMBER}\s+.*?\s+(?:-|{NUMBER})\s+({NUMBER})\s", skew, re.M)
        if not rows:
            raise StepError("Missing clock skew measurements in skew.rpt")
        metrics["max_latency_ns"] = max(float(latency) for latency, _ in rows)
        metrics["max_skew_ns"] = max(float(value) for _, value in rows)
    return {f"{phase}_{key}": value for key, value in metrics.items()}
