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
