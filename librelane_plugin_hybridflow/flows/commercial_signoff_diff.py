"""Compare two independent CommercialSignoff runs in a single archive."""
from datetime import datetime
from pathlib import Path

from librelane.common import Path as File
from librelane.config import Variable
from librelane.flows import Flow, FlowError, FlowException
from librelane.logging import info
from librelane.state import State

from ..diff_report import write_diff_report
from .commercial_signoff import CommercialSignoff
from .signoff_archive import archive, check_snapshot, classic_config, classic_metadata


@Flow.factory.register()
class CommercialSignoffDiff(Flow):
    """Run both layouts through the same commercial adapter, preserving each SDC."""

    name = "Commercial Signoff Diff"
    Steps = []
    config_vars = [
        *CommercialSignoff.config_vars,
        Variable("CLASSIC_RUN_A", File, "First read-only Classic run."),
        Variable("CLASSIC_RUN_B", File, "Second read-only Classic run."),
    ]

    def start(self, with_initial_state=None, tag=None, last_run=False, _force_run_dir=None,
              *, overwrite=False, started=None, **kwargs):
        if (with_initial_state is not None or tag or last_run or overwrite
                or any(kwargs.get(k) for k in ("frm", "to", "skip", "reproducible"))):
            raise FlowException("CommercialSignoffDiff requires two complete checks in a fresh archive.")
        started = started or datetime.now()
        sources = [Path(self.config[f"CLASSIC_RUN_{label}"]).resolve() for label in ("A", "B")]
        if sources[0].name == sources[1].name:
            raise FlowException("The two Classic run directory names must be different.")
        for source in sources:
            classic_metadata(source)
        parent = Path(_force_run_dir) if _force_run_dir else Path(self.design_dir) / "runs"
        root = archive(sources, parent.resolve(), self.config, started)
        self.run_dir = str(root / "out")
        self.step_objects = []
        snapshots = [root / "src" / source.name for source in sources]
        state, self.step_objects = self.run(State(), snapshots=snapshots)
        return state

    def run(self, initial_state, *, snapshots):
        output = Path(self.run_dir)
        failures = []
        runs = []
        steps = []
        for label, snapshot in zip(("a", "b"), snapshots):
            side = output / f"diff-{label}"
            side.mkdir()
            values = classic_config(classic_metadata(snapshot))
            values["CLASSIC_RUN"] = str(snapshot)
            flow = CommercialSignoff(
                values,
                design_dir=str(side), pdk=self.config["PDK"],
                pdk_root=self.config["PDK_ROOT"], scl=self.config["STD_CELL_LIBRARY"],
            )
            try:
                check_snapshot(flow, snapshot, side)
            except FlowError as exc:
                # A failed signoff still produces valid measurements for comparison.
                failures.append(f"Layout {label.upper()}: {exc}")
            runs.append(Path(flow.run_dir) if flow.run_dir else None)
            steps.extend(flow.step_objects or [])

        report = write_diff_report(output, snapshots, runs)
        info(f"Layout comparison: {report}")
        if failures:
            raise FlowError("\n".join(failures))
        return State(metrics={"signoff_passed": True}), steps
