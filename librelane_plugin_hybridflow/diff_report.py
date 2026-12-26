"""Join the two published CommercialSignoff reports in command-line order."""
from dataclasses import dataclass
from decimal import Decimal
import os
from pathlib import Path
import re

from .report import write_report
from .steps.qor import NUMBER


@dataclass
class LayoutReport:
    verdict: str
    design: str
    source: str
    tables: dict[tuple[str, str], dict[str, str]]
    folded: set[tuple[str, str]]


def difference(a, b):
    """Subtract the displayed numbers at the precision published by each report."""
    if not all(re.fullmatch(NUMBER, value) for value in (a, b)):
        return "N/A"
    delta = Decimal(b) - Decimal(a)
    return f"{delta:+f}" if delta else "0"


def read_tables(path):
    """Read the plugin's Markdown tables. Literal pipes in cells are already escaped."""
    text = path.read_text(encoding="utf-8")
    status = re.search(r"^\*\*Commercial verdict: (PASS|FAIL|INCOMPLETE)\*\*$", text, re.M)
    design = re.search(r"^Design: `([^`]+)`", text, re.M)
    source = re.search(r"^Classic input: \[([^\]]+)\]", text, re.M)
    if not status or not design or not source:
        raise ValueError(f"Missing CommercialSignoff header in {path}")

    tables = {}
    folded = set()
    in_details = False
    category = ""
    title = None
    columns = None
    for line in text.splitlines():
        if line in ("<details>", "</details>"):
            in_details = line == "<details>"
            title = None
        if line.startswith("## "):
            category = line.removeprefix("## ")
            title = category
            columns = None
        elif line.startswith("### "):
            title = line.split(" ", 1)[1]
            columns = None
        if not title or not line.startswith("| ") or not line.endswith(" |"):
            continue
        cells = line[2:-2].split(" | ")
        if cells[0] == "---":
            continue
        key = (category, title)
        if columns is None:
            columns = cells[1:]
            tables[key] = {}
            if in_details:
                folded.add(key)
            continue
        if len(cells) != len(columns) + 1:
            raise ValueError(f"Invalid table row in {path} under {title}")
        for column, value in zip(columns, cells[1:]):
            label = cells[0] if len(columns) == 1 else f"{cells[0]} / {column}"
            tables[key][label] = value
    return LayoutReport(status[1], design[1], source[1], tables, folded)


def comparison_table(key, tables, folded):
    category, title = key
    records = [side.get(key, {}) for side in tables]
    labels = dict.fromkeys(key for record in records for key in record)
    # A rule with zero markers is listed only in the full rule table on that side.
    if title.startswith("Calibre ") and title.endswith(" rules with markers"):
        check = title.removeprefix("Calibre ").removesuffix(" rules with markers")
        # Earlier reports kept the complete rule lists under Signoff evidence.
        for index, side in enumerate(tables):
            full = side.get((category, f"{check} markers"), side.get(("Signoff evidence", f"{check} markers"), {}))
            records[index] = full | records[index]
    lines = ["<details>", f"<summary>{title}</summary>", ""] if folded else []
    if title != category:
        lines += [f"### {title}", ""]
    lines += ["| Measurement | A | B | B - A |", "| --- | ---: | ---: | ---: |"]
    for label in labels:
        a, b = (record.get(label, "N/A") for record in records)
        delta = "N/A" if title.endswith("SHA-256") else difference(a, b)
        lines.append(f"| {label} | {a} | {b} | {delta} |")
    lines.append("")
    if folded:
        lines += ["</details>", ""]
    return lines


def write_diff_report(output: Path, snapshots, runs, *, direct=False):
    sides = []
    for label, snapshot, run in zip(("a", "b"), snapshots, runs):
        directory = run if direct else output / f"diff-{label}"
        path = directory / "report.md"
        if not path.exists():
            # A child can stop before LibreLane assigns a run directory.
            path.parent.mkdir(parents=True, exist_ok=True)
            write_report(snapshot, run, report=path)
        side = read_tables(path)
        if side.source != snapshot.name:
            raise ValueError(f"Unexpected Classic input in {path}: {side.source}")
        sides.append(side)

    lines = [
        "# CommercialVsClassicSignoff | Layout comparison" if direct else "# CommercialSignoffDiff | Layout comparison", "",
        f"**Layout A: {sides[0].verdict} · Layout B: {sides[1].verdict}**", "",
        "| Layout | Classic source | Design | Commercial signoff |",
        "| --- | --- | --- | --- |",
    ]
    for label, side, snapshot, run in zip(("A", "B"), sides, snapshots, runs):
        source = os.path.relpath(snapshot, output)
        folder = run.name if direct else f"diff-{label.lower()}"
        lines.append(f"| {label} | [{side.source}]({source}/) | {side.design} "
                     f"| [{side.verdict}]({folder}/report.md) |")
    lines += ["", "Numeric differences use B minus A. Density changes are in percentage points. "
              "N/A indicates an unavailable measurement or difference. Each layout uses its own final SDC.", ""]

    tables = [side.tables for side in sides]
    folded = sides[0].folded | sides[1].folded
    # Preserve the category of every table, including tables present on only one side.
    categories = {}
    for side in tables:
        for key in side:
            categories.setdefault(key[0], {})[key] = None
    for category, keys in categories.items():
        lines += [f"## {category}", ""]
        for key in sorted(keys, key=lambda item: item in folded):
            lines += comparison_table(key, tables, key in folded)
    report = output / "report.md"
    report.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return report
