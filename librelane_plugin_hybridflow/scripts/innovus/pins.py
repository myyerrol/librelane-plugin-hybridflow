"""Map LibreLane pin groups onto Innovus DEF tracks in database units."""
from decimal import Decimal
from math import ceil
import os
from pathlib import Path
import re

from librelane.scripts.odbpy.ioplace_parser import Order, parse


def group_pins(sides, names, policy):
    groups = {side: [] for side in sides}
    assigned = set()
    for side, spec in sides.items():
        def key(name):
            bus = re.sub(r"\[\d+\]", "", name)
            bits = tuple(map(int, re.findall(r"\[(\d+)\]", name)))
            return (bits, bus) if spec.sort_mode == Order.bitMajor else (bus, bits)

        for pattern in spec.pins:
            if isinstance(pattern, int):
                groups[side].append(pattern)
                continue
            match = re.compile(pattern).fullmatch
            pins = sorted(filter(match, names), key=key)
            if not pins:
                if policy in ("both", "unmatched_cfg"):
                    raise ValueError(f"No port matches {pattern}")
                print(f"Warning: no port matches {pattern}")
            duplicates = assigned.intersection(pins)
            if duplicates:
                raise ValueError(f"Multiple pin patterns match {sorted(duplicates)}")
            groups[side].extend(pins)
            assigned.update(pins)
    missing = sorted(set(names) - assigned)
    if missing and policy in ("both", "unmatched_design"):
        raise ValueError(f"Ports missing from pin order: {missing}")
    for index, pin in enumerate(missing):
        side = "NESW"[index % 4]
        print(f"Warning: assigning unmatched port {pin} to {side}")
        groups[side].append(pin)
    for side, spec in sides.items():
        if spec.reverse_result:
            groups[side].reverse()
    return groups


def distribute(pins, tracks):
    count = sum(pin if isinstance(pin, int) else 1 for pin in pins)
    if not count:
        return
    stride = len(tracks) // count
    if stride == 0:
        raise ValueError(f"Need {count} pin slots, only {len(tracks)} available")
    index = (len(tracks) - 1 - stride * (count - 1)) // 2
    for pin in pins:
        if isinstance(pin, int):
            index += stride * pin
        else:
            yield pin, tracks[index]
            index += stride


def place(config, floorplan, names):
    sides = parse(Path(config["IO_PIN_ORDER_CFG"]).read_text())
    groups = group_pins(sides, names, config["ERRORS_ON_UNMATCHED_IO"])
    units = int(re.search(r"UNITS DISTANCE MICRONS (\d+)", floorplan)[1])
    box = re.search(r"DIEAREA\s+([^;]+);", floorplan)[1]
    left, bottom, right, top = map(int, re.findall(r"-?\d+", box))
    edges = {"N": ("TOP", top), "S": ("BOTTOM", bottom),
             "E": ("RIGHT", right), "W": ("LEFT", left)}
    for side, pins in groups.items():
        if not pins:
            continue
        vertical = side in "NS"
        prefix = "IO_PIN_V_" if vertical else "IO_PIN_H_"
        layer = config[prefix + "LAYER"]
        axis = "X" if vertical else "Y"
        pattern = rf"TRACKS {axis} (\d+) DO (\d+) STEP (\d+) LAYER {re.escape(layer)}\s*;"
        grid = re.search(pattern, floorplan)
        if not grid:
            raise ValueError(f"No {axis} tracks for {layer}")
        origin, count, pitch = map(int, grid.groups())
        # ICsprout55 MET2-MET5 have 0.1 um nominal width and spacing.
        width = Decimal("0.1") * Decimal(config[prefix + "THICKNESS_MULT"])
        minimum = max(width + Decimal("0.1"), sides[side].min_distance or 0)
        skip = ceil(minimum * units / pitch)
        tracks = range(origin, origin + count * pitch, skip * pitch)
        edge, fixed = edges[side]
        for name, position in distribute(pins, tracks):
            x, y = (position, fixed) if vertical else (fixed, position)
            yield name, edge, layer, x / units, y / units, width, config.get(prefix + "LENGTH", "")


if __name__ == "__main__":
    names = Path("ports.txt").read_text().splitlines()
    with Path("pins.tsv").open("w") as output:
        for row in place(os.environ, Path("tracks.def").read_text(), names):
            print(*row, sep="\t", file=output)
