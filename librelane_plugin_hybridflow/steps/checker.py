"""Check signoff results, including missing steps in a resumed run."""
from decimal import Decimal
import math

from librelane.steps import Step, DeferredStepError

from .base import ToolStep


def signoff_checks(metrics, config, *, classic=False):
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

    if classic:
        yield check("device_lvs_correct", "true")
        yield check("device_erc_results")
        yield check("empty_cells", "nonnegative")
        for rc, corner in (("RCworst", "SS"), ("RCbest", "FF")):
            yield check(f"{rc}_nets", "count", metrics.get(f"{corner}_annotated_nets"))
    else:
        yield check("spyglass_fatals")
        yield check("spyglass_errors")
        yield check("spyglass_warnings", "nonnegative")
        if config.get("RCX_TOOL", "XRC").lower() == "xrc":
            yield check("voltus_instances", "count", metrics.get("rail_instances"))
            for field in ("voltus_total_uw", "rail_current_ua", "rail_branches", "rail_peak_branch_ua",
                          "rail_metal_limit_ua", "rail_via_limit_ua", "rail_min_voltage_v"):
                yield check(field, "positive")
            for rail in ("VDD", "VSS"):
                for field in ("max", "mean"):
                    yield check(f"rail_{rail}_{field}_mv", "nonnegative")
            for kind in ("metal", "via"):
                yield check(f"rail_{kind}_candidates")
            minimum = config.get("RAIL_MIN_VOLTAGE")
            if minimum is not None:
                voltage = metrics.get("rail_min_voltage_v")
                yield "rail_min_voltage_target_v", minimum, voltage is not None and voltage >= minimum
        yield check("formality_equivalent", "true")
        yield check("formality_passing_points", "positive")
        yield check("formality_unmatched_points")
        yield check("postroute_equivalent", "true")
        yield check("postroute_passing_points", "positive")
        yield check("postroute_unmatched_points")
        yield check("dc_check_design", "equal", 1)
        yield check("dc_unmapped_cells")
        yield check("dc_clocks", "positive")
    for key in ("drc_results", "ant_results", "erc_results"):
        yield check(key)
    yield check("lvs_correct", "true")

    # Intermediate timing is diagnostic. Closure uses the extracted design.
    stages = () if classic else ("dc", "placement", "cts", "routing")
    for stage in stages:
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

    corners = ("SS", "FF") if classic else config.get("STA_CORNERS", ("SS", "FF"))
    for corner in corners:
        if not classic:
            yield check(f"correlation_{corner}_issues")
            for field in ("sdc_issues", "constraint_violations", "checks_violated", "checks_untested"):
                yield check(f"primetime_{corner}_{field}")
            yield check(f"primetime_{corner}_checks_total", "positive")
            yield check(f"primetime_{corner}_pulse_width_untested", "equal",
                        metrics.get(f"{corner}_pulse_width_untested"))
            yield check(f"{corner}_pulse_width_pending", "nonnegative")
            yield check(f"{corner}_unconstrained_other")
            tools = ("primetime", "primepower") if corner in ("SS", "FF") else ("primetime",)
            for tool in tools:
                yield check(f"{tool}_{corner}_clocks", "positive")
                yield check(f"{tool}_{corner}_nets", "positive")
                yield check(f"{tool}_{corner}_unannotated")
            for mode in ("setup", "hold"):
                yield check(f"primetime_{corner}_{mode}_slack_ns", "nonnegative")
                yield check(f"primetime_{corner}_{mode}_tns_ns")
                yield check(f"primetime_{corner}_{mode}_violations")
            if corner in ("SS", "FF"):
                for field in ("internal", "switching", "leakage"):
                    yield check(f"primepower_{corner}_{field}_uw", "nonnegative")
                yield check(f"primepower_{corner}_total_uw", "positive")
                yield check(f"primepower_{corner}_activity_nets", "positive")
                yield check(f"primepower_{corner}_file_nets", "positive" if config["RUN_VCS"] else "zero")
                yield check(f"si_{corner}_pulse_width_untested", "equal",
                            metrics.get(f"primetime_{corner}_pulse_width_untested"))
                for field in ("iterations", "coupled_nets"):
                    yield check(f"si_{corner}_{field}", "positive")
                yield check(f"si_{corner}_nets", "equal", metrics.get(f"primetime_{corner}_nets"))
                for field in ("unannotated", "sdc_issues", "constraint_violations", "checks_violated",
                              "checks_untested", "missing_above_low", "missing_below_high",
                              "noise_above_low_violations", "noise_below_high_violations"):
                    yield check(f"si_{corner}_{field}")
                for region in ("above_low", "below_high"):
                    yield check(f"si_{corner}_default_{region}", "nonnegative")
                for mode in ("setup", "hold"):
                    yield check(f"si_{corner}_{mode}_slack_ns", "nonnegative")
                    yield check(f"si_{corner}_{mode}_tns_ns")
                    yield check(f"si_{corner}_{mode}_violations")
                total = metrics.get(f"primepower_{corner}_total_uw")
                budget = config.get("POWER_BUDGET_UW")
                if budget is not None:
                    yield f"primepower_{corner}_budget_uw", budget, total is not None and total <= budget
                nets = metrics.get(f"primepower_{corner}_activity_nets")
                annotated = metrics.get(f"primepower_{corner}_file_nets")
                floor = config.get("POWER_MIN_ACTIVITY_PCT") or 0
                pct = None
                if isinstance(nets, (int, Decimal)) and nets > 0 and isinstance(annotated, (int, Decimal)):
                    pct = 100 * Decimal(annotated) / Decimal(nets)
                yield f"primepower_{corner}_activity_pct", pct, pct is not None and floor <= pct <= 100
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

    if not classic and config["RUN_VCS"]:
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
    name = "Check Lint, Equivalence, Implementation, Timing, Simulation and Power"
    inputs = []
    outputs = []
    keys = ["RUN_VCS", "RUN_CTS", "TESTBENCH_COUNT", "RCX_TOOL", "RAIL_MIN_VOLTAGE",
            "POWER_BUDGET_UW", "POWER_MIN_ACTIVITY_PCT"]

    def write_report(self, checks, *, overall=False):
        failures = []
        path = self.directory / "signoff.rpt"
        with path.open("w") as report:
            for key, value, passed in checks:
                diagnostic = key.startswith(("placement_", "cts_", "routing_")) or key.endswith(
                    ("_unconstrained_paths", "_pulse_width_untested", "_device_fallbacks")
                )
                status = "INFO" if diagnostic or key == "empty_cells" else "PASS"
                if key.endswith(("_pulse_width_pending", "_default_above_low", "_default_below_high")) and value:
                    status = "REVIEW"
                if not passed:
                    status = "FAIL"
                    failures.append(key)
                report.write(f"{status} {key} = {value if value is not None else 'missing'}\n")
            if overall:
                report.write("Overall " + ("FAIL" if failures else "PASS") + "\n")
        return failures

    def run(self, state_in, **kwargs):
        failures = self.write_report(signoff_checks(state_in.metrics, self.config))
        pending = any(state_in.metrics.get(f"{corner}_pulse_width_pending") for corner in self.config["STA_CORNERS"])
        defaults = any(state_in.metrics.get(f"si_{corner}_default_{region}")
                       for corner in ("SS", "FF") for region in ("above_low", "below_high"))
        status = "REVIEW" if pending or defaults else "PASS"
        if failures:
            status = "FAIL"
        with (self.directory / "signoff.rpt").open("a") as report:
            report.write(f"Overall {status}\n")
        # Persist the verdict before Commercial raises on a failed decision.
        return {}, {"signoff_passed": status == "PASS", "signoff_status": status,
                    "signoff_failure_count": len(failures)}


@Step.factory.register()
class ClassicReport(Signoff):
    id = "Misc.ClassicSignoffReport"
    name = "Report Classic Physical Verification and Extracted Timing"
    keys = []

    def run(self, state_in, **kwargs):
        checks = signoff_checks(state_in.metrics, self.config, classic=True)
        failures = self.write_report(checks, overall=True)
        return {}, {"signoff_passed": not failures, "signoff_failure_count": len(failures)}


@Step.factory.register()
class ClassicSignoff(ToolStep):
    id = "Checker.ClassicSignoff"
    name = "Enforce Classic Signoff Results"
    inputs = []
    outputs = []

    def run(self, state_in, **kwargs):
        # A deferred error drops the raising step's metrics. Keep the verdict in the report step.
        checks = signoff_checks(state_in.metrics, self.config, classic=True)
        failures = [key for key, _, passed in checks if not passed]
        if failures or state_in.metrics.get("signoff_passed") is not True:
            reason = ", ".join(failures) or "missing or stale verdict"
            raise DeferredStepError(
                f"Classic signoff failed ({reason}). See *-misc-classicsignoffreport/signoff.rpt."
            )
        return {}, {}
