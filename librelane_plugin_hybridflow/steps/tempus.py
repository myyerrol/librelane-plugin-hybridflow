"""Post-route multi-corner timing with SPEF coverage checks."""
from pathlib import Path
import re
import shutil

from librelane.state import DesignFormat as DF
from librelane.steps import Step, StepError

from .base import SCRIPTS, TIMING, ToolStep, cadence_path
from .qor import NUMBER, required


def coverage_rows(text):
    """Return check type, total, met, violated and untested counts from Tempus."""
    return re.findall(r"^\s*([A-Za-z]+(?: \(\w+\))?)\s+(\d+)\s+(\d+) \([^)]+\)"
                      r"\s+(\d+) \([^)]+\)\s+(\d+) \([^)]+\)", text, re.M)


def timing_metrics(directory, output, corner):
    """Use all endpoints in Tempus, independent of the detailed path limit."""
    metrics = {}
    clocks = required(r"^CONSTRAINED_CLOCKS (\d+)$", output, "clock count")
    metrics["clocks"] = int(clocks[1])
    check = (directory / "check.rpt").read_text()
    required(r"^#\s+Command:\s+check_timing", check, "check_timing report")
    metrics["sdc_issues"] = int(any(line.strip() and not line.startswith("#") for line in check.splitlines()))
    annotation = (directory / "parasitics.rpt").read_text()
    total = required(r"\| total\s+\|\s+(\d+)\s+\|\s+(\d+)\s+", annotation, "SPEF coverage")
    metrics["total_nets"], metrics["annotated_nets"] = int(total[1]), int(total[2])
    if not metrics["total_nets"] or metrics["total_nets"] != metrics["annotated_nets"]:
        raise StepError(f"Incomplete SPEF annotation in {corner}")
    summary = (directory / "summary.rpt").read_text()
    for check in ("setup", "hold"):
        row = required(rf"^\s*{check.upper()}\s+WNS\s+TNS\s+FEP\s+-+\s+"
                       rf"View : ALL\s+({NUMBER})\s+({NUMBER})\s+(\d+)", summary, check)
        metrics[f"{check}_slack_ns"] = float(row[1])
        metrics[f"{check}_tns_ns"] = float(row[2])
        metrics[f"{check}_violations"] = int(row[3])
    for field in ("max_transition", "max_capacitance", "max_fanout"):
        row = required(rf"Check : {field}\s+\S+\s+\S+\s+(\d+)", summary, field)
        metrics[field] = int(row[1])
    coverage = (directory / "coverage.rpt").read_text()
    rows = coverage_rows(coverage)
    if not {"Setup", "Hold"}.issubset({row[0] for row in rows if int(row[1])}):
        raise StepError(f"Missing setup or hold analysis coverage in {corner}")
    for name, count, met, violated, untested in rows:
        if int(count) != int(met) + int(violated) + int(untested):
            raise StepError(f"Inconsistent {name} coverage in {corner}")
    metrics["checks_violated"] = sum(int(row[3]) for row in rows)
    metrics["checks_untested"] = sum(int(row[4]) for row in rows if row[0] != "PulseWidth")
    metrics["pulse_width_untested"] = sum(int(row[4]) for row in rows if row[0] == "PulseWidth")
    for report in ("unconstrained", "unconstrained_data"):
        text = (directory / f"{report}.rpt").read_text()
        count = text.count("Unconstrained Path")
        if count == 0 and "No unconstrained timing paths" not in text:
            raise StepError(f"Missing path results in {report}.rpt")
        metrics[report + "_paths"] = count
    return {f"{corner}_{key}": value for key, value in metrics.items()}


class Tempus(ToolStep):
    inputs = [DF.nl, DF.spef]
    outputs = [DF.sdf]

    def prepare_sdc(self, state_in):
        self.constraints("SIGNOFF_SDC_FILE")

    def run(self, state_in, **kwargs):
        self.prepare_sdc(state_in)
        corner = self.corner
        rc = self.rc_corner
        spef = state_in[DF.spef]
        if isinstance(spef, dict):
            if rc not in spef:
                raise StepError(f"Missing SPEF for {rc}")
            spef = spef[rc]
        executable = shutil.which("tempus") or "/opt/eda/cadence/SSV231/bin/tempus"
        output = self.tool([executable, "-no_gui", "-files", SCRIPTS / "tempus/sta.tcl"],
                           TIMING_LIB=Path(self.config["LIB"][corner][0]).absolute(),
                           SPEF=Path(spef).absolute(), NETLIST=Path(state_in[DF.nl]).absolute(),
                           CORNER=corner, PATH=cadence_path(), marker="STA_DONE")
        if "(SPEF-1124)" in output:
            raise StepError(f"Invalid capacitor node in {spef}. See {self.get_log_path()}")
        metrics = timing_metrics(self.directory, output, corner)
        sdf = dict(state_in.get(DF.sdf.id) or {})
        sdf[corner] = self.artifact(f"{self.top}.{corner}.sdf")
        return {DF.sdf: sdf}, metrics


@Step.factory.register()
class SS(Tempus):
    id = "Tempus.SS"
    name = "Post-Route STA (SS, RCworst)"
    keys = [*TIMING, "SIGNOFF_SDC_FILE"]
    rc_corner = "RCworst"
    corner = "SS"


@Step.factory.register()
class FF(Tempus):
    id = "Tempus.FF"
    name = "Post-Route STA (FF, RCbest)"
    keys = [*TIMING, "SIGNOFF_SDC_FILE"]
    rc_corner = "RCbest"
    corner = "FF"
