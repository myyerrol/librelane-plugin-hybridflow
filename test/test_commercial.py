"""Check plugin discovery and step contracts without an EDA license."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from librelane import discovered_plugins
from librelane.flows import Flow, FlowException
from librelane.steps import Step
from librelane_plugin_hybridflow.flows.runs import commercial_output, run_directory, select
from librelane_plugin_hybridflow.steps.base import cadence_path
from librelane_plugin_hybridflow.steps.correlation import path_metrics
from librelane_plugin_hybridflow.steps.checker import signoff_checks
from librelane_plugin_hybridflow.steps.prime import si_metrics


class CommercialFlow(unittest.TestCase):
    def test_calibre_viewer(self):
        viewer = Flow.factory.get("OpenInCalibre")
        self.assertIs(viewer, discovered_plugins["librelane_plugin_hybridflow"].OpenInCalibre)
        self.assertEqual(viewer.Steps, [Step.factory.get("Calibre.OpenGUI")])

    def test_viewer_skips_unrelated_and_unfinished_runs(self):
        with TemporaryDirectory() as tmp:
            config = dict(PDK="ics55llulpX", STD_CELL_LIBRARY="svt", DESIGN_NAME="spm",
                          DESIGN_DIR=tmp, ICS55_ROOT="/pdk")
            root = Path(tmp) / "runs"
            root.mkdir()
            for number, tag in enumerate(("complete", "other", "running"), 1):
                run = root / tag
                run.mkdir()
                saved = dict(config, DESIGN_DIR="/other") if tag == "other" else config
                (run / "resolved.json").write_text(json.dumps(saved))
                if tag != "running":
                    (run / "final/gds").mkdir(parents=True)
                    (run / "final/gds/spm.gds").write_bytes(b"layout")
                os.utime(run, (number, number))
            self.assertEqual(select(config, None, True, None), root / "running")
            self.assertEqual(select(config, None, True, None, require_gds=True), root / "complete")

    def test_archive_and_viewer_share_the_same_output(self):
        with TemporaryDirectory() as tmp:
            config = dict(PDK="example", STD_CELL_LIBRARY="svt", DESIGN_NAME="spm",
                          DESIGN_DIR=tmp, ICS55_ROOT="/pdk", PDK_ROOT="/pdks")
            output = commercial_output(config, None, False, None)
            self.assertRegex(output.parent.name, r"^CXX_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}$")
            self.assertEqual(output.name, "out")
            (output / "final/gds").mkdir(parents=True)
            (output / "final/gds/spm.gds").write_bytes(b"layout")
            (output / "resolved.json").write_text(json.dumps(config))
            self.assertEqual(select(config, None, True, None, require_gds=True), output)
            self.assertEqual(commercial_output(config, None, False, str(output.parent)), output)
            self.assertEqual(commercial_output(config, None, True, None), output)

    def test_run_directory_selection(self):
        with TemporaryDirectory() as tmp:
            design = Path(tmp) / "design"
            design.mkdir()
            config = dict(DESIGN_DIR=str(design), PDK_ROOT="/pdks", ICS55_ROOT="/pdk")
            external = Path(tmp) / "external"
            external.mkdir()
            with run_directory(config, None, False, str(external), False) as run:
                self.assertEqual(run, external)
                self.assertEqual(select(config, None, True, str(external), require_gds=True), run)
                with self.assertRaisesRegex(FlowException, "already in use"):
                    with run_directory(config, None, False, str(external), False):
                        self.fail("Concurrent run accepted")
            self.assertFalse((design / "runs").exists())
            with run_directory(config, "trial", False, None, False) as run:
                self.assertEqual(run, design / "runs/trial")
            with run_directory(config, None, False, None, False) as run:
                self.assertEqual(run.parent, design / "runs")
                self.assertRegex(run.name, r"^RUN_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}$")
            for tag in ("../external", str(external)):
                with self.assertRaises(FlowException):
                    select(config, tag, False, None)

    def test_cadence_prefers_host_utilities_inside_nix_shell(self):
        path = "/nix/store/shell/bin:/opt/eda/bin:/nix/store/tools/bin:/usr/bin:/bin"
        with patch.dict(os.environ, PATH=path):
            self.assertEqual(
                cadence_path(),
                "/opt/eda/bin:/usr/bin:/bin:/nix/store/shell/bin:/nix/store/tools/bin",
            )
            self.assertEqual(os.environ["PATH"], path)

    def test_capture_latency_excludes_clock_period(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            for mode in ("setup", "hold"):
                (path / f"{mode}.rpt").write_text(
                    "  Startpoint: x (input port)\n  Endpoint: u (flip-flop)\n  Path Group: clk\n"
                    "  x (in) 0.04 2.04 r\n  u/D (DFF) 0.003 & 2.043 f\n"
                    "  data arrival time 2.043\n  clock clk (rise edge) 10.000 10.000\n"
                    "  clock network delay (propagated) 0.165576 10.165576\n"
                )
            metrics = path_metrics(path, "PrimeTime")
            self.assertEqual(metrics["setup_path"], "clk x -> u/D f")
            self.assertAlmostEqual(metrics["setup_capture_ns"], 0.165576)

    def test_noise_region_boundaries(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "parasitics.rpt").write_text(
                "| Coupled |\n - Pin to pin nets | 2 | 2 | 0 |\n - Pin to pin nets | 1 | 1 | 0 |\n"
            )
            for view in ("early", "late"):
                (path / f"{view}.rpt").write_text("Report : si_bottleneck\n(XTALK-019)\n")
            (path / "late.rpt").write_text(
                "Report : si_bottleneck\n -slack_lesser_than 1e+06\n Bottleneck Cost: delta_delay\n net1 0.013\n"
            )
            (path / "check_noise.rpt").write_text("  default margin 3 3\n  none 0 0\n")
            (path / "noise.rpt").write_text(
                "-all_violators\n noise_region: above_low\n pin name width height slack\n ----\n\n"
                " noise_region: below_high\n pin name width height slack\n ----\n u/D (n) 1 2 -1\n\n1\n"
            )
            data = si_metrics(path, "Starting crosstalk aware timing iteration 2.\nSI_DONE\n")
            self.assertEqual(data["noise_above_low_violations"], 0)
            self.assertEqual(data["noise_below_high_violations"], 1)
            self.assertEqual(data["coupled_nets"], 3)
            self.assertEqual(data["late_victim"], "net1")
            self.assertEqual(data["late_cost_ps"], 13)

    def test_power_budget_and_activity_boundaries(self):
        config = dict(POWER_BUDGET_UW=150, POWER_MIN_ACTIVITY_PCT=95, RUN_VCS=True,
                      RUN_CTS=True, TESTBENCH_COUNT=1)
        metrics = {"primepower_SS_total_uw": 150, "primepower_FF_total_uw": 150.01,
                   "primepower_SS_file_nets": 95, "primepower_FF_file_nets": 94,
                   "primepower_SS_activity_nets": 100, "primepower_FF_activity_nets": 100}
        decisions = {key: passed for key, _, passed in signoff_checks(metrics, config)}
        for field in ("budget_uw", "activity_pct"):
            self.assertTrue(decisions[f"primepower_SS_{field}"])
            self.assertFalse(decisions[f"primepower_FF_{field}"])

    def test_discovery(self):
        plugin = discovered_plugins["librelane_plugin_hybridflow"]
        self.assertIs(Flow.factory.get("Commercial"), plugin.Commercial)
        self.assertEqual(
            [step.id for step in plugin.Commercial.Steps],
            [
                "SpyGlass", "VCS", "DC", "Formality", "Innovus.Floorplan", "Innovus.Placement", "Innovus.CTS",
                "Innovus.Routing", "Formality.PostRoute", "Calibre.Fill", "Calibre.DRC", "Calibre.Antenna",
                "Calibre.LVS", "Calibre.XRC", "Calibre.XRC.Typical",
                "Tempus.SS", "Tempus.FF", "Tempus.SS_RCbest", "Tempus.FF_RCworst", "Tempus.TT",
                "PrimeTime.SS", "PrimeTime.FF", "PrimeTime.SS_RCbest", "PrimeTime.FF_RCworst",
                "PrimeTime.TT", "Checker.TimingCorrelation", "PrimeTime.SI.SS", "PrimeTime.SI.FF",
                "VCS.Gate", "VCS.SDF.SS", "VCS.SDF.FF",
                "PrimePower.SS", "PrimePower.FF", "Voltus.StaticPower", "Spectre.StaticRail", "Checker.Signoff",
            ],
        )

    def test_step_dependencies(self):
        available = set()
        for step in Flow.factory.get("Commercial").Steps:
            with self.subTest(step=step.id):
                self.assertIs(Step.factory.get(step.id), step)
                self.assertTrue({fmt.id for fmt in step.inputs} <= available)
                variables = {v.name for v in step.get_all_config_variables()}
                self.assertTrue(set(step.keys) <= variables)
                available.update(fmt.id for fmt in step.outputs)
