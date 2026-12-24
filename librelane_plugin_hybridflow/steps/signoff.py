"""Read-only Classic import, device comparison, extraction and timing."""
import hashlib
import json
from pathlib import Path
import re
import shutil

from librelane.state import DesignFormat as DF
from librelane.steps import Step, StepError

from .base import ToolStep
from . import calibre, rcx, tempus


def digest(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1048576), b""):
            result.update(block)
    return result.hexdigest()


@Step.factory.register()
class ImportClassic(ToolStep):
    id = "Classic.Import"
    name = "Snapshot Classic Signoff Inputs"
    inputs = []
    outputs = [DF.gds, DF.nl, DF.pnl, DF.sdc]
    keys = ["CLASSIC_RUN", "CELL_SUFFIX"]

    def run(self, state_in, **kwargs):
        source = Path(self.config["CLASSIC_RUN"]).resolve()
        top = self.top
        if not re.fullmatch(r"[A-Za-z_]\w*", top):
            raise StepError("Invalid design name.")
        files = {
            DF.gds: f"final/gds/{top}.gds", DF.nl: f"final/nl/{top}.nl.v",
            DF.pnl: f"final/pnl/{top}.pnl.v", DF.sdc: f"final/sdc/{top}.sdc",
        }
        hashes = {}
        for name in [*files.values(), "resolved.json", "final/metrics.json"]:
            path = source / name
            if not path.is_file() or not path.resolve().is_relative_to(source) or not path.stat().st_size:
                raise StepError(f"Missing, empty or external Classic input: {path}")
            copy = self.directory / ("classic-" + path.name)
            shutil.copyfile(path, copy)
            hashes[name] = digest(copy)
            if hashes[name] != digest(path):
                raise StepError(f"Classic input changed during import: {path}")
        config = json.loads((self.directory / "classic-resolved.json").read_text())
        if config.get("DESIGN_NAME") != top:
            raise StepError("Classic and signoff design names differ.")
        suffix = self.config["CELL_SUFFIX"]
        for fmt in (DF.nl, DF.pnl):
            netlist = (self.directory / ("classic-" + Path(files[fmt]).name)).read_text()
            if set(re.findall(r"_(9T[SLH]VT)\b", netlist)) != {suffix}:
                raise StepError(f"Select the matching standard cell library for {files[fmt]}.")
        (self.directory / "inputs.json").write_text(json.dumps(
            {"source": str(source), "sha256": hashes}, indent=2) + "\n")
        views = {fmt: self.artifact("classic-" + Path(name).name) for fmt, name in files.items()}
        return views, {"classic_gds_sha256": hashes[files[DF.gds]]}


def device_cdl(source, library):
    """Remove only supply-only instances of empty physical cell definitions."""
    empty = set(re.findall(
        r"(?im)^\.SUBCKT[ \t]+((?:FILL\d+|TAPX\d+)_\w+)[ \t]+VDD VSS VNW VPW[ \t]*\n\.ENDS\b",
        library,
    ))
    kept, removed = [], []
    pins = sorted(["VDD=VDD", "VSS=VSS", "VNW=VDD", "VPW=VSS"])
    for line in re.split(r"\n(?!\+)", source):
        fields = line.replace("\n+", " ").split()
        if (len(fields) == 7 and fields[0].startswith("X") and fields[1] in empty
                and fields[2] == "$PINS" and sorted(fields[3:]) == pins):
            removed.append(line)
        else:
            kept.append(line)
    return "\n".join(kept), removed


@Step.factory.register()
class DeviceLVS(calibre.Check):
    id = "Calibre.DeviceLVS"
    name = "Diagnostic LVS With Empty Physical Cells Removed From CDL"
    keys = ["LVS", "CELL_CDLS"]
    inputs = [DF.gds, DF.cdl]
    outputs = [DF.cdl]

    def run(self, state_in, **kwargs):
        source = Path(state_in[DF.cdl])
        library = Path(self.config["CELL_CDLS"][0])
        netlist, removed = device_cdl(source.read_text(), library.read_text())
        (self.directory / "excluded-instances.rpt").write_text("\n".join(removed))
        if not removed:
            return {DF.cdl: state_in[DF.cdl]}, {
                "empty_cells": 0, "device_lvs_correct": state_in.metrics["lvs_correct"],
                "device_erc_results": state_in.metrics["erc_results"],
            }
        (self.directory / (self.top + ".cdl")).write_text(netlist)
        self.verify(state_in, lvs=True)
        return {DF.cdl: self.artifact(self.top + ".cdl")}, {
            "empty_cells": len(removed),
            "device_lvs_correct": calibre.lvs_correct(self.directory / "lvs.rep"),
            "device_erc_results": self.count("erc.summary", "TOTAL ERC RuleCheck Results Generated"),
        }


@Step.factory.register()
class SignoffXRC(rcx.XRC):
    id = "Calibre.SignoffXRC"
    name = "Re-extract Classic Layout at RCworst and RCbest"

    def run(self, state_in, **kwargs):
        if state_in.metrics.get("device_lvs_correct") is not True:
            raise StepError("Signoff extraction requires successful device LVS.")
        views, metrics = self.extract_layout(state_in)
        for corner, spef in views[DF.spef].items():
            with Path(spef).open() as stream:
                metrics[f"{corner}_nets"] = sum(line.startswith("*D_NET ") for line in stream)
        return views, metrics


def classic_sdc(text, top):
    """Accept only declarative constraints and literal OpenSTA object queries."""
    commands = {
        "create_clock", "set_clock_transition", "set_clock_uncertainty",
        "set_propagated_clock", "set_input_delay", "set_output_delay",
        "set_load", "set_driving_cell", "set_timing_derate", "set_max_fanout",
        "set_max_transition", "set_max_capacitance",
    }
    literal = r"[a-zA-Z0-9_./:+-]+"
    name = r"\{[a-zA-Z0-9_./:+\[\]-]+\}"
    query = rf"\[get_(?:ports|clocks) {name}\]"
    args = re.compile(rf"(?:[ \t]+(?:{literal}|{name}|{query}|\[current_design\]))+[ \t]*")
    constraints = []
    for lineno, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#") or line == f"current_design {top}":
            continue
        command = line.split()[0]
        if command not in commands or not args.fullmatch(line[len(command):]):
            raise StepError(f"Unsupported Classic SDC syntax on line {lineno}.")
        constraints.append(line)
    return "\n".join(constraints) + "\n"


class ClassicTiming(tempus.Tempus):
    inputs = [DF.nl, DF.spef, DF.sdc]

    def prepare_sdc(self, state_in):
        text = Path(state_in[DF.sdc]).read_text()
        (self.directory / "signoff.sdc").write_text(classic_sdc(text, self.top))


@Step.factory.register()
class ClassicSS(ClassicTiming):
    id = "Tempus.ClassicSS"
    name = "Classic STA (SS, RCworst)"
    corner = "SS"
    rc_corner = "RCworst"


@Step.factory.register()
class ClassicFF(ClassicTiming):
    id = "Tempus.ClassicFF"
    name = "Classic STA (FF, RCbest)"
    corner = "FF"
    rc_corner = "RCbest"
