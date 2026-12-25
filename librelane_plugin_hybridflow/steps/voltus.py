"""Block-level Voltus static rail and DC electromigration screening."""
import math
from pathlib import Path
import re
import shutil

from librelane.state import DesignFormat as DF
from librelane.steps import Step, StepError

from .base import SCRIPTS, TIMING, ToolStep, cadence_path
from .qor import NUMBER, required


@Step.factory.register()
class StaticPower(ToolStep):
    id = "Voltus.StaticPower"
    name = "Voltus Instance Power for Static Rail Analysis"
    inputs = [DF.def_, DF.nl, DF.spef, DF.vcd.mkOptional()]
    outputs = [DF.rail_power]
    keys = [*TIMING, "SIGNOFF_SDC_FILE", "CELL_LEFS", "TESTBENCH_TOP",
            "SDF_INSTANCE", "RUN_VCS"]

    def run(self, state_in, **kwargs):
        self.constraints("SIGNOFF_SDC_FILE")
        activity = state_in.get(DF.vcd.id) or {}
        bench = self.config["TESTBENCH_TOP"] or self.top + "_tb"
        scope = (bench + "." + self.config["SDF_INSTANCE"]).replace(".", "/")
        spef = self.spef_path(state_in, "RCworst")
        executable = shutil.which("voltus") or "/opt/eda/cadence/SSV231/bin/voltus"
        self.tool([executable, "-no_gui", "-files", SCRIPTS / "voltus.tcl"],
                  TECH_LEF=Path(self.config["TECH_LEFS"]["*"]).absolute(),
                  NETLIST=Path(state_in[DF.nl]).absolute(), DEF_FILE=Path(state_in[DF.def_]).absolute(),
                  TIMING_LIB=Path(self.config["LIB"]["SS"][0]).absolute(), SPEF=spef,
                  ACTIVITY=activity["SS"] if self.config["RUN_VCS"] else "", SCOPE=scope,
                  PATH=cadence_path(), marker="POWER_DONE")
        power = self.artifact("instances.rpt")
        loads = instance_currents(Path(power).read_text())
        return {DF.rail_power: power}, {"voltus_instances": len(loads), "voltus_total_uw": sum(loads.values()) * 1.08}


def instance_currents(report):
    required(r"Power Units = 1uW", report, "Voltus power units")
    required(r"Rail:\s+VDD\s+Voltage:\s+1\.08\s", report, "SS supply voltage")
    count = int(required(r"Total instances in design:\s+(\d+)", report, "instance count")[1])
    total = float(required(rf"^Total Power:\s+({NUMBER})", report, "total power")[1])
    table = required(r"^Instance\s+Max Toggles([\s\S]+?)^Total\s", report, "instance table")[1]
    loads = {}
    table = re.sub(r"^(\S+)\n[ \t]+(?=[\d.])", r"\1 ", table, flags=re.M)
    for line in table.splitlines():
        fields = line.split()
        if len(fields) == 9 and re.fullmatch(NUMBER, fields[6]):
            loads[fields[0]] = float(fields[6]) / 1.08
    if len(loads) != count or total <= 0 or min(loads.values(), default=-1) < 0:
        raise StepError("Incomplete Voltus power distribution")
    if not math.isclose(sum(loads.values()) * 1.08, total, rel_tol=0.002):
        raise StepError("Voltus instance power does not match the design total")
    return loads
