"""Read commercial signoff evidence from a single archived LibreLane run."""
from collections import Counter
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re

from .steps.qor import NUMBER
from .steps.tempus import coverage_rows


CORNERS = (("SS", "RCworst"), ("FF", "RCbest"))


def read_json(path):
    if path is None or not path.is_file():
        return {}
    return json.loads(path.read_text())


def read_text(directory, name):
    if directory is None or not (directory / name).is_file():
        return ""
    return (directory / name).read_text(errors="replace")


def first(pattern, text):
    match = re.search(pattern, text, re.M)
    return match[1].strip() if match else None


def normalized_message(line):
    """Keep tool messages stable across host and run directories."""
    return re.sub(r'(?<![\w.])/(?:[^/\s"]+/)+', "", " ".join(line.split()))


def tool_messages(directory, filename):
    if directory is None or not (directory / filename).is_file():
        return {}
    messages = Counter()
    with (directory / filename).open(errors="replace") as log:
        for line in log:
            if re.match(r"^\s*(?:\*\*)?(?:WARN(?:ING)?|ERROR|FATAL):", line, re.I):
                messages[normalized_message(line)] += 1
    return dict(sorted(messages.items()))


def rule_results(text):
    """Only top-level RULECHECK rows are totals. Indented rows repeat them by cell."""
    results = {}
    for name, count in re.findall(
        r"^RULECHECK\s+(\S+).*?(?:TOTAL Result Count =\s*(\d+)|NOT EXECUTED)", text, re.M
    ):
        results[name] = int(count) if count else "NOT EXECUTED"
    return results


def marker_bounds(directory, filename, rules):
    """Collect bounding boxes for ASCII polygon and edge results in database units."""
    failing = {name for name, count in rules.items() if isinstance(count, int) and count}
    if not failing or not directory or not (directory / filename).is_file():
        return {}
    boxes = {}
    with (directory / filename).open(errors="replace") as stream:
        header = stream.readline().split()
        if len(header) != 2 or not header[1].isdigit():
            return {}
        cell = header[0]
        rule = None
        for line in stream:
            line = line.strip()
            if line in rules:
                rule = line if line in failing else None
                cell = header[0]
            if not rule:
                continue
            if line.startswith("CN "):
                cell = line.split()[1]
            shape = re.fullmatch(r"([pe])\s+\d+\s+(\d+)", line)
            if not shape:
                continue
            xs, ys = [], []
            for _ in range(int(shape[2])):
                points = next(stream, "").split()
                if len(points) not in (2, 4) or not all(v.lstrip("-").isdigit() for v in points):
                    break
                xs.extend(map(int, points[::2]))
                ys.extend(map(int, points[1::2]))
            else:
                if xs:
                    box = (min(xs), min(ys), max(xs), max(ys))
                    boxes.setdefault((rule, cell), []).append(box)
    if not boxes:
        return {}
    rows = {"Database units per µm": int(header[1])}
    for (rule, cell), bounds in sorted(boxes.items()):
        for index, box in enumerate(sorted(bounds), 1):
            rows[f"{rule} / {cell} / {index}"] = ", ".join(map(str, box))
    return rows


def rule_summary(text, results):
    executed = first(r"^TOTAL (?:DRC|ERC) RuleChecks Executed:\s*(\d+)", text)
    skipped = sum(value == "NOT EXECUTED" for value in results.values())
    summary = {
        "Rules executed": int(executed) if executed else None,
        "Rules listed as not executed": skipped if results else None,
    }
    warnings = re.search(r"^--- RUNTIME WARNINGS\n---\n(.*?)^-{10,}", text, re.M | re.S)
    if warnings:
        messages = [line for line in warnings[1].splitlines() if line.strip()]
        summary["Runtime warning lines"] = len(messages)
    for label, value in re.findall(r"^TOTAL ERC (PATHCHK .+?):\s*(\d+)", text, re.M):
        summary[label] = int(value)
    return summary


def density_limits(directory, measured):
    """Read simple DENSITY comparisons from the result database, independent of the live PDK."""
    limits = {}
    if not measured or not (directory / "drc_CAL.OUT").is_file():
        return limits
    comparison = re.compile(rf"\bDENSITY\s+\S+\s+([<>])\s*({NUMBER})\s+.*?\bPRINT\s+(\S+)\.log\b")
    with (directory / "drc_CAL.OUT").open(errors="replace") as database:
        for line in database:
            match = comparison.search(line)
            if not match:
                continue
            rule = match[3].removeprefix("density_report_")
            minimum = match[1] == "<"
            if rule not in measured or not rule.endswith("_min" if minimum else "_max"):
                continue
            limit = Decimal(match[2]) * 100
            limits[f"{rule} limit (%)"] = limit
            gap = limit - measured[rule] if minimum else measured[rule] - limit
            limits[f"{rule} violation (percentage points)"] = gap
            if len(limits) == 2 * len(measured):
                break
    return limits


def density_extremes(directory, rules):
    """Use the worst printed window for each failing minimum or maximum rule."""
    result = {}
    if not directory:
        return result
    for path in sorted(directory.glob("*_D_*.log")):
        rule = path.stem.removeprefix("density_report_")
        count = rules.get(rule)
        if not isinstance(count, int) or not count or not rule.endswith(("_min", "_max")):
            continue
        extreme = min if rule.endswith("_min") else max
        with path.open(errors="replace") as windows:
            for line in windows:
                fields = line.split()
                if len(fields) != 5:
                    continue
                try:
                    fraction = Decimal(fields[-1])
                except InvalidOperation:
                    continue
                if fraction.is_finite() and 0 <= fraction <= 1:
                    percent = (fraction * 100).normalize()
                    result[rule] = extreme(result.get(rule, percent), percent)
    return result


def lvs_details(text):
    """Read the last (top-level) matched/unmatched summary in a Calibre LVS report."""
    details = {}
    _, _, top = text.rpartition("INITIAL NUMBERS OF OBJECTS")
    initial, _, transformed = top.partition("NUMBERS OF OBJECTS AFTER TRANSFORMATION")
    for stage, block in (("before", initial), ("after", transformed)):
        totals = re.findall(r"^[ \t]*(Ports|Nets|Total Inst):[ \t]+(\d+)[ \t]+(\d+)[ \t]*$", block, re.M)
        for name, layout, source in totals:
            label = "Instances" if name == "Total Inst" else name
            details[f"{label} {stage} transformation, layout"] = int(layout)
            details[f"{label} {stage} transformation, source"] = int(source)
    columns = ("matched layout", "matched source", "unmatched layout", "unmatched source")
    for name, *counts in re.findall(
        r"^[ \t]*(Ports|Nets|Total Inst):[ \t]+(\d+)[ \t]+(\d+)[ \t]+(\d+)[ \t]+(\d+)[ \t]*$",
        text, re.M,
    ):
        label = "Instances" if name == "Total Inst" else name
        for column, count in zip(columns, counts):
            details[f"{label}, {column}"] = int(count)
    for count, kind in re.findall(r"^\s*(\d+) (\w+) (?:was|were) matched arbitrarily\.", text, re.M):
        details[f"Arbitrarily matched {kind}"] = int(count)
    for count, side in re.findall(r"^\s*(\d+) (layout|source) instances? (?:was|were) filtered", text, re.M):
        details[f"Filtered {side} instances"] = int(count)
    if text:
        warnings = re.findall(r"^[ \t]*Warning:[ \t]+(.+)$", text, re.M)
        warnings = sorted({normalized_message(message) for message in warnings})
        details["Distinct LVS warnings"] = len(warnings)
        for index, message in enumerate(warnings, 1):
            details[f"Warning {index}"] = message
    return details


def lvs_components(text):
    """Extract the per-component columns in the top-level LVS matching table."""
    top = re.split(r"Unmatched\s+Unmatched\s+Component", text)[-1]
    result = {}
    for line in top.splitlines():
        if line.strip().startswith("Total Inst:"):
            break
        fields = line.strip().removeprefix("Instances:").split()
        if len(fields) == 5 and all(field.isdigit() for field in fields[:4]):
            result[fields[4]] = " / ".join(fields[:4])
    return result


def parasitics(text):
    data = {}
    for kind, count, annotated, missing in re.findall(
        r"^\|\s*([^|\n]+?)\s*\|\s*(\d+)\s*\|\s*(\d+) +[\d.]+%\s*\|\s*(\d+) +[\d.]+%", text, re.M
    ):
        if kind == "total":
            data["Unannotated nets"] = int(missing)
            if int(count):
                data["Annotation (%)"] = round(100 * int(annotated) / int(count), 4)
        else:
            data[f"{kind} (total / annotated / missing)"] = f"{count} / {annotated} / {missing}"
    units = re.search(r"\|\s*Annotated\s*\|\s*Res \((\w+)\)\s*\|\s*Cap \((\w+)\)\s*\|\s*XCap \((\w+)\)", text)
    if units:
        for row, *values in re.findall(
            rf"^\|\s*(Count|Value)\s*\|\s*({NUMBER})\s*\|\s*({NUMBER})\s*\|\s*({NUMBER})\s*\|", text, re.M
        ):
            for label, unit, value in zip(("Res", "Cap", "XCap"), units.groups(), values):
                if row == "Count":
                    data[f"{label} count"] = int(Decimal(value))
                else:
                    data[f"{label} ({unit})"] = Decimal(value)
    return data


def timing_breakdown(summary):
    """Retain native WNS, TNS and failing endpoint columns, including N/A values."""
    groups = {}
    category = None
    for line in summary.splitlines():
        heading = re.match(r"\s*(SETUP|HOLD|DRV|Clock checks)\s+WNS\s+TNS\s+FEP", line)
        if heading:
            category = heading[1]
        row = re.match(r"\s*(?:Group|Check)\s*:\s*(.+?)\s+(\S+)\s+(\S+)\s+(\d+)\s*$", line)
        if category and row:
            groups[f"{category} / {row[1]}"] = " / ".join(row.groups()[1:])
    return groups


def timing_paths(report):
    """Retain every path returned by report_timing, with stable path identifiers."""
    paths = {}
    for path in re.split(r"^Path \d+:", report, flags=re.M)[1:]:
        start = first(r"^Beginpoint:\s+(\S+)", path)
        end = first(r"^Endpoint:\s+(\S+)", path)
        slack = first(rf"^[ \t]*=?[ \t]*Slack Time\s+({NUMBER})", path)
        if start and end and slack:
            pair = f"{start} → {end}"
            paths.setdefault(pair, []).append(Decimal(slack))
    rows = {}
    for pair, slacks in sorted(paths.items()):
        for index, value in enumerate(sorted(slacks), 1):
            label = pair if len(slacks) == 1 else f"{pair} ({index})"
            rows[label] = value
    return rows


def timing_constraints(directory):
    rows = {}
    checks = read_text(directory, "check.rpt")
    issues = [normalized_message(line) for line in checks.splitlines() if line.strip() and not line.startswith("#")]
    for index, issue in enumerate(issues, 1):
        rows[f"check_timing finding {index}"] = issue
    report = read_text(directory, "constraints.rpt")
    for block in re.split(r"\n\s*\n", report):
        lines = [normalized_message(line) for line in block.splitlines()
                 if line.strip() and not line.startswith("#") and line.strip().strip("-")]
        if len(lines) >= 2:
            rows[lines[0].removeprefix("Check type : ")] = " · ".join(lines[1:])
    return rows


def timing_details(directory, corner, appendices):
    summary = read_text(directory, "summary.rpt")
    log = read_text(directory, "tempus.log")
    sdf = min(directory.glob("*.sdf"), default=None) if directory else None
    details = {
        "Tempus": first(r"^#\s+Generated by:\s+Cadence Tempus (\S+)", summary),
        "Analysis mode": first(r"^# Analysis Mode: (.+)$", log),
        "Signal integrity": first(r"^# Signoff Settings: SI (\w+)", log),
        "SDF": sdf.name if sdf else None,
    }
    messages = re.search(r"Message Summary: (\d+) warning\(s\), (\d+) error\(s\)", log)
    if messages:
        details.update(Warnings=int(messages[1]), Errors=int(messages[2]))
    codes = Counter(re.findall(r"^\*\*(?:WARN|ERROR):\s*\(([\w-]+)\)", log, re.M))
    for code in sorted(codes):
        details[f"Messages {code}"] = codes[code]
    clocks = read_text(directory, "clocks.rpt")
    for clock, source, period, lead, trail, generated, propagated in re.findall(
        rf"^\s*(\S+)\s+(\S+)\s+({NUMBER})\s+({NUMBER})\s+({NUMBER})\s+([yn])\s+([yn])\s*$",
        clocks, re.M,
    ):
        details[f"Clock {clock} source"] = source
        details[f"Clock {clock} period / lead / trail (ns)"] = f"{period} / {lead} / {trail}"
        details[f"Clock {clock} generated / propagated"] = f"{generated} / {propagated}"
    for mode in ("Setup", "Hold"):
        report = read_text(directory, f"{mode.lower()}.rpt")
        appendices[f"{corner} {mode.lower()} path slacks (ns)"] = timing_paths(report)
        path = report.split("\nPath 2:", 1)[0]
        start = first(r"^Beginpoint:\s+(\S+)", path)
        end = first(r"^Endpoint:\s+(\S+)", path)
        if start and end:
            details[f"Worst {mode.lower()} path"] = f"{start} → {end}"
            for field in ("CPPR Adjustment", "Uncertainty", "Required Time", "Arrival Time", "Slack Time"):
                value = first(rf"^[ \t]*[=+-]?[ \t]*{field}\s+({NUMBER})", path)
                if value:
                    details[f"{mode} {field} (ns)"] = Decimal(value)
    coverage = {}
    for name, *counts in coverage_rows(read_text(directory, "coverage.rpt")):
        coverage[name] = " / ".join(counts)
    untested = read_text(directory, "untested.rpt")
    appendices[f"{corner} constraint checks"] = timing_constraints(directory)
    appendices[f"{corner} untested checks by pin"] = {
        normalized_message(pins): normalized_message(reason)
        for pins, reason in re.findall(r"^[ \t]*(.+?)\s+UNTESTED[ \t]+(.+)$", untested, re.M)
    }
    reasons = Counter(re.findall(r"\bUNTESTED[ \t]+(.+)$", untested, re.M))
    for reason in sorted(reasons):
        details[f"Untested: {reason.strip()}"] = reasons[reason]
    for label, report in (("All", "unconstrained.rpt"), ("Data", "unconstrained_data.rpt")):
        endpoints = Counter()
        arrivals = {}
        pattern = rf"^\s*\d+\s+(\S+ [\^v])\s+(\S+) ([\^v])\s+Unconstrained Path\s+({NUMBER})"
        for start, endpoint, edge, arrival in re.findall(pattern, read_text(directory, report), re.M):
            pin = endpoint.rsplit("/", 1)[-1] if "/" in endpoint else "port"
            endpoints[pin] += 1
            arrivals.setdefault(f"{start} → {endpoint} {edge}", []).append(Decimal(arrival))
        appendices[f"{corner} {label.lower()} unconstrained path arrivals (ns)"] = {
            path: " / ".join(format(value, "f") for value in sorted(values))
            for path, values in sorted(arrivals.items())
        }
        for pin, count in sorted(endpoints.items()):
            details[f"{label} unconstrained paths ending at {pin}"] = count
    return details, coverage, timing_breakdown(summary)


def extraction_details(directory):
    details = {}
    if not directory:
        return details
    lvs = read_text(directory, "lvs.rep")
    if re.search(r"\bINCORRECT\b", lvs):
        details["Extraction LVS"] = False
    elif re.search(r"\bCORRECT\b", lvs):
        details["Extraction LVS"] = True
    details.update(lvs_details(lvs))
    erc = read_text(directory, "erc.summary")
    markers = first(r"^TOTAL ERC RuleCheck Results Generated:\s*(\d+)", erc)
    if markers:
        details["Extraction ERC markers"] = int(markers)
    spef = min(directory.glob("*.spef"), key=lambda p: (p.name == "raw.spef", p.name), default=None)
    if spef:
        details["SPEF"] = spef.name
        with spef.open(errors="replace") as stream:
            for line in stream:
                if line.startswith(("*PORTS", "*D_NET", "*NAME_MAP")):
                    break
                if line.startswith("*VERSION ") and len(line.split()) > 1:
                    details["Calibre xRC"] = line.split(maxsplit=1)[1].strip().strip('"')
                if line.startswith("// CIRCUIT TEMPERATURE "):
                    details["Extraction temperature"] = line.split()[-1]
    return details


def basename(value):
    if isinstance(value, list):
        value = value[0] if value else None
    return Path(value).name if value else None


class SignoffEvidence:
    """Collect comparable measurements without deriving a new signoff verdict."""

    def __init__(self, run):
        self.steps = {}
        if run:
            for directory in sorted(run.glob("[0-9]*-*")):
                if directory.is_dir():
                    self.steps[directory.name.split("-", 1)[1]] = directory
        self.config = read_json(run / "resolved.json" if run else None)
        self.metrics = read_json(run / "final/metrics.json" if run else None)
        if not self.metrics:
            # On an interrupted flow, retain measurements from completed steps only.
            for directory in reversed(self.steps.values()):
                saved = read_json(directory / "state_out.json").get("metrics")
                if saved:
                    self.metrics = dict(saved)
                    self.metrics.pop("signoff_passed", None)
                    break
        imported = self.steps.get("classic-import")
        self.hashes = read_json(imported / "inputs.json" if imported else None).get("sha256", {})
        checker = read_text(self.steps.get("misc-classicsignoffreport"), "signoff.rpt")
        self.checks = {
            key: (status, value)
            for status, key, value in re.findall(r"^(PASS|INFO|FAIL) (\S+) = (.+)$", checker, re.M)
        }
        self.rules = {}
        self.details = {}
        self.appendices = {}
        self.physical_verification()
        for corner, rc in CORNERS:
            self.timing(corner, rc)

    def physical_verification(self):
        drc = self.steps.get("calibre-drc")
        original = self.steps.get("calibre-lvs")
        diagnostic = self.steps.get("calibre-devicelvs")
        removed = read_text(diagnostic, "excluded-instances.rpt")
        cells = Counter(re.findall(r"^X\S+\s+(\S+)\s+\$PINS", removed.replace("\n+", " "), re.M))
        self.details["Excluded supply-only instances by cell"] = dict(sorted(cells.items()))
        conversion = read_text(original, "v2lvs.log")
        counts = re.search(r"(\d+) modules parsed, containing (\d+) module instantiations and (\d+) gate", conversion)
        if counts:
            self.details["Verilog to CDL conversion"] = {
                "v2lvs": first(r"^//\s+v2lvs (\S+)", conversion),
                "Modules": int(counts[1]),
                "Module instances": int(counts[2]),
                "Gate instance calls": int(counts[3]),
            }
        for directory, log in (
            (drc, "calibre-drc.log"), (self.steps.get("calibre-antenna"), "calibre-antenna.log"),
            (original, "v2lvs.log"), (original, "calibre-lvs.log"), (diagnostic, "calibre-devicelvs.log"),
        ):
            self.appendices[f"{log} warnings and errors"] = tool_messages(directory, log)
        if self.metrics.get("empty_cells") == 0:
            # DeviceLVS reuses the original comparison when no cells are removed.
            diagnostic = original
        for label, directory, filename in (
            ("DRC", drc, "drc_CAL.SUM"),
            ("Antenna", self.steps.get("calibre-antenna"), "antenna_CAL.SUM"),
            ("Original ERC", original, "erc.summary"),
            ("Diagnostic ERC", diagnostic, "erc.summary"),
        ):
            text = read_text(directory, filename)
            self.rules[label] = rule_results(text)
            self.details[f"Calibre {label}"] = rule_summary(text, self.rules[label])
            results = filename.replace(".SUM", ".OUT").replace(".summary", ".results")
            self.appendices[f"{label} marker bounds (xmin, ymin, xmax, ymax in DBU)"] = marker_bounds(
                directory, results, self.rules[label]
            )
            if label == "DRC":
                self.calibre = first(r"^Calibre Version:\s+(\S+)", text)
        self.densities = density_extremes(drc, self.rules["DRC"])
        self.details["DRC density limits and margins"] = density_limits(drc, self.densities)
        for stage, directory in (("Original", original), ("Diagnostic", diagnostic)):
            lvs = read_text(directory, "lvs.rep")
            self.details[f"{stage} LVS matching"] = lvs_details(lvs)
            title = f"{stage} LVS components (matched layout / source, unmatched layout / source)"
            self.appendices[title] = lvs_components(lvs)
            missing = re.findall(r"^\s*\d+\s+\*\* missing instance \*\*\s+(\S+)\s+(\S+)", lvs, re.M)
            self.appendices[f"{stage} LVS source-only instances"] = dict(sorted(missing))
            missing = re.findall(r"^\s*\d+\s+(\S+)\s+(\S+)\s+\*\* missing instance \*\*", lvs, re.M)
            self.appendices[f"{stage} LVS layout-only instances"] = dict(sorted(missing))

    def timing(self, corner, rc):
        extraction = self.steps.get("calibre-signoffxrc")
        directory = self.steps.get("tempus-classic" + corner.lower())
        rc_dir = extraction / rc if extraction else None
        rc_data = extraction_details(rc_dir)
        rc_data.update(parasitics(read_text(directory, "parasitics.rpt")))
        erc = read_text(rc_dir, "erc.summary")
        self.rules[f"{rc} extraction ERC"] = rule_results(erc)
        rc_data.update(rule_summary(erc, self.rules[f"{rc} extraction ERC"]))
        for log in ("lvs.log", "pdb.log", "fmt.log"):
            self.appendices[f"{rc} {log} warnings and errors"] = tool_messages(rc_dir, log)
        self.appendices[f"{corner} Tempus warnings and errors"] = tool_messages(directory, "tempus.log")
        details, coverage, breakdown = timing_details(directory, corner, self.appendices)
        self.details[f"{corner} / {rc} parasitics"] = rc_data
        self.details[f"{corner} clocks, paths and diagnostics"] = details
        self.details[f"{corner} coverage (total / met / violated / untested)"] = coverage
        self.details[f"{corner} groups and checks (WNS / TNS / FEP)"] = breakdown
