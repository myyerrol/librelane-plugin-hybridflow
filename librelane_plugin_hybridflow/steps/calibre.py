"""Calibre layout finishing and physical verification."""
from pathlib import Path
import re

from librelane.state import DesignFormat as DF
from librelane.steps import Step, StepError

from ..scripts.calibre.open_gds import viewer_command
from .base import ToolStep, SCRIPTS


@Step.factory.register()
class OpenGUI(ToolStep):
    id = "Calibre.OpenGUI"
    name = "Open GDS in Calibre DESIGNrev"
    inputs = [DF.gds]
    outputs = []
    keys = ["ICS55_ROOT"]

    def run(self, state_in, **kwargs):
        try:
            command = viewer_command(Path(state_in[DF.gds]), self.config["ICS55_ROOT"], self.directory)
        except (OSError, ValueError) as exc:
            raise StepError(str(exc)) from exc
        self.run_subprocess(command, cwd=self.directory)
        return {}, {}


@Step.factory.register()
class Fill(ToolStep):
    id = "Calibre.Fill"
    name = "Dummy Fill"
    inputs = [DF.gds]
    outputs = [DF.gds]

    def run(self, state_in, **kwargs):
        gds = Path(state_in[DF.gds]).absolute()
        rules = (SCRIPTS / "calibre/fill.svrf").read_text()
        (self.directory / "fill.svrf").write_text(rules.replace("@GDS@", str(gds)).replace("@TOP@", self.top))
        self.tool(["calibre", "-drc", "fill.svrf"])
        self.artifact("fill.out")
        self.tool(["calibredrv", SCRIPTS / "calibre/fill.tcl"], GDS=gds, log="merge.log", marker="FILL_DONE")
        return {DF.gds: self.artifact(self.top + ".gds")}, {}


def layout_deck(template, top, gds, cdl=None):
    deck = Path(template).read_text(encoding="latin1")
    paths = {"LAYOUT PATH": Path(gds).absolute(), "LAYOUT PRIMARY": top}
    if cdl:
        paths.update({"SOURCE PRIMARY": top, "SOURCE PATH": cdl})
    for key, value in paths.items():
        deck, count = re.subn('^' + key + ' ".*?"', lambda _: f'{key} "{value}"', deck, flags=re.M)
        if count != 1:
            raise StepError("Unexpected deck directive " + key)
    return deck


def lvs_correct(report):
    text = report.read_text()
    return bool(re.search(r"\bCORRECT\b", text)) and not re.search(r"\bINCORRECT\b", text)


class Check(ToolStep):
    inputs = [DF.gds]
    outputs = []

    def verify(self, state, lvs=False):
        deck = layout_deck(self.config[self.keys[0]], self.top, state[DF.gds],
                           self.top + ".cdl" if lvs else None)
        (self.directory / "run.tvf").write_text(deck, encoding="latin1")
        self.tool(["calibre", "-lvs" if lvs else "-drc", "-hier", "run.tvf"])

    def count(self, report, label):
        match = re.search(label + r":\s+(\d+)", (self.directory / report).read_text(), re.I)
        if not match:
            raise StepError(f"Missing {label} in {report}")
        return int(match[1])

    def run(self, state_in, **kwargs):
        self.verify(state_in)
        total = self.count(self.report, "TOTAL DRC Results Generated")
        return {}, {self.metric: total}


@Step.factory.register()
class DRC(Check):
    id = "Calibre.DRC"
    name = "Design Rule Check"
    keys = ["DRC"]
    report = "drc_CAL.SUM"
    metric = "drc_results"


@Step.factory.register()
class Antenna(Check):
    id = "Calibre.Antenna"
    name = "Antenna Check"
    keys = ["ANT"]
    report = "antenna_CAL.SUM"
    metric = "ant_results"


@Step.factory.register()
class LVS(Check):
    id = "Calibre.LVS"
    name = "Layout Versus Schematic and ERC"
    keys = ["LVS", "CELL_CDLS"]
    inputs = [DF.gds, DF.pnl]
    outputs = [DF.cdl]

    def run(self, state_in, **kwargs):
        library = Path(self.config["CELL_CDLS"][0]).absolute()
        self.tool(["v2lvs", "-v", Path(state_in[DF.pnl]).absolute(), "-lsp", library,
                   "-s", library, "-o", self.top + ".cdl"], log="v2lvs.log")
        cdl = self.artifact(self.top + ".cdl")
        self.verify(state_in, lvs=True)
        correct = lvs_correct(self.directory / "lvs.rep")
        return {DF.cdl: cdl}, {"lvs_correct": correct,
                              "erc_results": self.count("erc.summary", "TOTAL ERC RuleCheck Results Generated")}
