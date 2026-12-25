"""Commercial RTL-to-GDS implementation for ICsprout55."""
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from librelane.common import Path as File
from librelane.flows import Flow, FlowException, SequentialFlow
from librelane.scripts.odbpy.ioplace_parser import parse
from librelane.state import DesignFormat, State

from ..scripts.calibre.open_gds import final_gds
from ..steps import calibre, checker, dc, innovus, prime, rail, rcx, tempus, vcs, verification, voltus
from ..steps.variables import STEP_VARIABLES
from .runs import matches, run_directory, select

RCX_TOOL = STEP_VARIABLES["RCX_TOOL"]


@Flow.factory.register()
class Commercial(SequentialFlow):
    """Implement and verify a design with commercial RTL-to-GDS tools."""

    name = "Commercial"
    Steps = [
        verification.SpyGlass, vcs.VCS, dc.DC, verification.Formality,
        innovus.Floorplan, innovus.Placement, innovus.CTS, innovus.Routing, verification.PostRoute,
        calibre.Fill, calibre.DRC, calibre.Antenna, calibre.LVS, rcx.XRC,
        tempus.SS, tempus.FF, prime.TimingSS, prime.TimingFF,
        vcs.Gate, vcs.SS, vcs.FF, prime.PowerSS, prime.PowerFF, voltus.StaticPower, rail.StaticRail, checker.Signoff,
    ]
    config_vars = [
        RCX_TOOL,
        STEP_VARIABLES["RUN_VCS"],
        STEP_VARIABLES["ICS55_ROOT"],
        STEP_VARIABLES["RUN_CTS"],
    ]
    gating_config_vars = {"VCS*": ["RUN_VCS"], "Innovus.CTS": ["RUN_CTS"]}

    def __init__(self, config, **kwargs):
        super().__init__(config, **kwargs)
        cfg = self.config
        engine = cfg.get("RCX_TOOL", RCX_TOOL.default).lower()
        if engine == "innovus":
            # Innovus extracts from the routed checkpoint before dummy fill.
            self.Steps.remove(rcx.XRC)
            self.Steps.remove(voltus.StaticPower)
            self.Steps.remove(rail.StaticRail)
            self.Steps.insert(self.Steps.index(innovus.Routing) + 1, innovus.RCX)
        elif engine != "xrc":
            raise ValueError("RCX_TOOL must be XRC or Innovus.")
        top = cfg["DESIGN_NAME"]
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", top):
            raise ValueError("Invalid top module identifier.")
        if cfg["CLOCK_PERIOD"] <= 0:
            raise ValueError("CLOCK_PERIOD must be positive.")
        if cfg["DIE_AREA"] and any(cfg["DIE_AREA"][:2]):
            raise ValueError("The ICsprout55 die origin must be (0, 0).")
        if not cfg["DIE_AREA"] and (cfg["CORE_AREA"] or cfg["FP_SIZING"] == "absolute"):
            raise ValueError("Absolute sizing and CORE_AREA require DIE_AREA.")
        if cfg["FP_CORE_UTIL"] is not None and not 0 < cfg["FP_CORE_UTIL"] <= 100:
            raise ValueError("FP_CORE_UTIL must be in (0, 100].")
        if cfg["IO_PIN_ORDER_CFG"]:
            parse(Path(cfg["IO_PIN_ORDER_CFG"]).read_text())

        tb = cfg["TESTBENCH"]
        candidate = Path(self.design_dir) / "verify" / f"{top}_tb.v"
        if tb is None and candidate.is_file():
            tb = File(str(candidate.resolve()))
        count = cfg["TESTBENCH_COUNT"]
        if tb and count is None and vcs.is_spm_bench(tb):
            count = 20
        self.config = cfg.copy(
            TESTBENCH=tb, TESTBENCH_COUNT=count,
            RUN_VCS=cfg["RUN_VCS"] and tb is not None,
            RUN_CTS=cfg["RUN_CTS"] and bool(cfg["CLOCK_PORT"] or cfg["PNR_SDC_FILE"]),
            SIGNOFF_SDC_FILE=cfg["SIGNOFF_SDC_FILE"] or cfg["PNR_SDC_FILE"],
        )

    def start(self, with_initial_state=None, tag=None, last_run=False, _force_run_dir=None,
              *, overwrite=False, **kwargs):
        with run_directory(self.config, tag, last_run, _force_run_dir, overwrite) as directory:
            return super().start(with_initial_state=with_initial_state, tag=directory.name,
                                 _force_run_dir=_force_run_dir, **kwargs)


@Flow.factory.register()
class OpenInCalibre(SequentialFlow):
    """View an existing Commercial layout with ICsprout55 layer properties."""

    name = "Opening in Calibre DESIGNrev"
    Steps = [calibre.OpenGUI]
    config_vars = Commercial.config_vars + [
        var for step in Commercial.Steps for var in step.config_vars
    ]

    def start(self, with_initial_state=None, tag=None, last_run=False, _force_run_dir=None,
              *, overwrite=False, **kwargs):
        if overwrite:
            raise FlowException("OpenInCalibre is read-only. Remove --overwrite.")
        if with_initial_state is None:
            directory = select(self.config, tag, last_run or tag is None,
                               _force_run_dir, require_gds=True)
            if directory.is_symlink() or not matches(directory, self.config):
                raise FlowException(f"Expected a matching Commercial run at {directory}.")
            try:
                layout = final_gds(directory)
            except ValueError as exc:
                raise FlowException(str(exc)) from exc
            with_initial_state = State({DesignFormat.gds: File(str(layout))})

        # Keep viewer logs and layer properties out of the selected run.
        with TemporaryDirectory(prefix=".calibre-view-") as work:
            return super().start(with_initial_state=with_initial_state, tag="Calibre.OpenGUI",
                                 _force_run_dir=str(Path(work) / "viewer"), **kwargs)
