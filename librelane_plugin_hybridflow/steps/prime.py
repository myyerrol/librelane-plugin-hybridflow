"""Extracted timing and average power with Synopsys PrimeTime and PrimePower."""
from pathlib import Path
import re

from librelane.state import DesignFormat as DF
from librelane.steps import Step, StepError

from . import tempus
from .base import SCRIPTS, TIMING, ToolStep, cadence_path
from .correlation import path_metrics
from .qor import NUMBER, required


def parasitic_metrics(report):
    """Count signal nets with both drivers and loads, including boundary nets."""
    rows = re.findall(r"^\s*-\s+Pin to pin nets\s*\|((?:[ \t]*\d+[ \t]*\|){5,6})[ \t]*$", report, re.M)
    if len(rows) != 2:
        raise StepError("Expected internal and boundary net counts in the parasitic report")
    total = unannotated = 0
    for row in rows:
        count, *categories = map(int, row.replace("|", " ").split())
        if count != sum(categories):
            raise StepError("Inconsistent Prime parasitic annotation counts")
        total += count
        unannotated += categories[-1]
    return {"nets": total, "unannotated": unannotated}


def timing_metrics(summary, log):
    metrics = {}
    for mode in ("setup", "hold"):
        slack = required(rf"^WORST_SLACK {mode} ({NUMBER})$", log, f"{mode} slack")
        metrics[f"{mode}_slack_ns"] = float(slack[1])
        if f"No {mode} violations found." in summary:
            metrics[f"{mode}_tns_ns"] = 0.0
            metrics[f"{mode}_violations"] = 0
        else:
            section = required(rf"^\s*{mode.title()} violations\s*\n((?:[^\n]+\n)+)",
                               summary, f"PrimeTime {mode} summary")[1]
            metrics[f"{mode}_tns_ns"] = float(required(rf"^\s*TNS\s+({NUMBER})", section, "TNS")[1])
            metrics[f"{mode}_violations"] = int(required(r"^\s*NUM\s+(\d+)", section, "violations")[1])
    return metrics


def prime_coverage(directory):
    report = (directory / "coverage.rpt").read_text()
    rows = re.findall(r"^\s*(\w+|All Checks)\s+(\d+)\s+(\d+) \([^)]+\)\s+"
                      r"(\d+) \([^)]+\)\s+(\d+) \([^)]+\)", report, re.M)
    counts = {row[0]: tuple(map(int, row[1:])) for row in rows}
    if not all(counts.get(name, (0,))[0] for name in ("setup", "hold", "All Checks")):
        raise StepError("Missing PrimeTime coverage")
    total = counts.pop("All Checks")
    if tuple(map(sum, zip(*counts.values()))) != total:
        raise StepError("Inconsistent PrimeTime coverage totals")
    metrics = {}
    for name, values in counts.items():
        if values[0] != sum(values[1:]):
            raise StepError(f"Inconsistent PrimeTime {name} coverage")
        for label, value in zip(("total", "met", "violated", "untested"), values):
            metrics[f"coverage_{name}_{label}"] = value
    metrics["checks_total"], metrics["checks_met"], metrics["checks_violated"], untested = total
    metrics["pulse_width_untested"] = counts.get("min_pulse_width", (0,))[-1]
    metrics["checks_untested"] = untested - metrics["pulse_width_untested"]
    check = (directory / "check.rpt").read_text()
    metrics["sdc_issues"] = int("check_timing succeeded." not in check or "Warning:" in check)
    constraints = (directory / "constraints.rpt").read_text()
    required(r"^Report\s*:\s*constraint", constraints, "PrimeTime constraint report")
    metrics["constraint_violations"] = constraints.count("(VIOLATED)")
    return metrics


def power_metrics(power, activity):
    required(r"^\s*-unit\s+uW\s*$", power, "PrimePower unit")
    metrics = {}
    for key, label in [("switching", "Net Switching"), ("internal", "Cell Internal"),
                       ("leakage", "Cell Leakage"), ("total", "Total")]:
        row = required(rf"^\s*{label} Power\s*=\s*({NUMBER})", power, label)
        metrics[key + "_uw"] = float(row[1])
    nets = required(r"^\s*Nets\s+(\d+)\s*\(.*\)\s+(\d+)\s*$", activity, "switching activity")
    metrics["file_nets"] = int(nets[1])
    metrics["activity_nets"] = int(nets[2])
    return metrics


class Prime(ToolStep):
    inputs = [DF.nl, DF.spef]
    outputs = []
    keys = [*TIMING, "SIGNOFF_SDC_FILE"]

    def analyze(self, state, script, marker, **variables):
        self.constraints("SIGNOFF_SDC_FILE")
        library = self.corner.split("_")[0]
        log = self.tool(["pt_shell", "-f", SCRIPTS / "prime" / script],
                        TIMING_DB=Path(self.config[library + "_DB"]).absolute(),
                        NETLIST=Path(state[DF.nl]).absolute(), SPEF=self.spef_path(state, self.rc_corner),
                        PATH=cadence_path(), marker=marker, **variables)
        metrics = parasitic_metrics((self.directory / "parasitics.rpt").read_text())
        metrics["clocks"] = int(required(r"^CONSTRAINED_CLOCKS (\d+)$", log, "clock count")[1])
        return log, metrics


class PrimeTime(Prime):
    def run(self, state_in, **kwargs):
        log, metrics = self.analyze(state_in, "timing.tcl", "PRIMETIME_DONE")
        for name in ("setup", "hold", "coverage", "clocks", "constraints", "check"):
            self.artifact(name + ".rpt")
        metrics.update(prime_coverage(self.directory))
        metrics.update(path_metrics(self.directory, "PrimeTime"))
        metrics.update(timing_metrics((self.directory / "summary.rpt").read_text(), log))
        return {}, {f"primetime_{self.corner}_{key}": value for key, value in metrics.items()}


class PrimePower(Prime):
    inputs = [*Prime.inputs, DF.vcd.mkOptional()]
    keys = [*Prime.keys, "TESTBENCH_TOP", "SDF_INSTANCE", "RUN_VCS"]

    def run(self, state_in, **kwargs):
        bench = self.config["TESTBENCH_TOP"] or self.top + "_tb"
        scope = (bench + "." + self.config["SDF_INSTANCE"]).replace(".", "/")
        vcd = ""
        if self.config["RUN_VCS"]:
            activity = state_in.get(DF.vcd.id) or {}
            if not activity.get(self.corner):
                raise StepError(f"Missing VCS SDF simulation activity for {self.corner}")
            vcd = Path(activity[self.corner]).absolute()
        _, metrics = self.analyze(state_in, "power.tcl", "PRIMEPOWER_DONE",
                                  ACTIVITY_VCD=vcd, DUT_SCOPE=scope)
        self.artifact("hierarchy.rpt")
        metrics.update(power_metrics((self.directory / "power.rpt").read_text(),
                                     (self.directory / "activity.rpt").read_text()))
        return {}, {f"primepower_{self.corner}_{key}": value for key, value in metrics.items()}


@Step.factory.register()
class TimingSS(PrimeTime):
    id = "PrimeTime.SS"
    name = "PrimeTime Post-Route STA (SS, RCworst)"
    corner = "SS"
    rc_corner = tempus.SS.rc_corner
    keys = [*PrimeTime.keys, "SS_DB"]


@Step.factory.register()
class TimingFF(PrimeTime):
    id = "PrimeTime.FF"
    name = "PrimeTime Post-Route STA (FF, RCbest)"
    corner = "FF"
    rc_corner = tempus.FF.rc_corner
    keys = [*PrimeTime.keys, "FF_DB"]


@Step.factory.register()
class SlowBest(TimingSS):
    id = "PrimeTime.SS_RCbest"
    name = "PrimeTime Post-Route STA (SS, RCbest)"
    corner = tempus.SlowBest.corner
    rc_corner = tempus.SlowBest.rc_corner


@Step.factory.register()
class FastWorst(TimingFF):
    id = "PrimeTime.FF_RCworst"
    name = "PrimeTime Post-Route STA (FF, RCworst)"
    corner = tempus.FastWorst.corner
    rc_corner = tempus.FastWorst.rc_corner


@Step.factory.register()
class Typical(PrimeTime):
    id = "PrimeTime.TT"
    name = "PrimeTime Post-Route STA (TT, TYP)"
    corner = tempus.Typical.corner
    rc_corner = tempus.Typical.rc_corner
    keys = [*PrimeTime.keys, "TT_DB"]


@Step.factory.register()
class PowerSS(PrimePower):
    id = "PrimePower.SS"
    name = "PrimePower Average Power (SS, RCworst)"
    corner = "SS"
    rc_corner = tempus.SS.rc_corner
    keys = [*PrimePower.keys, "SS_DB"]


@Step.factory.register()
class PowerFF(PrimePower):
    id = "PrimePower.FF"
    name = "PrimePower Average Power (FF, RCbest)"
    corner = "FF"
    rc_corner = tempus.FF.rc_corner
    keys = [*PrimePower.keys, "FF_DB"]
