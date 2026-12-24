"""Commercial signoff checks on an existing Classic layout."""
from pathlib import Path

from librelane.flows import Flow, FlowException, SequentialFlow
from librelane.logging import info

from ..report import write_report
from ..steps import calibre, checker, signoff
from ..steps.variables import STEP_VARIABLES
from .runs import run_directory


@Flow.factory.register()
class CommercialSignoff(SequentialFlow):
    """Check Classic output without running implementation or changing the layout."""

    name = "Commercial Signoff"
    report_path: Path | None = None
    Steps = [
        signoff.ImportClassic, calibre.DRC, calibre.Antenna, calibre.LVS,
        signoff.DeviceLVS, signoff.SignoffXRC,
        signoff.ClassicSS, signoff.ClassicFF,
        checker.ClassicReport, checker.ClassicSignoff,
    ]
    config_vars = [STEP_VARIABLES["ICS55_ROOT"]]

    def start(self, with_initial_state=None, tag=None, last_run=False, _force_run_dir=None,
              *, overwrite=False, **kwargs):
        if with_initial_state is not None:
            raise FlowException("Select the Classic run with CLASSIC_RUN.")
        with run_directory(self.config, tag, last_run, _force_run_dir, overwrite) as directory:
            try:
                return super().start(tag=directory.name, _force_run_dir=_force_run_dir, **kwargs)
            finally:
                # Deferred signoff violations still leave complete measurements.
                if self.run_dir and Path(self.run_dir).resolve() == directory.resolve():
                    report = write_report(
                        Path(self.config["CLASSIC_RUN"]), directory,
                        report=self.report_path or directory / "report.md",
                    )
                    info(f"Commercial signoff report: {report}")
