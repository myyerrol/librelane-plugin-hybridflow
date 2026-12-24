"""Read-only Classic import, diagnosis and signoff gates."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from librelane.flows import Flow, FlowException
from librelane.steps import DeferredStepError, Step, StepError

from librelane_plugin_hybridflow.flows.runs import matches, run_directory
from librelane_plugin_hybridflow.steps.checker import ClassicSignoff as Gate, signoff_checks
from librelane_plugin_hybridflow.steps.signoff import SignoffXRC, classic_sdc, device_cdl


class ClassicSignoff(unittest.TestCase):
    def test_steps(self):
        steps = Flow.factory.get("CommercialSignoff").Steps
        self.assertEqual([step.id for step in steps], [
            "Classic.Import", "Calibre.DRC", "Calibre.Antenna", "Calibre.LVS",
            "Calibre.DeviceLVS", "Calibre.SignoffXRC", "Tempus.ClassicSS",
            "Tempus.ClassicFF", "Misc.ClassicSignoffReport", "Checker.ClassicSignoff",
        ])
        available = set()
        for step in steps:
            self.assertIs(Step.factory.get(step.id), step)
            self.assertTrue(set(step.inputs) <= available)
            available.update(step.outputs)

    def test_input_isolation(self):
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "classic"
            source.mkdir()
            alias = Path(tmp) / "alias"
            alias.symlink_to(source)
            config = dict(CLASSIC_RUN=str(source), DESIGN_DIR=str(source), PDK_ROOT="/pdks",
                          PDK="test", ICS55_ROOT="/pdk", STD_CELL_LIBRARY="svt", DESIGN_NAME="spm")
            for target in (None, source, alias, Path(tmp)):
                with self.assertRaisesRegex(FlowException, "separate"):
                    with run_directory(config, None, False, target, True):
                        self.fail("Accepted input/output overlap")
            self.assertEqual(list(source.iterdir()), [])
            saved = Path(tmp) / "saved"
            saved.mkdir()
            (saved / "resolved.json").write_text(json.dumps(config))
            self.assertTrue(matches(saved, config))
            self.assertFalse(matches(saved, dict(config, CLASSIC_RUN="/another/run")))
            self.assertFalse(matches(saved, dict(config, CLASSIC_RUN=None)))

    def test_empty_supply_only_cells(self):
        library = """.SUBCKT FILL1_9TSVT VDD VSS VNW VPW
.ENDS
.SUBCKT TAPX1_9TSVT VDD VSS VNW VPW
.ENDS
.SUBCKT FILL2_9TSVT VDD VSS VNW VPW
M1 VDD VSS VSS VSS NMOS
.ENDS
.SUBCKT FILLCAP4_9TSVT VDD VSS VNW VPW
.ENDS
"""
        pins = "$PINS VDD=VDD VSS=VSS VPW=VSS VNW=VDD"
        remove = ["X1 FILL1_9TSVT " + pins, "X2 TAPX1_9TSVT\n+ " + pins]
        keep = ["X3 FILL2_9TSVT " + pins, "X4 FILLCAP4_9TSVT " + pins,
                "X5 FILL1_9TSVT " + pins.replace("VPW=VSS", "VPW=VDD"),
                "X6 TAPX1_9TSVT " + pins + " A=data", ".ENDS\n"]
        original = "\n".join(remove + keep)
        result, excluded = device_cdl(original, library)
        self.assertEqual(excluded, remove)
        self.assertEqual(result, "\n".join(keep))

    def test_declarative_sdc(self):
        clock = "create_clock -name clk -period 10.0000 [get_ports {clk}]\n"
        data = "set_input_delay 2.0000 -clock [get_clocks {clk}] -add_delay [get_ports {a[0]}]\n"
        self.assertEqual(classic_sdc("# OpenSTA\ncurrent_design spm\n" + clock + data, "spm"),
                         clock + data)
        for line in ("current_design other", "source extra.tcl", "set_load 1 [exec id]",
                     "set_clock_uncertainty 0.1 clk; exit", "set_max_fanout $n [current_design]"):
            with self.assertRaises(StepError):
                classic_sdc(clock + line, "spm")

    def test_signoff_requires_raw_lvs_and_extraction(self):
        for metrics in ({}, {"device_lvs_correct": False}):
            with self.assertRaises(StepError):
                SignoffXRC.run(SimpleNamespace(), SimpleNamespace(metrics=metrics))
        metrics = dict(lvs_correct=False, device_lvs_correct=True, RCbest_nets=42, FF_annotated_nets=41)
        failures = {k for k, _, passed in signoff_checks(metrics, {}, classic=True) if not passed}
        self.assertTrue({"lvs_correct", "RCworst_nets", "RCbest_nets", "SS_clocks",
                         "drc_results", "ant_results", "erc_results"} <= failures)
        self.assertNotIn("device_lvs_correct", failures)
        self.assertFalse(any(k.startswith(("vcs", "dc_", "cts_", "routing_")) for k in failures))

    def test_gate_rechecks_resumed_metrics(self):
        metrics = {key: 0 for key, _, _ in signoff_checks({}, {}, classic=True)}
        metrics.update(lvs_correct=True, device_lvs_correct=True, signoff_passed=True,
                       RCbest_nets=10, RCworst_nets=10)
        for corner in ("SS", "FF"):
            metrics[corner + "_clocks"] = 1
            metrics[corner + "_annotated_nets"] = metrics[corner + "_total_nets"] = 10
        gate = SimpleNamespace(config={})
        state = SimpleNamespace(metrics=metrics)
        self.assertEqual(Gate.run(gate, state), ({}, {}))
        metrics["lvs_correct"] = False
        with self.assertRaisesRegex(DeferredStepError, "lvs_correct"):
            Gate.run(gate, state)
