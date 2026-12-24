"""Commercial signoff checks on an existing Classic layout."""
from librelane.flows import Flow, FlowException, SequentialFlow

from ..steps import calibre, checker, signoff
from ..steps.variables import STEP_VARIABLES
from .runs import run_directory


@Flow.factory.register()
class CommercialSignoff(SequentialFlow):
    """Check Classic output without running implementation or changing the layout."""

    name = "Commercial Signoff"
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
            return super().start(tag=directory.name, _force_run_dir=_force_run_dir, **kwargs)
