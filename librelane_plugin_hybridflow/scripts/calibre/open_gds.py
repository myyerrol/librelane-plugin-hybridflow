#!/usr/bin/env python3
"""Open a Commercial flow layout in Siemens Calibre DESIGNrev."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


CHECKOUT = Path(__file__).resolve().parents[3]
PROJECT = CHECKOUT if (CHECKOUT / "pdks/ics55llulpX").is_dir() else Path.cwd()
PDK_RELEASE = "ics55-pdk/ICsprout_55LLULP1225_1P6M_5Ic_1T4Mc_RDL1_v1p11"


def display_rows(text, section):
    """Read flat records in one ICsprout55 display table."""
    _, marker, table = text.partition(section + "(")
    if not marker:
        raise ValueError(f"Missing {section} table in layer display data")
    body = table.partition("\n)")[0]
    for row in re.findall(r"^[ \t]*\(([^()\n]+)\)", body, re.M):
        yield row.split()


def write_layer_properties(destination, tech_dir):
    """Join the stream map, tech display packets, and DRF colors by layer and purpose."""
    drf = (tech_dir / "display.drf").read_text()
    tech = (tech_dir / "techfile.tf").read_text()
    colors = {row[1]: "#{:02x}{:02x}{:02x}".format(*map(int, row[2:5]))
              for row in display_rows(drf, "drDefineColor")}
    packets = {row[1]: (row[2], row[5]) for row in display_rows(drf, "drDefinePacket")}
    displays = {(row[0], row[1]): row[2] for row in display_rows(tech, "techDisplays")}
    # DESIGNrev uses named patterns instead of Cadence stipple bitmaps.
    patterns = {"blank": "clear", "hZigZag": "diagonal_right_wide",
                "vZigZag": "diagonal_left_wide", "pat1": "diagonal_left_wide",
                "dot3": "light_speckle"}
    with (tech_dir / "icsprout55.layermap").open() as mapping, destination.open("w") as props:
        for line in mapping:
            if not line.strip():
                continue
            layer, purpose, number, datatype = line.split()
            packet = displays.get((layer, purpose))
            stipple, outline = packets.get(packet, ("blank", "white"))
            pattern = patterns.get(stipple, "speckle")
            name = layer if purpose == "drawing" else f"{layer}.{purpose}"
            visible = int(purpose != "dm")
            props.write(f"{number}.{datatype} {colors[outline]} {pattern} {name} {visible} 1\n")


def final_gds(run):
    layouts = list((run / "final/gds").glob("*.gds"))
    if len(layouts) != 1:
        raise ValueError(f"Expected one final layout in {run}/final/gds")
    return layouts[0]


def verified(run):
    if (run / "status.json").is_file():
        return json.loads((run / "status.json").read_text()).get("result") == "passed"
    steps = [d for d in run.iterdir() if re.match(r"^\d+-", d.name)]
    last = max(steps, key=lambda d: int(d.name.split("-")[0]))
    if not last.name.endswith("-checker-signoff") or not (last / "state_out.json").is_file():
        return False
    metrics = json.loads((run / "final/metrics.json").read_text())
    return (all(metrics.get(key) == 0 for key in ("drc_results", "ant_results", "erc_results"))
            and metrics.get("lvs_correct")
            and all(metrics.get(f"{corner}_{check}_slack_ns", -1) >= 0
                    for corner in ("SS", "FF") for check in ("setup", "hold")))


def latest_gds(runs):
    layouts = sorted(runs.glob("*/final/gds/*.gds"), key=lambda p: p.stat().st_mtime_ns, reverse=True)
    for layout in layouts:
        try:
            if verified(layout.parents[2]) and layout.stat().st_size:
                return layout
        except (OSError, ValueError):
            continue
    raise FileNotFoundError(f"No verified final layout found in {runs}")


def viewer_command(path, root, work):
    """Prepare read-only DESIGNrev arguments and keep layer data in the viewer workspace."""
    if not path.is_file() or not path.stat().st_size:
        raise ValueError(f"Layout file is missing or empty: {path}")
    if path.suffix.lower() not in (".gds", ".gdsii"):
        raise ValueError("Select a .gds or .gdsii file.")
    viewer = shutil.which("calibredrv")
    if not viewer:
        raise FileNotFoundError("Load the Calibre environment to add calibredrv to PATH.")
    tech_dir = Path(root).resolve() / PDK_RELEASE / "techfile"
    props = work / "icsprout55.layerprops"
    write_layer_properties(props, tech_dir)
    print(f"Calibre DESIGNrev  {path.absolute()}", flush=True)
    print(f"ICsprout55 layer properties loaded from {tech_dir}", flush=True)
    return [viewer, "-noedit", "-endDepth", "64", str(path.absolute()), "-dl", str(props)]


def main():
    parser = argparse.ArgumentParser(description="Open a GDS layout in Calibre DESIGNrev in read-only mode.")
    parser.add_argument("target", nargs="?",
                        help="Run tag, run directory, or GDS file. Defaults to the latest verified run in ./runs.")
    parser.add_argument("--ics55-root", type=Path, help="External ICsprout55 data directory.")
    args = parser.parse_args()
    try:
        runs = Path.cwd() / "runs"
        path = Path(args.target).expanduser() if args.target else latest_gds(runs)
        if path.parent == Path(".") and not path.exists():
            path = runs / path
        if path.is_dir():
            path = final_gds(path)
        config = {}
        for parent in path.resolve().parents:
            resolved = parent / "resolved.json"
            if resolved.is_file():
                config = json.loads(resolved.read_text())
                break
        root = args.ics55_root or config.get("ICS55_ROOT") or PROJECT / "../../open-pdk/ics55"
        with tempfile.TemporaryDirectory(prefix="commercial-view-") as work:
            return subprocess.call(viewer_command(path, root, Path(work)), cwd=work)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
