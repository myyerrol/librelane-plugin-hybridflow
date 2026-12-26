"""Commercial verification of one or two existing Classic implementations."""
from pathlib import Path
from typing import Optional

from librelane.common import Path as File
from librelane.config import Variable
from librelane.flows import Flow, FlowError, FlowException
from librelane.logging import info
from librelane.state import State

from ..diff_report import write_diff_report
from ..report import write_report
from .commercial_signoff import CommercialSignoff
from .runs import new_archive
from .signoff_archive import classic_config, classic_metadata


@Flow.factory.register()
class CommercialVsClassicSignoff(Flow):
    """Check the original GDS, powered netlist and constraints for each side."""

    Steps = []
    config_vars = [
        *CommercialSignoff.config_vars,
        Variable("CLASSIC_RUN_A", File, "First read-only Classic run."),
        Variable("CLASSIC_RUN_B", Optional[File], "Second read-only Classic run.", default=None),
    ]

    def start(self, with_initial_state=None, tag=None, last_run=False, _force_run_dir=None,
              *, overwrite=False, **kwargs):
        if (with_initial_state is not None or tag or last_run or overwrite
                or any(kwargs.get(k) for k in ("frm", "to", "skip", "reproducible"))):
            raise FlowException("CommercialVsClassicSignoff requires complete checks in a new archive.")
        sources = [Path(self.config[key]).resolve() for key in ("CLASSIC_RUN_A", "CLASSIC_RUN_B")
                   if self.config[key]]
        if len(set(sources)) != len(sources):
            raise FlowException("Select distinct Classic runs.")
        root = new_archive(self.config, "CCS", _force_run_dir, sources)
        info(f"CommercialVsClassicSignoff archive: {root}")
        info("AI agents: read HybridFlow AGENTS.md and write report_ai.md beside report.md.")
        self.run_dir = str(root)
        self.step_objects = []
        return self.run(State(), sources=sources)[0]

    def run(self, initial_state, *, sources):
        root = Path(self.run_dir)
        outputs = [root / "out"] if len(sources) == 1 else [root / "out-a", root / "out-b"]
        failures = []
        states = []
        for source, output in zip(sources, outputs):
            values = classic_config(classic_metadata(source))
            values["CLASSIC_RUN"] = str(source)
            output.mkdir()
            flow = CommercialSignoff(
                values, design_dir=str(output), pdk=self.config["PDK"],
                pdk_root=self.config["PDK_ROOT"], scl=self.config["STD_CELL_LIBRARY"],
            )
            flow.report_path = root / "report.md" if len(sources) == 1 else output / "report.md"
            try:
                states.append(flow.start(_force_run_dir=str(output)))
            except (FlowError, FlowException) as exc:
                failures.append(f"{output.name}: {exc}")
                if not flow.report_path.exists():
                    write_report(source, output, report=flow.report_path)
            self.step_objects.extend(flow.step_objects or [])

        if len(outputs) == 2:
            report = write_diff_report(root, sources, outputs, direct=True)
            info(f"Layout comparison: {report}")
        if failures:
            raise FlowError("\n".join(failures))
        state = states[0] if len(states) == 1 else State(metrics={"signoff_passed": True})
        return state, self.step_objects
