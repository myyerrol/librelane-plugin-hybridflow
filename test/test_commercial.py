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
from librelane_plugin_hybridflow.flows.runs import run_directory, select
from librelane_plugin_hybridflow.steps.base import cadence_path
from librelane_plugin_hybridflow.steps.correlation import path_metrics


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
                "PrimeTime.TT", "Checker.TimingCorrelation", "VCS.Gate", "VCS.SDF.SS", "VCS.SDF.FF",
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
