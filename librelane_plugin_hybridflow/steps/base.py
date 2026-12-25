"""Common process, artifact, and constraint handling for commercial tools."""
import os
from pathlib import Path
import re

from librelane.common import Path as File, TclUtils, get_tpe
from librelane.state import DesignFormat as DF
from librelane.steps import Step, StepError

from .variables import STEP_VARIABLES

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
TIMING = [
    "CLOCK_PORT", "CLOCK_PERIOD", "SYNTH_DRIVING_CELL", "SYNTH_CLK_DRIVING_CELL",
    "MAX_TRANSITION_CONSTRAINT", "MAX_CAPACITANCE_CONSTRAINT", "MAX_FANOUT_CONSTRAINT",
    "CLOCK_UNCERTAINTY_CONSTRAINT", "CLOCK_TRANSITION_CONSTRAINT", "IO_DELAY_CONSTRAINT",
    "OUTPUT_CAP_LOAD", "TIME_DERATING_CONSTRAINT",
]


def cadence_path():
    """Let Cadence use host utilities with its host glibc search path."""
    paths = os.get_exec_path()
    # Nix coreutils (including whoami in rdaInit.tcl) need a newer glibc.
    # Keep Nix-only tools available after the native executable directories.
    return os.pathsep.join(sorted(paths, key=lambda path: path.startswith("/nix/store/")))


class ToolStep(Step):
    keys = []

    def __init_subclass__(cls):
        super().__init_subclass__()
        cls.config_vars = [STEP_VARIABLES[key] for key in cls.keys if key in STEP_VARIABLES]

    @property
    def directory(self):
        return Path(self.step_dir).absolute()

    @property
    def top(self):
        return self.config["DESIGN_NAME"]

    def tool(self, args, *, log=None, marker=None, cwd=None, **variables):
        env = os.environ.copy()
        env["JOBS"] = str(get_tpe()._max_workers)
        for key in ["DESIGN_NAME", *self.keys]:
            value = self.config[key]
            if value is None:
                env.pop(key, None)
            elif isinstance(value, File):
                env[key] = os.path.abspath(value)
            elif isinstance(value, (tuple, list)):
                env[key] = TclUtils.join(str(Path(v).absolute()) if isinstance(v, File) else str(v) for v in value)
            else:
                env[key] = str(value)
        env.update({key: str(value) for key, value in variables.items()})
        env["SCRIPTS"] = str(SCRIPTS)
        log_path = self.directory / log if log else Path(self.get_log_path()).absolute()
        self.run_subprocess(args, cwd=cwd or self.directory, env=env, log_to=log_path, errors="replace")
        output = log_path.read_text(errors="replace")
        error = re.search(r"^(?:Error[:\-]|\*\*ERROR|\*\*FATAL|Fatal:).*", output, re.M)
        if error or (marker and marker not in output.splitlines()):
            reason = error[0] if error else f"Missing {marker}"
            detail = re.search(r"^\*\*ERROR: \(IMPSYT-6693\):.*", output, re.M)
            if detail:
                reason = detail[0]
            raise StepError(f"{reason}. See {log_path}")
        return output

    def artifact(self, filename):
        path = self.directory / filename
        if not path.is_file() or not path.stat().st_size:
            raise StepError(f"Missing or empty output: {path}")
        return File(str(path))

    def spef_path(self, state, rc_corner):
        spef = state[DF.spef]
        if isinstance(spef, dict):
            if rc_corner not in spef:
                raise StepError(f"Missing SPEF for {rc_corner}")
            spef = spef[rc_corner]
        return Path(spef).absolute()

    def constraints(self, key):
        # Translate the OpenSTA list operations used by the supplied base SDC.
        source = self.config[key] or SCRIPTS / "base.sdc"
        text = Path(source).read_text()
        text = text.replace("create_clock {*}$port_args", "create_clock $port_args")
        text = re.sub(
            r"^set clk_input \[get_port \$clock_port\].*?(?=^set clocks )",
            "set clk_input [get_ports $clock_port]\n"
            "set all_inputs_wo_clk_rst [remove_from_collection [all_inputs] $clk_input]\n",
            text, flags=re.M | re.S,
        )
        if key == "SIGNOFF_SDC_FILE":
            (self.directory / "signoff.sdc").write_text(text)
        elif self.id == "DC":
            (self.directory / "impl.sdc").write_text(text)
        else:
            # Innovus applies derates outside the MMMC constraint file.
            with (self.directory / "innovus.sdc").open("w") as sdc, \
                    (self.directory / "derate.tcl").open("w") as derate:
                for line in text.splitlines(True):
                    target = derate if line.lstrip().startswith("set_timing_derate ") else sdc
                    target.write(line)
