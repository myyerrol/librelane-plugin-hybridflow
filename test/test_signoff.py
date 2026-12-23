"""Regression tests for missing signoff evidence and silent simulator failures."""
import unittest

from librelane.steps import StepError

from librelane_plugin_hybridflow.scripts.vcs.check import check_annotation, check_simulation
from librelane_plugin_hybridflow.steps.checker import signoff_checks


class Signoff(unittest.TestCase):
    def failures(self, metrics, **options):
        config = dict(RUN_VCS=True, RUN_CTS=True, TESTBENCH_COUNT=20)
        config.update(options)
        return {key for key, _, passed in signoff_checks(metrics, config) if not passed}

    def test_missing_checks_and_gating(self):
        missing = self.failures({})
        for key in ("dc_check_design", "drc_results", "lvs_correct", "SS_setup_slack_ns",
                    "FF_max_transition", "cts_max_skew_ns", "vcs.sdf.ff__passed"):
            self.assertIn(key, missing)
        disabled = self.failures({}, RUN_VCS=False, RUN_CTS=False)
        self.assertFalse(any(key.startswith(("vcs", "cts_")) for key in disabled))
        self.assertIn("FF_annotated_nets", disabled)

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
        failures = self.failures({**failed, **passed})
        self.assertTrue(failed.keys() <= failures)
        self.assertFalse(passed.keys() & failures)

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
