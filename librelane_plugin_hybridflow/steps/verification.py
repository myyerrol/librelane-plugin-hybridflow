"""RTL lint and logical equivalence through routing."""
from pathlib import Path

from librelane.common import TclUtils
from librelane.state import DesignFormat as DF
from librelane.steps import Step

from .base import SCRIPTS, ToolStep, cadence_path
from .qor import required

RTL_KEYS = ["VERILOG_FILES", "VERILOG_INCLUDE_DIRS", "VERILOG_DEFINES", "SYNTH_PARAMETERS"]


@Step.factory.register()
class SpyGlass(ToolStep):
    id = "SpyGlass"
    name = "RTL Lint"
    inputs = []
    outputs = []
    keys = RTL_KEYS

    def run(self, state_in, **kwargs):
        project = self.directory / "lint.prj"
        with project.open("w") as stream:
            for source in self.config["VERILOG_FILES"]:
                path = TclUtils.escape(str(Path(source).absolute()))
                stream.write(f"read_file -type verilog {path}\n")
            stream.write(f"set_option top {self.top}\n")
            stream.write("set_option enableSV yes\n")
            for key, option in [("VERILOG_INCLUDE_DIRS", "incdir"), ("VERILOG_DEFINES", "define")]:
                values = self.config[key]
                if values:
                    arguments = TclUtils.join(map(str, values))
                    stream.write(f"set_option {option} [list {arguments}]\n")
            for parameter in self.config["SYNTH_PARAMETERS"] or []:
                stream.write(f"set_option param {TclUtils.escape(self.top + '.' + parameter)}\n")
        log = self.tool(["spyglass", "-batch", "-project", project.name, "-goals", "lint/lint_rtl"],
                        PATH=cadence_path())
        row = required(r"Reported Messages:\s+(\d+) Fatals,\s+(\d+) Errors,\s+(\d+) Warnings,\s+(\d+) Infos",
                       log, "SpyGlass lint summary")
        return {}, {f"spyglass_{key}": int(value) for key, value in
                    zip(("fatals", "errors", "warnings", "infos"), row.groups())}


@Step.factory.register()
class Formality(ToolStep):
    id = "Formality"
    name = "RTL to Synthesized Netlist Equivalence"
    inputs = [DF.synth, DF.svf]
    outputs = []
    keys = [*RTL_KEYS, "SS_DB"]

    prefix = "formality"
    netlist = DF.synth

    def reference(self, state):
        return {"SVF": Path(state[DF.svf]).absolute(), "POST_ROUTE": 0}

    def run(self, state_in, **kwargs):
        self.tool(["fm_shell", "-f", SCRIPTS / "formality/verify.tcl"],
                  NETLIST=Path(state_in[self.netlist]).absolute(), **self.reference(state_in),
                  PATH=cadence_path(), marker="FORMALITY_DONE")
        report = Path(self.artifact("verification.rpt")).read_text()
        required(r"^Verification SUCCEEDED\s*$", report, "Formality verification result")
        points = required(r"^\s*(\d+) Passing compare points", report, "Formality passing points")
        unmatched = Path(self.artifact("unmatched.rpt")).read_text()
        required(r"^No unmatched points\.", unmatched, "complete compare point matching")
        return {}, {self.prefix + "_equivalent": True, self.prefix + "_passing_points": int(points[1]),
                    self.prefix + "_unmatched_points": 0}


@Step.factory.register()
class PostRoute(Formality):
    id = "Formality.PostRoute"
    name = "Synthesized to Routed Netlist Equivalence"
    inputs = [DF.nl, DF.synth]
    keys = ["SS_DB"]
    prefix = "postroute"
    netlist = DF.nl

    def reference(self, state):
        return {"MAPPED_REFERENCE": Path(state[DF.synth]).absolute(), "POST_ROUTE": 1}
