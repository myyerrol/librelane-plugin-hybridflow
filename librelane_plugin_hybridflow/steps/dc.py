"""Synopsys Design Compiler synthesis."""
from pathlib import Path
import re

from librelane.common import TclUtils
from librelane.state import DesignFormat as DF
from librelane.steps import Step

from .base import ToolStep, SCRIPTS, TIMING
from .qor import synthesis_metrics


def dc_sources(files, directory):
    """Make implicit ANSI port nets explicit for DC's VER-943 check."""
    for index, filename in enumerate(files):
        source = Path(filename).absolute()
        if source.suffix == ".v":
            data = source.read_bytes()
            if re.search(rb"(?m)^[ \t]*\x60default_nettype\s+none\b", data):
                # Only bare scalar or packed port names on declaration lines.
                # Keep typed ports and the internal implicit-net checks intact.
                adapted = re.sub(
                    rb"(?m)^([ \t]*(?:input|output|inout))\b"
                    rb"(?=[ \t]*(?:\[[^\]\n]+\][ \t]*)?[a-zA-Z_]\w*[ \t]*(?:[,)]|(?://[^\n]*)?$))",
                    rb"\1 wire", data,
                )
                if adapted != data:
                    source = directory / f"{index}-{source.name}"
                    source.write_bytes(adapted)
        yield str(source)


@Step.factory.register()
class DC(ToolStep):
    id = "DC"
    name = "Logic Synthesis"
    keys = ["VERILOG_FILES", "SS_DB", "PNR_SDC_FILE",
            "VERILOG_INCLUDE_DIRS", "VERILOG_DEFINES", "SYNTH_PARAMETERS", *TIMING]
    inputs = []
    outputs = [DF.nl, DF.synth, DF.ddc, DF.sdc, DF.svf]

    def run(self, state_in, **kwargs):
        self.constraints("PNR_SDC_FILE")
        sources = dc_sources(self.config["VERILOG_FILES"], self.directory)
        log = self.tool(["dc_shell", "-f", SCRIPTS / "dc/dc.tcl"], marker="DC_DONE",
                        VERILOG_FILES=TclUtils.join(sources))
        self.artifact("timing.rpt")
        netlist = self.artifact(self.top + ".v")
        return {DF.nl: netlist, DF.synth: netlist, DF.ddc: self.artifact(self.top + ".ddc"),
                DF.svf: self.artifact(self.top + ".svf"),
                DF.sdc: self.artifact(self.top + ".sdc")}, synthesis_metrics(self.directory, log)
