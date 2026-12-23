"""Check signoff results, including missing steps in a resumed run."""
from decimal import Decimal
import math

from librelane.steps import Step, DeferredStepError

from .base import ToolStep


def signoff_checks(metrics, config):
    """Yield the evidence and verdict for each required measurement."""
    rules = {
        "zero": lambda value: value == 0,
        "positive": lambda value: value > 0,
        "nonnegative": lambda value: value >= 0,
        "finite": lambda value: True,
    }

    def check(key, rule="zero", expected=None):
        value = metrics.get(key)
        if rule == "true":
            passed = value is True
        elif (isinstance(value, bool) or not isinstance(value, (int, float, Decimal))
              or not math.isfinite(value)):
            passed = False
        elif rule == "count":
            passed = value > 0 and value == int(value) and value == expected
        elif rule == "equal":
            passed = value == expected
        else:
            passed = rules[rule](value)
        return key, value, passed

    yield check("dc_check_design", "equal", 1)
    yield check("dc_unmapped_cells")
    yield check("dc_clocks", "positive")
    for key in ("drc_results", "ant_results", "erc_results"):
        yield check(key)
    yield check("lvs_correct", "true")

    # Intermediate timing is diagnostic. Closure uses the extracted design.
    for stage in ("dc", "placement", "cts", "routing"):
        if stage == "cts":
            if not config["RUN_CTS"]:
                continue
            yield check("cts_max_skew_ns", "nonnegative")
            yield check("cts_max_latency_ns", "nonnegative")
        for key in ("cells", "area_um2"):
            yield check(f"{stage}_{key}", "positive")
        yield check(f"{stage}_power_uw", "nonnegative")
        for key in ("max_transition", "max_capacitance"):
            yield check(f"{stage}_{key}", "nonnegative")
        if stage == "dc":
            yield check("dc_violating_nets", "nonnegative")
        else:
            yield check(f"{stage}_max_fanout", "nonnegative")
            yield check(f"{stage}_density_pct", "positive")
        for mode in ("setup", "hold"):
            if stage == "placement" and mode == "hold":
                continue
            for field in ("slack_ns", "tns_ns"):
                yield check(f"{stage}_{mode}_{field}", "finite")
            yield check(f"{stage}_{mode}_violations", "nonnegative")
            if stage != "dc":
                yield check(f"{stage}_{mode}_paths", "positive")

    for corner in ("SS", "FF"):
        yield check(f"{corner}_clocks", "positive")
        yield check(f"{corner}_total_nets", "positive")
        yield check(f"{corner}_annotated_nets", "equal", metrics.get(f"{corner}_total_nets"))
        for key in ("unconstrained_paths", "pulse_width_untested"):
            yield check(f"{corner}_{key}", "nonnegative")
        for key in ("sdc_issues", "max_transition", "max_capacitance", "max_fanout",
                    "unconstrained_data_paths", "checks_violated", "checks_untested"):
            yield check(f"{corner}_{key}")
        for mode in ("setup", "hold"):
            yield check(f"{corner}_{mode}_slack_ns", "nonnegative")
            yield check(f"{corner}_{mode}_tns_ns")
            yield check(f"{corner}_{mode}_violations")

    if config["RUN_VCS"]:
        expected = config["TESTBENCH_COUNT"]
        if expected is None:
            expected = metrics.get("vcs__passed")
        for name in ("vcs", "vcs.gate", "vcs.sdf.ss", "vcs.sdf.ff"):
            yield check(name + "__passed", "count", expected)
        for name in ("vcs.sdf.ss", "vcs.sdf.ff"):
            yield check(name + "__timing_violations")
            yield check(name + "__device_fallbacks", "nonnegative")
            for field in ("instances", "iopath", "interconnect", "timing_checks"):
                yield check(name + "__" + field, "positive")


@Step.factory.register()
class Signoff(ToolStep):
    id = "Checker.Signoff"
    name = "Check Synthesis, Physical Verification, Timing and Simulation"
    inputs = []
    outputs = []
    keys = ["RUN_VCS", "RUN_CTS", "TESTBENCH_COUNT"]

    def run(self, state_in, **kwargs):
        failures = []
        path = self.directory / "signoff.rpt"
        with path.open("w") as report:
            for key, value, passed in signoff_checks(state_in.metrics, self.config):
                diagnostic = key.startswith(("placement_", "cts_", "routing_")) or key.endswith(
                    ("_unconstrained_paths", "_pulse_width_untested", "_device_fallbacks")
                )
                status = "INFO" if diagnostic else "PASS"
                if not passed:
                    status = "FAIL"
                    failures.append(key)
                report.write(f"{status} {key} = {value if value is not None else 'missing'}\n")
        if failures:
            summary = ", ".join(failures[:6])
            raise DeferredStepError(f"{len(failures)} failed signoff checks including {summary}. See {path}")
        return {}, {"signoff_passed": True}
