"""Join the two published CommercialSignoff reports in command-line order."""
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
import re

from .report import write_report
from .steps.qor import NUMBER


@dataclass
class LayoutReport:
    verdict: str
    design: str
    source: str
    tables: dict[str, dict[str, str]]
    folded: set[str]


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
    title = None
    columns = None
    for line in text.splitlines():
        if line in ("<details>", "</details>"):
            in_details = line == "<details>"
            title = None
        if line.startswith(("## ", "### ")):
            title = line.split(" ", 1)[1]
            columns = None
        if not title or not line.startswith("| ") or not line.endswith(" |"):
            continue
        cells = line[2:-2].split(" | ")
        if cells[0] == "---":
            continue
        if columns is None:
            columns = cells[1:]
            tables[title] = {}
            if in_details:
                folded.add(title)
            continue
        if len(cells) != len(columns) + 1:
            raise ValueError(f"Invalid table row in {path} under {title}")
        for column, value in zip(columns, cells[1:]):
            label = cells[0] if len(columns) == 1 else f"{cells[0]} / {column}"
            tables[title][label] = value
    return LayoutReport(status[1], design[1], source[1], tables, folded)


def comparison_table(title, tables, folded):
    records = [side.get(title, {}) for side in tables]
    labels = dict.fromkeys(key for record in records for key in record)
    # A rule with zero markers is listed only in the full rule table on that side.
    if title.startswith("Calibre ") and title.endswith(" rules with markers"):
        check = title.removeprefix("Calibre ").removesuffix(" rules with markers")
        records = [side.get(f"{check} markers", {}) | record for side, record in zip(tables, records)]
    lines = ["<details>", f"<summary>{title}</summary>", ""] if folded else []
    lines += [f"## {title}", "", "| Measurement | A | B | B - A |", "| --- | ---: | ---: | ---: |"]
    for label in labels:
        a, b = (record.get(label, "N/A") for record in records)
        delta = "N/A" if title.endswith("SHA-256") else difference(a, b)
        lines.append(f"| {label} | {a} | {b} | {delta} |")
    lines.append("")
    if folded:
        lines += ["</details>", ""]
    return lines


def write_diff_report(output: Path, snapshots, runs):
    sides = []
    for label, snapshot, run in zip(("a", "b"), snapshots, runs):
        path = output / f"diff-{label}" / "report.md"
        if not path.exists():
            # A child can stop before LibreLane assigns a run directory.
            path.parent.mkdir(parents=True, exist_ok=True)
            write_report(snapshot, run, report=path)
        side = read_tables(path)
        if side.source != snapshot.name:
            raise ValueError(f"Unexpected Classic input in {path}: {side.source}")
        sides.append(side)

    lines = [
        "# CommercialSignoffDiff | Layout comparison", "",
        f"**Layout A: {sides[0].verdict} · Layout B: {sides[1].verdict}**", "",
        "| Layout | Classic source | Design | Commercial signoff |",
        "| --- | --- | --- | --- |",
    ]
    for label, side in zip(("A", "B"), sides):
        lines.append(f"| {label} | [{side.source}](../src/{side.source}/) | {side.design} "
                     f"| [{side.verdict}](diff-{label.lower()}/report.md) |")
    lines += ["", "Numeric differences use B minus A. Density changes are in percentage points. "
              "N/A indicates an unavailable measurement or difference. Each layout uses its own final SDC.", ""]

    tables = [side.tables for side in sides]
    folded = sides[0].folded | sides[1].folded
    titles = dict.fromkeys(title for side in tables for title in side)
    for title in sorted(titles, key=lambda name: name in folded):
        lines += comparison_table(title, tables, title in folded)
    report = output / "report.md"
    report.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return report
