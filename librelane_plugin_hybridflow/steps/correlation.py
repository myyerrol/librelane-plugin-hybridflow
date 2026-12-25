"""Cross-check extracted Tempus and PrimeTime results in the same timing view."""
from decimal import Decimal
import re

from librelane.steps import Step, StepError

from .base import ToolStep
from .qor import NUMBER, required


def path_metrics(directory, tool):
    metrics = {}
    for mode in ("setup", "hold"):
        report = (directory / f"{mode}.rpt").read_text()
        if tool == "Tempus":
            first = report.split("Path 2:", 1)[0]
            start = required(r"^Beginpoint:\s+(\S+)", first, "Tempus startpoint")[1]
            end = required(r"^Endpoint:\s+(\S+)\s+\(([\^v])\)", first, "Tempus endpoint")
            endpoint = end[1]
            edge = "r" if end[2] == "^" else "f"
            group = required(r"^Path Groups:\s+\{([^}]+)", first, "Tempus path group")[1]
            capture = re.search(rf"Other End Arrival Time\s+({NUMBER})", first)
        else:
            first = required(r"^\s*Startpoint:\s+([\s\S]+?)(?:\n\s*Startpoint:|\Z)",
                             report, "PrimeTime critical path")[1]
            start = first.split()[0]
            group = required(r"^\s*Path Group:\s+(\S+)", first, "PrimeTime path group")[1]
            data = first.split("data arrival time", 1)[0]
            points = re.findall(rf"^\s*(\S+)\s+\([^)]+\)\s+{NUMBER}\s+&?\s*{NUMBER}\s+([rf])\s*$",
                                data, re.M)
            if not points:
                raise StepError(f"Missing PrimeTime {mode} path points")
            endpoint, edge = points[-1]
            for pin, _ in points:
                if pin.startswith(start + "/") and not pin.endswith("/CK"):
                    start = pin
                    break
            capture = re.search(rf"clock network delay \(propagated\)\s+({NUMBER})\s+{NUMBER}",
                                first.split("data arrival time", 1)[-1])
        metrics[f"{mode}_path"] = f"{group} {start} -> {endpoint} {edge}"
        if capture:
            metrics[f"{mode}_capture_ns"] = float(capture[1])
    return metrics


@Step.factory.register()
class TimingCorrelation(ToolStep):
    id = "Checker.TimingCorrelation"
    name = "Correlate Tempus and PrimeTime"
    inputs = []
    outputs = []
    keys = ["STA_CORRELATION_LIMIT_PS"]

    def run(self, state_in, **kwargs):
        metrics = state_in.metrics
        result = {}
        limit = self.config["STA_CORRELATION_LIMIT_PS"]
        with (self.directory / "correlation.tsv").open("w") as report:
            report.write("Corner\tCheck\tTempus\tPrimeTime\tPT minus Tempus\tStatus\n")
            for corner in self.config["STA_CORNERS"]:
                prefix = f"correlation_{corner}_"
                issues = 0

                def values(field, pt_field=None):
                    return metrics.get(f"{corner}_{field}"), metrics.get(f"primetime_{corner}_{pt_field or field}")

                for field, pt_field in (("clocks", "clocks"), ("annotated_nets", "nets"),
                                        ("checks_violated", "checks_violated"), ("checks_untested", "checks_untested"),
                                        ("pulse_width_untested", "pulse_width_untested"),
                                        ("setup_violations", "setup_violations"), ("hold_violations", "hold_violations")):
                    left, right = values(field, pt_field)
                    if left is None or right is None:
                        raise StepError(f"Missing {corner} {field} for timing correlation")
                    issues += int(left != right)
                    report.write(f"{corner}\t{field}\t{left}\t{right}\t{right-left}\t"
                                 f"{'MATCH' if left == right else 'MISMATCH'}\n")
                for mode in ("setup", "hold"):
                    paths = values(f"{mode}_path")
                    if None in paths:
                        raise StepError(f"Missing {corner} {mode} path identity")
                    same = paths[0] == paths[1]
                    result[prefix + mode + "_matched"] = same
                    label = "MATCH" if same else "DIFFERENT_PATHS"
                    report.write(f"{corner}\t{mode}_path\t{paths[0]}\t{paths[1]}\t-\t{label}\n")
                    for field in ("slack", "tns", "capture"):
                        left, right = values(f"{mode}_{field}_ns")
                        if None in (left, right):
                            if field == "capture":
                                continue
                            raise StepError(f"Missing {corner} {mode} {field}")
                        delta = (Decimal(str(right)) - Decimal(str(left))) * 1000
                        result[prefix + mode + "_" + field + "_delta_ps"] = delta
                        status = "SUMMARY" if field == "tns" else label
                        if same and field == "slack" and limit is not None and abs(delta) > limit:
                            issues += 1
                            status = "LIMIT_EXCEEDED"
                        report.write(f"{corner}\t{mode}_{field}_ps\t{Decimal(str(left))*1000}\t"
                                     f"{Decimal(str(right))*1000}\t{delta}\t{status}\n")
                result[prefix + "issues"] = issues
        return {}, result
