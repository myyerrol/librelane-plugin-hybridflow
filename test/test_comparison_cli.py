"""Validate the plugin options on LibreLane's actual Click command."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from click.testing import CliRunner
from librelane.__main__ import cli
from librelane.config import Config
from librelane.flows import FlowError
from librelane_plugin_hybridflow import CommercialSignoff, CommercialVsClassicSignoff
from librelane_plugin_hybridflow.implementation_report import write_comparison


class ComparisonCLI(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.runs = [root / name for name in ("RUN_A", "RUN_B")]
        for source in self.runs:
            source.mkdir()
            (source / "resolved.json").write_text(json.dumps({"DESIGN_NAME": "test"}))
        self.runner = CliRunner()
        self.args = ["--manual-pdk", "--pdk-root", tmp.name, "--pdk", "test"]

    def test_signoff_inputs(self):
        a, b = map(str, self.runs)
        base = self.args + ["--flow", "CommercialVsClassicSignoff"]
        one = ["--ccs-src", a]
        pair = ["--ccs-src-a", a, "--ccs-src-b", b]
        with patch("librelane.__main__.run") as run:
            for args in [[], one, ["--ccs-typ", "single", *pair],
                         ["--ccs-typ", "double", *one], ["--ccs-typ", "double", *pair, *one],
                         ["--ccs-typ", "single", *one, str(self.runs[0] / "resolved.json")],
                         ["--ccs-typ", "double", *pair[:-1], a]]:
                result = self.runner.invoke(cli, base + args)
                self.assertEqual(result.exit_code, 2, result.output)
            run.assert_not_called()

            def check_config(ctx, config_files, **kwargs):
                self.values = json.loads(Path(config_files[0]).read_text())

            run.side_effect = check_config
            for mode, args in [("single", one), ("double", pair)]:
                result = self.runner.invoke(cli, base + ["--ccs-typ", mode, *args])
                self.assertEqual(result.exit_code, 0, result.output)
                self.assertEqual(self.values["CLASSIC_RUN_A"], a)
                self.assertEqual(self.values.get("CLASSIC_RUN_B"), b if mode == "double" else None)

    def test_complete_both_reports_after_failed_decision(self):
        root = self.runs[0].parent
        config = Config(dict(DESIGN_DIR=str(root), DESIGN_NAME="test", PDK="test", STD_CELL_LIBRARY="svt",
                             PDK_ROOT=str(root / "pdks"), ICS55_ROOT=str(root / "data"),
                             CLASSIC_RUN_A=str(self.runs[0]), CLASSIC_RUN_B=str(self.runs[1])))
        flow = CommercialVsClassicSignoff(config)
        visited = []

        def load(config_in, design_dir, **kwargs):
            self.assertTrue(Path(design_dir).is_dir())
            return Config(dict(config, **config_in, DESIGN_DIR=design_dir)), design_dir

        def check(child, _force_run_dir):
            visited.append(Path(child.config["CLASSIC_RUN"]))
            final = Path(_force_run_dir) / "final"
            final.mkdir()
            (final / "metrics.json").write_text('{"signoff_passed": false}')
            raise FlowError("DRC failed")

        with patch.object(Config, "load", load), patch.object(CommercialSignoff, "start", check):
            with self.assertRaisesRegex(FlowError, "DRC failed"):
                flow.start(_force_run_dir=root)
        self.assertEqual(visited, self.runs)
        archive = Path(flow.run_dir)
        self.assertTrue(archive.name.startswith("CCS_"))
        self.assertIn("Layout A: FAIL · Layout B: FAIL", (archive / "report.md").read_text())
        for side in ("out-a", "out-b"):
            self.assertTrue((archive / side / "report.md").is_file())

    def test_full_comparison_requires_one_source_kind(self):
        config = self.runs[0].parent / "config.yml"
        config.write_text("DESIGN_NAME: test")
        src = ["--cca-src", str(self.runs[0])]
        both = ["--cca-typ", "run-both"]
        archived = ["--cca-typ", "run-cxx"]
        base = self.args + ["--flow", "CommercialVsClassicAll"]
        with patch("librelane.__main__.run") as run:
            for args in [src, both, archived, [*both, *src], [*both, *src, str(config)],
                         [*archived, str(config)], [*archived, *src, str(config)],
                         [*both, str(config), str(config)]]:
                result = self.runner.invoke(cli, base + args)
                self.assertEqual(result.exit_code, 2, result.output)
            run.assert_not_called()
            for args in [[*both, str(config)], [*archived, *src]]:
                result = self.runner.invoke(cli, base + args, env={"PROJECT": str(config.parent)})
                self.assertEqual(result.exit_code, 0, result.output)
                self.assertEqual(run.call_args.kwargs["config_files"], (str(config),))
            self.assertIn(f"CCA_SRC={self.runs[0]}", run.call_args.kwargs["config_override_strings"])

    def test_implementation_report_distinguishes_partial_and_inherited_results(self):
        source, donor = self.runs
        (source / "final").mkdir()
        (source / "final/metrics.json").write_text('{"design__die__area": 100}')
        root = source.parent / "CCA_test"
        output = root / "out"
        output.mkdir(parents=True)
        report = root / "report.md"
        write_comparison(root, source, output, ["Commercial: stopped"], archived=True)
        self.assertIn("INCOMPLETE", report.read_text())

        config = dict(DESIGN_NAME="test", STA_CORNERS=["SS", "FF"], STA_TOOL="PrimeTime",
                      RUN_STA_CORRELATION=False, RUN_VCS=False)
        (output / "resolved.json").write_text(json.dumps(config))
        (donor / "config.json").write_text('{"meta": {"step": "PrimeTime.SS"}}')
        (donor / "state_out.json").write_text('{"metrics": {}}')
        (output / "01-primetime-ss").symlink_to(donor)
        checker = output / "02-checker-signoff"
        checker.mkdir()
        (checker / "config.json").write_text('{"meta": {"step": "Checker.Signoff"}}')
        (checker / "signoff.rpt").write_text("REVIEW pulse_width = 1\nOverall REVIEW\n")
        metrics = dict(floorplan_die_area_um2=90, signoff_status="REVIEW")
        (checker / "state_out.json").write_text(json.dumps(dict(metrics=metrics)))
        (output / "final").mkdir()
        (output / "final/metrics.json").write_text(json.dumps(metrics))
        write_comparison(root, source, output, [], archived=True)
        first = report.read_text()
        self.assertIn("using linked checkpoints · Commercial verdict REVIEW", first)
        self.assertIn("Inherited commercial evidence** — PrimeTime.SS", first)
        self.assertIn("| Die area (µm²) | 100 | 90 | -10 |", first)
        write_comparison(root, source, output, [], archived=True)
        self.assertEqual(report.read_text(), first)
