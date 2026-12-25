"""Checkpoints are native Innovus archives so every step can run independently."""
from decimal import Decimal
from pathlib import Path
import sys

from librelane.state import DesignFormat as DF
from librelane.steps import Step, StepError
from librelane.steps.odb import CustomIOPlacement

from .variables import PDN_KEYS
from .qor import implementation_metrics
from .base import SCRIPTS, TIMING, ToolStep, cadence_path


class Innovus(ToolStep):
    inputs = [DF.enc]
    outputs = [DF.enc]
    keys = ["CELL_SUFFIX", *TIMING]

    def execute(self, state):
        env = {"PATH": cadence_path()}
        if DF.enc in self.inputs:
            env["CHECKPOINT"] = Path(state[DF.enc]).absolute()
        else:
            self.constraints("PNR_SDC_FILE")
            env["FLOW_PYTHON"] = sys.executable
            env["TECH_LEF"] = Path(self.config["TECH_LEFS"]["*"]).absolute()
            for corner in ("SS", "FF"):
                env[corner + "_LIB"] = Path(self.config["LIB"][corner][0]).absolute()
            env["NETLIST"] = Path(state[DF.nl]).absolute()
        self.tool(["innovus", "-no_gui", "-batch", "-files", SCRIPTS / "innovus/main.tcl"],
                  marker="INNOVUS_DONE", PHASE=self.id.split(".")[1].lower(), **env)

    def run(self, state_in, **kwargs):
        self.execute(state_in)
        phase = self.id.split(".")[1].lower()
        metrics = {} if phase == "floorplan" else implementation_metrics(self.directory, self.top, phase)
        return {DF.enc: self.artifact(phase + ".enc.dat.tar.gz")}, metrics


@Step.factory.register()
class Floorplan(Innovus):
    id = "Innovus.Floorplan"
    name = "Floorplanning, Pin Placement and PDN"
    inputs = [DF.nl]
    keys = [*Innovus.keys, "CELL_LEFS", "PLACE_SITE", "SS_RC",
            "FF_RC", "PNR_SDC_FILE", *PDN_KEYS,
            "DIE_AREA", "CORE_AREA", "FP_SIZING", "FP_CORE_UTIL", "FP_ASPECT_RATIO", "FP_CORE_MARGINS",
            *(v.name for v in CustomIOPlacement.config_vars)]


    def run(self, state_in, **kwargs):
        views, metrics = super().run(state_in, **kwargs)
        for row in Path(self.artifact("geometry.rpt")).read_text().splitlines():
            name, *coordinates = row.split()
            x0, y0, x1, y1 = map(Decimal, coordinates)
            if x1 <= x0 or y1 <= y0:
                raise StepError(f"Invalid {name} geometry")
            metrics[f"floorplan_{name}_width_um"] = x1 - x0
            metrics[f"floorplan_{name}_height_um"] = y1 - y0
            metrics[f"floorplan_{name}_area_um2"] = (x1 - x0) * (y1 - y0)
        metrics["floorplan_sizing"] = "absolute" if self.config["DIE_AREA"] else "relative"
        if "dc_area_um2" in state_in.metrics:
            area = Decimal(str(state_in.metrics["dc_area_um2"]))
            metrics["floorplan_util_pct"] = 100 * area / metrics["floorplan_core_area_um2"]
        return views, metrics


@Step.factory.register()
class Placement(Innovus):
    id = "Innovus.Placement"
    name = "Placement and Optimization"
    keys = [*Innovus.keys, "PL_TARGET_DENSITY_PCT"]


@Step.factory.register()
class CTS(Innovus):
    id = "Innovus.CTS"
    name = "Clock Tree Synthesis and Hold Repair"


@Step.factory.register()
class Routing(Innovus):
    id = "Innovus.Routing"
    name = "Routing, Optimization and Stream Out"
    keys = [*Innovus.keys, "CELL_GDS", "MAP"]
    outputs = [DF.enc, DF.nl, DF.pnl, DF.def_, DF.gds]

    def run(self, state_in, **kwargs):
        views, metrics = super().run(state_in, **kwargs)
        for filename, success in [("drc.rpt", "No DRC violations were found"),
                                  ("connectivity.rpt", "Found no problems or warnings")]:
            if success not in (self.directory / filename).read_text():
                raise StepError(f"Check {self.directory / filename}")
        for fmt, extension in [(DF.nl, ".v"), (DF.pnl, ".pg.v"), (DF.def_, ".def"), (DF.gds, ".gds")]:
            views[fmt] = self.artifact(self.top + extension)
        return views, metrics


@Step.factory.register()
class RCX(Innovus):
    id = "Innovus.RCX"
    name = "Parasitic Resistance/Capacitance Extraction"
    outputs = [DF.spef]

    def run(self, state_in, **kwargs):
        self.execute(state_in)
        return {DF.spef: {"RCworst": self.artifact(self.top + ".max.spef"),
                          "RCbest": self.artifact(self.top + ".min.spef")}}, {}
