"""Side-by-side Classic and Commercial implementations of a single design."""
import os
from pathlib import Path
from typing import Optional

from librelane.common import Path as File
from librelane.config import Variable
from librelane.flows import Flow, FlowError, FlowException
from librelane.flows.classic import Classic
from librelane.logging import info

from ..implementation_report import write_comparison
from .commercial import Commercial
from .runs import new_archive
from .signoff_archive import classic_metadata


def classic_process(config):
    """Prefer an explicit open PDK root, then the local adapter's companion."""
    variant = os.environ.get("CLASSIC_PDK", "ics55llulpA")
    if parent := os.environ.get("CLASSIC_PDK_ROOT"):
        root = Path(parent).resolve()
    else:
        root = Path(config["PDK_ROOT"])
        if not (root / variant).is_dir():
            candidates = list(Path(config["ICS55_ROOT"]).glob(f"*/*/{variant}/libs.tech/librelane"))
            if len(candidates) != 1:
                raise ValueError("Set CLASSIC_PDK_ROOT to the directory containing the open PDK.")
            root = candidates[0].parents[2]
    if not (root / variant / "libs.tech/librelane").is_dir():
        raise ValueError(f"Missing Classic adapter at {root / variant}.")
    return dict(pdk=variant, pdk_root=str(root), scl=os.getenv("CLASSIC_SCL"))


@Flow.factory.register()
class CommercialVsClassicAll(Commercial):
    """Implement the commercial side and compare it with fresh or archived Classic data."""

    name = "Commercial vs Classic implementation"
    config_vars = [
        *Commercial.config_vars,
        Variable("CCA_SRC", Optional[File], "Existing Classic implementation for run-cxx."),
    ]

    def __init__(self, config, **kwargs):
        super().__init__(config, **kwargs)
        self.source = None
        self.classic = None
        if self.config["CCA_SRC"]:
            overrides = kwargs.get("config_override_strings") or ()
            if not any(item.startswith("CCA_SRC=") for item in overrides):
                raise ValueError("Use --cca-typ run-cxx and --cca-src instead of CCA_SRC in project files.")
            self.source = Path(self.config["CCA_SRC"]).resolve()
            metadata = classic_metadata(self.source)
            for key in ("DESIGN_NAME", "CLOCK_PERIOD", "CLOCK_PORT"):
                if key in metadata and metadata[key] != self.config[key]:
                    raise ValueError(f"Archived {key} differs from the selected project.")
            if not (self.source / "final/metrics.json").is_file():
                raise ValueError("The Classic run requires final/metrics.json.")
        else:
            self.classic = Classic(
                config, design_dir=self.design_dir, **classic_process(self.config),
                config_override_strings=kwargs.get("config_override_strings"),
            )
            if self.classic.config["DESIGN_NAME"] != self.config["DESIGN_NAME"]:
                raise ValueError("The two PDK configurations select different top modules.")

    def start(self, with_initial_state=None, tag=None, last_run=False, _force_run_dir=None,
              *, overwrite=False, **kwargs):
        if (with_initial_state is not None or tag or last_run or overwrite
                or any(kwargs.get(k) for k in ("frm", "to", "skip", "reproducible"))):
            raise FlowException("CommercialVsClassicAll requires complete implementations in a new archive.")
        protected = [self.source] if self.source else [Path(self.classic.config["PDK_ROOT"])]
        root = new_archive(self.config, "CCA", _force_run_dir, protected)
        info(f"CommercialVsClassicAll archive: {root}")
        info("AI agents: read HybridFlow AGENTS.md and write report_ai.md beside report.md.")
        classic = self.source or root / "out-a"
        commercial = root / ("out" if self.source else "out-b")
        failures = []
        if self.classic:
            try:
                self.classic.start(_force_run_dir=str(classic))
            except (FlowError, FlowException) as exc:
                failures.append(f"Classic: {exc}")
        try:
            state = super().start(output=commercial)
        except (FlowError, FlowException) as exc:
            failures.append(f"Commercial: {exc}")
        finally:
            write_comparison(root, classic, commercial, failures, archived=bool(self.source))
            info(f"Implementation comparison: {root / 'report.md'}")
        if failures:
            raise FlowError("\n".join(failures))
        return state
