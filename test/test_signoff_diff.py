"""Exercise the comparison CLI with independent, recorded signoff decisions."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from click.testing import CliRunner
from librelane.config import Config
from librelane.flows import Flow, FlowError

from librelane_plugin_hybridflow import CommercialSignoff, CommercialSignoffDiff
from librelane_plugin_hybridflow.__main__ import cli
from librelane_plugin_hybridflow.diff_report import write_diff_report
from librelane_plugin_hybridflow.steps.checker import signoff_checks


class SignoffDiff(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.sources = [self.root / "RUN_later", self.root / "RUN_earlier"]
        for source, area in zip(self.sources, (10.1, 11.3)):
            (source / "final").mkdir(parents=True)
            config = dict(DESIGN_NAME="spm", DESIGN_DIR=str(self.root), CLOCK_PERIOD=10)
            (source / "resolved.json").write_text(json.dumps(config))
            (source / "final/metrics.json").write_text(json.dumps({"design__die__area": area}))
        self.args = ["--signoff-src-a", str(self.sources[0]), "--signoff-src-b", str(self.sources[1])]
        self.runner = CliRunner(env={"PDK_ROOT": str(self.root), "PDK": "example"})

    def load_config(self, config_in, design_dir, **kwargs):
        settings = dict(config_in, DESIGN_DIR=design_dir, PDK="example", STD_CELL_LIBRARY="svt",
                        PDK_ROOT=str(self.root / "pdks"), ICS55_ROOT=str(self.root))
        return Config(settings), design_dir

    def test_requires_distinct_pair(self):
        duplicate = self.root / "another" / self.sources[0].name
        duplicate.mkdir(parents=True)
        for args in ([], self.args[:2], self.args[2:], self.args + ["--signoff-src", str(duplicate)],
                     self.args[:-1] + [str(duplicate)]):
            with self.subTest(args=args):
                result = self.runner.invoke(cli, args)
                self.assertEqual(result.exit_code, 2, result.output)
                self.assertIn("Usage:", result.output)

    def test_protects_both_sources(self):
        with patch.object(Config, "load", self.load_config):
            for source in self.sources:
                output = source / "reviews"
                result = self.runner.invoke(cli, self.args + ["--force-run-dir", str(output)])
                self.assertIn("separate", result.output)
                self.assertFalse(output.exists())

    def test_deferred_failure_and_reproducible_comparison(self):
        self.assertIs(Flow.factory.get("CommercialSignoffDiff"), CommercialSignoffDiff)
        calls = []

        def check(flow):
            source = Path(flow.config["CLASSIC_RUN"])
            calls.append(source)
            run = Path(flow.design_dir) / "runs" / f"RUN_{len(calls)}"
            flow.run_dir = str(run)
            (run / "final").mkdir(parents=True)
            (run / "02-calibre-drc").mkdir()
            failed = source.name == self.sources[0].name
            metrics = {key: 0 for key, _, _ in signoff_checks({}, {}, classic=True)}
            metrics.update(signoff_passed=not failed, drc_results=int(failed), lvs_correct=True,
                           device_lvs_correct=True, classic_gds_sha256="a" * 64)
            (run / "final/metrics.json").write_text(json.dumps(metrics))
            (run / "02-calibre-drc/drc_CAL.SUM").write_text(
                f"RULECHECK PO_D_1_min .... TOTAL Result Count = {int(failed)}\n"
            )
            if failed:
                (run / "02-calibre-drc/density_report_PO_D_1_min.log").write_text(
                    "0 0 50 60 0.125\n20 20 70 80 0.120346\n"
                )
                raise FlowError("DRC failed")

        reports = []
        with patch.object(Config, "load", self.load_config), patch.object(CommercialSignoff, "start", check):
            reviews = self.root / "reviews"
            for parent, options in [(self.root / "runs", []), (reviews, ["--force-run-dir", str(reviews)])]:
                result = self.runner.invoke(cli, self.args + options)
                self.assertEqual(result.exit_code, 2, result.output)
                self.assertIn("Layout A: DRC failed", result.output)
                archive, = parent.glob("SIGNOFF-DIFF_*")
                out = archive / "out"
                self.assertEqual(calls[-2:], [archive / "src" / src.name for src in self.sources])
                for label, source in zip(("a", "b"), self.sources):
                    side = (out / f"diff-{label}/report.md").read_text()
                    self.assertIn(f"(../../src/{source.name}/)", side)
                reports.append((out / "report.md").read_bytes())
        self.assertEqual(*reports)
        self.assertIn(b"Layout A: FAIL", reports[0])
        self.assertIn(b"Layout B: PASS", reports[0])
        self.assertIn(b"| 10.1 | 11.3 | +1.2 |", reports[0])
        self.assertIn(b"| `PO_D_1_min` | 1 | 0 | -1 |", reports[0])
        self.assertIn(b"| `PO_D_1_min` (%) | 12.0346 | N/A | N/A |", reports[0])
        self.assertNotIn(str(self.root).encode(), reports[0])

    def test_missing_evidence_is_not_zero(self):
        run = self.root / "RUN_result"
        (run / "02-calibre-drc").mkdir(parents=True)
        (run / "02-calibre-drc/drc_CAL.SUM").write_text("RULECHECK RULE_1 .... TOTAL Result Count = 1\n")
        report = write_diff_report(self.root, self.sources, [run, None]).read_text()
        self.assertIn("Layout B: INCOMPLETE", report)
        self.assertIn("| `RULE_1` | 1 | N/A | N/A |", report)
