"""Commercial RTL-to-GDS implementation for ICsprout55."""
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from librelane.common import Path as File
from librelane.flows import Flow, FlowError, FlowException, SequentialFlow
from librelane.logging import info
from librelane.scripts.odbpy.ioplace_parser import parse
from librelane.state import DesignFormat, State

from ..scripts.calibre.open_gds import final_gds
from ..steps import calibre, checker, correlation, dc, innovus, prime, rail, rcx, tempus, vcs, verification, voltus
from ..steps.variables import STEP_VARIABLES, timing_engines
from ..commercial_report import write_commercial_report
from .runs import check_output_directory, commercial_output, matches, run_directory, select


@Flow.factory.register()
class Commercial(SequentialFlow):
    """Implement and verify a design with commercial RTL-to-GDS tools."""

    name = "Commercial"
    Steps = [
        verification.SpyGlass, vcs.VCS, dc.DC, verification.Formality,
        innovus.Floorplan, innovus.Placement, innovus.CTS, innovus.Routing, verification.PostRoute,
        calibre.Fill, calibre.DRC, calibre.Antenna, calibre.LVS, rcx.XRC,
        rcx.Typical, tempus.SS, tempus.FF, tempus.SlowBest, tempus.FastWorst, tempus.Typical,
        prime.TimingSS, prime.TimingFF, prime.SlowBest, prime.FastWorst, prime.Typical,
        correlation.TimingCorrelation, prime.SignalSS, prime.SignalFF,
        vcs.Gate, vcs.SS, vcs.FF, prime.PowerSS, prime.PowerFF,
        voltus.StaticPower, rail.StaticRail, checker.Signoff,
    ]
    config_vars = [
        STEP_VARIABLES["RCX_TOOL"],
        STEP_VARIABLES["STA_TOOL"],
        STEP_VARIABLES["RUN_STA_CORRELATION"],
        STEP_VARIABLES["RUN_VCS"],
        STEP_VARIABLES["ICS55_ROOT"],
        STEP_VARIABLES["RUN_CTS"],
        STEP_VARIABLES["FP_DEFAULT_UTIL"],
    ]
    gating_config_vars = {"VCS*": ["RUN_VCS"], "Innovus.CTS": ["RUN_CTS"]}

    def __init__(self, config, **kwargs):
        super().__init__(config, **kwargs)
        cfg = self.config
        if cfg["FP_CORE_UTIL"] is None and not cfg["DIE_AREA"]:
            cfg = cfg.copy(FP_CORE_UTIL=cfg["FP_DEFAULT_UTIL"])
        if cfg.get("RCX_TOOL", "XRC").lower() != "xrc":
            raise ValueError("Commercial requires Calibre xRC. Remove RCX_TOOL or set it to XRC.")
        primary = {"primetime": "PrimeTime", "tempus": "Tempus"}.get(cfg.get("STA_TOOL", "PrimeTime").lower())
        if primary is None:
            raise ValueError("STA_TOOL must be PrimeTime or Tempus.")
        cfg = cfg.copy(RCX_TOOL="XRC", STA_TOOL=primary, RUN_STA_CORRELATION=cfg.get("RUN_STA_CORRELATION", False))
        enabled = timing_engines(cfg)
        corners = list(cfg["STA_CORNERS"])
        available = {step.corner for step in self.Steps if issubclass(step, tempus.Tempus)}
        if not {"SS", "FF"} <= set(corners) <= available or len(corners) != len(set(corners)):
            raise ValueError(f"STA_CORNERS requires SS and FF and supports {sorted(available)}.")
        if not cfg["RUN_STA_CORRELATION"]:
            self.Steps.remove(correlation.TimingCorrelation)
        if "TT" not in corners:
            self.Steps.remove(rcx.Typical)
        elif "PrimeTime" in enabled and not cfg["TT_DB"]:
            raise ValueError("TT timing requires TT_DB.")
        self.Steps = [step for step in self.Steps
                      if not issubclass(step, (tempus.Tempus, prime.PrimeTime))
                      or (step.corner in corners and step.id.split(".")[0] in enabled)]
        budget = cfg["POWER_BUDGET_UW"]
        if budget is not None and budget <= 0:
            raise ValueError("POWER_BUDGET_UW must be positive.")
        if not 0 <= (cfg["POWER_MIN_ACTIVITY_PCT"] or 0) <= 100:
            raise ValueError("POWER_MIN_ACTIVITY_PCT must be between 0 and 100.")
        limit = cfg["STA_CORRELATION_LIMIT_PS"]
        if limit is not None and not cfg["RUN_STA_CORRELATION"]:
            raise ValueError("STA_CORRELATION_LIMIT_PS requires RUN_STA_CORRELATION=true.")
        if limit is not None and limit < 0:
            raise ValueError("STA_CORRELATION_LIMIT_PS must be nonnegative.")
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
        margins = cfg["FP_CORE_MARGINS"]
        if len(margins) != 4 or min(margins) < 0:
            raise ValueError("FP_CORE_MARGINS requires four nonnegative distances.")
        if not cfg["DIE_AREA"] and (not cfg["FP_CORE_UTIL"] or cfg["FP_ASPECT_RATIO"] <= 0):
            raise ValueError("Relative sizing requires a positive utilization and aspect ratio.")
        if cfg["DIE_AREA"]:
            _, _, width, height = cfg["DIE_AREA"]
            left, bottom, right, top_edge = margins
            core = cfg["CORE_AREA"] or (left, bottom, width - right, height - top_edge)
            if not (0 <= core[0] < core[2] <= width and 0 <= core[1] < core[3] <= height):
                raise ValueError("Core bounds must fit inside DIE_AREA.")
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
              *, overwrite=False, output=None, **kwargs):
        standalone = output is None
        if standalone:
            info("AI agents: read HybridFlow AGENTS.md before analysis and write report_ai.md beside report.md.")
            output = commercial_output(self.config, tag, last_run, _force_run_dir)
        check_output_directory(self.config, output)
        output.mkdir(parents=True, exist_ok=True)
        report = (output.parent if output.name in ("out", "out-b") else output) / "report.md"
        info(f"Commercial output: {output}")
        with run_directory(self.config, None, False, str(output), overwrite) as directory:
            before = set(directory.glob("[0-9]*-*"))
            state = None
            try:
                state = super().start(with_initial_state=with_initial_state, tag=directory.name,
                                      _force_run_dir=str(directory), **kwargs)
            finally:
                created = set(directory.glob("[0-9]*-*")) - before
                if standalone and created and (directory / "resolved.json").is_file():
                    write_commercial_report(directory, completed=state is not None, report=report)
                    info(f"Commercial report: {report}")
            if any(path.name.endswith("-checker-signoff") for path in created):
                if state.metrics.get("signoff_status") == "FAIL":
                    count = state.metrics["signoff_failure_count"]
                    raise FlowError(f"Failed signoff checks: {count}. See {report}")
            return state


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
