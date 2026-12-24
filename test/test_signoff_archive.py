"""Verify signoff archive isolation, naming, and stable reports."""
from datetime import datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from click.testing import CliRunner
from librelane.flows import FlowException

from librelane_plugin_hybridflow.__main__ import cli
from librelane_plugin_hybridflow.flows.signoff_archive import archive
from librelane_plugin_hybridflow.report import write_report


class SignoffArchive(unittest.TestCase):
    def test_archive_start_time_and_isolation(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "RUN_2026-12-22_12-42-46"
            source.mkdir()
            (source / "source.sdc").write_text("# Archived constraints\n")
            config = dict(CLASSIC_RUN=str(source), PDK_ROOT=str(root / "pdks"), ICS55_ROOT=str(root))
            start = datetime(2026, 12, 24, 1, 2, 3)
            with self.assertRaisesRegex(FlowException, "separate"):
                archive([source], source / "runs", config, start)
            self.assertFalse((source / "runs").exists())
            with self.assertRaisesRegex(FlowException, "outside"):
                archive([source], root / "ics55-pdk", config, start)
            result = archive([source], root / "run-output", config, start)
            snapshot = result / "src" / source.name
            output = result / "out"
            self.assertEqual(output.parent.name, "SIGNOFF_2026-12-24_01-02-03")
            self.assertEqual(snapshot.name, source.name)
            self.assertEqual(snapshot.parent.parent, output.parent)
            self.assertEqual((source / "source.sdc").read_bytes(), (snapshot / "source.sdc").read_bytes())
            with patch("librelane_plugin_hybridflow.flows.signoff_archive.datetime") as clock, \
                    patch("librelane_plugin_hybridflow.flows.signoff_archive.time.sleep"):
                clock.now.return_value = start.replace(second=4)
                second = archive([source], root / "run-output", config, start)
            self.assertEqual(second.name, "SIGNOFF_2026-12-24_01-02-04")
            self.assertTrue(output.is_dir())

    def test_plugin_cli_forwards_parent_and_pdk(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "RUN_2026-12-22_12-42-46"
            source.mkdir()
            output = root / "reviews"
            with patch("librelane_plugin_hybridflow.__main__.run_signoff") as run:
                result = CliRunner().invoke(cli, [
                    "--signoff-src", str(source), "--force-run-dir", str(output),
                    "--manual-pdk", "--pdk-root", tmp, "--pdk", "example", "--scl", "svt",
                ])
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertEqual(run.call_args.args, (source, None, output))
            self.assertEqual(run.call_args.kwargs["pdk"], "example")
            self.assertEqual(run.call_args.kwargs["scl"], "svt")

    def test_report_is_stable_and_uses_measured_verdict(self):
        corner = dict(annotated_nets=42, total_nets=42, setup_slack_ns=1.5, hold_slack_ns=0.1,
                      setup_violations=0, hold_violations=0, max_transition=0, max_capacitance=0,
                      max_fanout=0, unconstrained_data_paths=0, pulse_width_untested=1)
        commercial = dict(signoff_passed=False, drc_results=1, ant_results=0, lvs_correct=False,
                          erc_results=0, device_lvs_correct=True, empty_cells=3, classic_gds_sha256="a" * 64)
        commercial.update({f"{c}_{k}": v for c in ("SS", "FF") for k, v in corner.items()})
        with TemporaryDirectory() as tmp:
            reports = []
            for index in range(2):
                root = Path(tmp) / f"SIGNOFF_2026-12-24_01-02-0{index}"
                source = root / "src/RUN_2026-12-22_12-42-46"
                run = root / f"out/runs/RUN_2026-12-24_01-02-1{index}"
                for path in (source / "final", run / "final", run / "02-calibre-drc"):
                    path.mkdir(parents=True)
                (source / "resolved.json").write_text(json.dumps(dict(DESIGN_NAME="spm")))
                (source / "final/metrics.json").write_text(json.dumps(dict(timing__setup__ws=2.0)))
                incomplete = write_report(source, run).read_text()
                self.assertIn("Commercial verdict: INCOMPLETE", incomplete)
                (run / "final/metrics.json").write_text(json.dumps(commercial))
                (run / "02-calibre-drc/drc_CAL.SUM").write_text(
                    "RULECHECK PO_D_1_min .... TOTAL Result Count = 1 (1)\n"
                )
                report = write_report(source, run)
                self.assertEqual(report, root / "out/report.md")
                reports.append(report.read_bytes())
            self.assertEqual(*reports)
            self.assertIn(b"Commercial verdict: FAIL", reports[0])
            self.assertIn(b"Calibre FAIL", reports[0])
            self.assertIn(b"PO_D_1_min", reports[0])
            self.assertNotIn(b"SIGNOFF_", reports[0])
