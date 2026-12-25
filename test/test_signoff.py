"""Regression tests for missing signoff evidence and silent simulator failures."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from librelane.steps import StepError

from librelane_plugin_hybridflow.scripts.vcs.check import check_annotation, check_simulation
from librelane_plugin_hybridflow.steps.checker import signoff_checks
from librelane_plugin_hybridflow.steps.prime import coverage_review, parasitic_metrics, power_metrics, timing_metrics


class Signoff(unittest.TestCase):
    def failures(self, metrics, **options):
        config = dict(RUN_VCS=True, RUN_CTS=True, TESTBENCH_COUNT=20)
        config.update(options)
        return {key for key, _, passed in signoff_checks(metrics, config) if not passed}

    def test_missing_checks_and_gating(self):
        missing = self.failures({})
        for key in ("dc_check_design", "drc_results", "lvs_correct", "primetime_SS_setup_slack_ns",
                    "primetime_FF_max_transition", "cts_max_skew_ns", "vcs.sdf.ff__passed"):
            self.assertIn(key, missing)
        disabled = self.failures({}, RUN_VCS=False, RUN_CTS=False)
        self.assertFalse(any(key.startswith(("vcs", "cts_")) for key in disabled))
        self.assertIn("primetime_FF_unannotated", disabled)
        self.assertFalse(any(key.startswith(("SS_", "FF_", "correlation_")) for key in missing))
        tempus = self.failures({}, STA_TOOL="Tempus")
        self.assertIn("FF_annotated_nets", tempus)
        self.assertFalse(any(key.startswith(("primetime_", "si_", "correlation_")) for key in tempus))
        dual = self.failures({}, RUN_STA_CORRELATION=True)
        self.assertTrue({"correlation_SS_issues", "primetime_SS_max_fanout", "SS_max_fanout"} <= dual)

    def test_bad_measurements(self):
        failed = {
            "dc_unmapped_cells": 1, "SS_setup_slack_ns": float("nan"),
            "SS_max_fanout": 4, "SS_unconstrained_data_paths": 1,
            "FF_hold_tns_ns": -0.01, "FF_hold_violations": 1, "FF_annotated_nets": 99,
            "FF_checks_untested": 2, "SS_max_capacitance": None, "erc_results": False,
            "vcs.sdf.ss__passed": 19, "vcs.sdf.ff__timing_violations": 1,
        }
        passed = {"FF_total_nets": 100, "lvs_correct": True, "SS_hold_slack_ns": 0,
                  "placement_setup_slack_ns": -0.1, "vcs.gate__passed": 20}
        failures = self.failures({**failed, **passed}, RUN_STA_CORRELATION=True)
        self.assertTrue(failed.keys() <= failures)
        self.assertFalse(passed.keys() & failures)

    def test_commercial_verification_and_activity(self):
        failures = self.failures({
            "spyglass_errors": 1, "spyglass_warnings": 3,
            "formality_equivalent": False, "formality_passing_points": 0,
            "primetime_SS_setup_slack_ns": -0.001, "primetime_FF_hold_violations": 1,
            "primepower_SS_total_uw": 0, "primepower_FF_file_nets": 0,
        })
        self.assertNotIn("spyglass_warnings", failures)
        for key in ("spyglass_errors", "formality_equivalent", "formality_passing_points",
                    "primetime_SS_setup_slack_ns", "primetime_FF_hold_violations",
                    "primepower_SS_total_uw", "primepower_FF_file_nets", "primepower_SS_unannotated"):
            self.assertIn(key, failures)
        vectorless = self.failures({"primepower_FF_file_nets": 0}, RUN_VCS=False)
        self.assertNotIn("primepower_FF_file_nets", vectorless)

    def test_prime_reports(self):
        summary = ("No setup violations found.\n\nHold violations\n-------\n"
                   "WNS -0.12\nTNS -0.19\nNUM 2\n------\n")
        log = "WORST_SLACK setup 1.2\nWORST_SLACK hold -0.12\n"
        metrics = timing_metrics(summary, log)
        self.assertEqual(metrics["setup_slack_ns"], 1.2)
        self.assertEqual(metrics["setup_violations"], 0)
        self.assertEqual(metrics["hold_tns_ns"], -0.19)
        self.assertEqual(metrics["hold_violations"], 2)
        with self.assertRaises(StepError):
            timing_metrics("No setup violations found.", log)
        nets = " - Pin to pin nets | 3 | 0 | 0 | 2 | 1 |\n"
        self.assertEqual(parasitic_metrics(nets * 2), {"nets": 6, "unannotated": 2})
        with self.assertRaises(StepError):
            parasitic_metrics(nets)
        power = (" -unit uW\nNet Switching Power = 1.1e+01\nCell Internal Power = 2.0\n"
                 "Cell Leakage Power = 0.01\nTotal Power = 13.01\n")
        activity = " Nets 40(80.0%) 10(20.0%) 50\n"
        self.assertEqual(power_metrics(power, activity)["file_nets"], 40)
        with self.assertRaises(StepError):
            power_metrics(power.replace("uW", "mW"), activity)

    def test_prime_pulse_waivers_and_unconstrained_paths(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "untested.rpt").write_text(
                "u/RN(low) - - min_pulse_width untested no_clock\n"
                "u/CK(high) - - min_pulse_width untested no_clock\n"
                "v/RN(low) - - min_pulse_width untested no_paths\n"
            )
            (directory / "unconstrained.rpt").write_text(
                "Class Startpoint -> Endpoint Delay Edge\n"
                "clock clk -> u/CK max rise\nclock clk -> u/CK min fall\n"
                "reset rst -> u/RN max fall\ndata x -> u/D min rise\n"
            )
            for rule in ("max_transition", "max_capacitance", "max_fanout"):
                (directory / f"{rule}.rpt").write_text("Report : constraint\n")
            metrics = {"pulse_width_untested": 3}
            waivers = {"SS:u/RN": "Reviewed reset", "SS:u/CK": "Clock", "SS:v/RN": "Other reason"}
            coverage_review(directory, "SS", waivers, metrics)
            self.assertEqual(metrics["pulse_width_pending"], 2)
            self.assertEqual(metrics["unconstrained_paths"], 3)
            self.assertEqual(metrics["unconstrained_data_paths"], 1)
            coverage_review(directory, "FF", waivers, metrics)
            self.assertEqual(metrics["pulse_width_pending"], 3)
            metrics["pulse_width_untested"] = 4
            with self.assertRaisesRegex(StepError, "Incomplete pulse-width details"):
                coverage_review(directory, "SS", waivers, metrics)

    def test_scoreboard(self):
        good = "expected 0d, got 0d (ok )\n"
        self.assertEqual(check_simulation(good, 1, "sim.log"), 1)
        for log in ("", "expected 0d, got 0x (ok )", "expected 0d, got 0f (ok )",
                    "expected 0d, got 0d (err)", good + "Timing violation in dut"):
            with self.subTest(log=log), self.assertRaises(StepError):
                check_simulation(log, None, "sim.log")
        with self.assertRaises(StepError):
            check_simulation(good, 20, "sim.log")

    def test_annotation(self):
        compile_log = """Annotation scope: tb.dut
MTM selection: "MAXIMUM"
Total errors: 0
Total warnings: 0
SDF annotation completed
"""
        log = "Doing SDF annotation ...... Done"
        stats = """#  IOPATH = 2
#  INTERCONNECT = 3
#  TIMINGCHECK(ALL) = 1
#  IOPATH Delays = 2
#  INTERCONNECT(MIPD) = 1
#  INTERCONNECT(MSID) = 2
#  Timing Checks = 2
#  Annotated instances = 1
#  IOPATH Delays = 2
#  Timing Checks = 2
"""
        self.assertEqual(check_annotation(compile_log, log, stats, "tb.dut", "max")["timing_checks"], 2)
        for text, data, mode in [(compile_log, stats, "min"),
                                 (compile_log.replace("warnings: 0", "warnings: 1"), stats, "max"),
                                 (compile_log, stats.replace("MSID) = 2", "MSID) = 1"), "max"),
                                 (compile_log, stats.replace("Timing Checks = 2", "Timing Checks = 0"), "max")]:
            with self.assertRaises(StepError):
                check_annotation(text, log, data, "tb.dut", mode)
