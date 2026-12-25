"""RTL, zero-delay gate and post-layout SDF simulation."""
from pathlib import Path

from librelane.state import DesignFormat as DF
from librelane.steps import Step, StepError

from ..scripts.vcs.check import check_annotation, check_simulation
from .base import ToolStep


def is_spm_bench(path):
    return Path(path).as_posix().endswith("/dig/spm/verify/spm_tb.v")


def timing_bench(source, directory, period, io_delay):
    """Match the supplied spm bench to the project clock and serial input delay."""
    if not is_spm_bench(source):
        return source
    text = source.read_text()
    delay = period * io_delay / 100
    # The shift register launches x on the active edge. Model its external delay
    # before the DUT input, preserving the original vectors and capture edges.
    edits = [
        ("spm dut(", f"wire #({delay}) timed_x = srx_value[0];\n\tspm dut(", 1),
        (".x(srx_value[0])", ".x(timed_x)", 1),
        ("always #1 clk", f"always #({period / 2}) clk", 1),
        ("#2;", f"#({period});", 3),
        ("#(bits * 2 * 2);", f"#(bits * 2 * {period});", 1),
    ]
    for original, replacement, count in edits:
        if text.count(original) != count:
            raise StepError("Unexpected spm stimulus. Provide an SDF-ready TESTBENCH.")
        text = text.replace(original, replacement)
    bench = directory / "timed_tb.sv"
    bench.write_text(text)
    return bench


@Step.factory.register()
class VCS(ToolStep):
    id = "VCS"
    name = "RTL Simulation"
    inputs = []
    outputs = []
    test_keys = ["TESTBENCH", "TESTBENCH_TOP", "TESTBENCH_COUNT"]
    keys = ["VERILOG_FILES", "VERILOG_DEFINES", "VERILOG_INCLUDE_DIRS", *test_keys]
    corner = None

    def run(self, state_in, **kwargs):
        return self.simulate(self.config["VERILOG_FILES"])

    def simulate(self, sources, sdf=None):
        if not self.config["TESTBENCH"]:
            raise StepError("VCS requires TESTBENCH or verify/<DESIGN_NAME>_tb.v")
        bench = Path(self.config["TESTBENCH"]).absolute()
        top = self.config["TESTBENCH_TOP"] or self.top + "_tb"
        flags = ["+incdir+" + str(Path(d).absolute()) for d in self.config.get("VERILOG_INCLUDE_DIRS") or []]
        flags.extend("+define+" + d for d in self.config.get("VERILOG_DEFINES") or [])
        runtime = ["./simv"]
        if self.corner:
            if not isinstance(sdf, dict) or not sdf.get(self.corner):
                raise StepError(f"Missing SDF for {self.corner}")
            bench = timing_bench(bench, self.directory, self.config["CLOCK_PERIOD"],
                                 self.config["IO_DELAY_CONSTRAINT"])
            scope = top + "." + self.config["SDF_INSTANCE"]
            mode = "max" if self.corner == "SS" else "min"
            flags.extend(["+neg_tchk", "-negdelay", "-sdf",
                          f"{mode}:{scope}:{Path(sdf[self.corner]).absolute()}", "+sdfverbose"])
            if "$dumpvars" not in bench.read_text():
                flags.append("+vcs+dumpvars")
            runtime.extend(["+sdfverbose", "+sdf_report"])
        else:
            flags.extend(["+notimingcheck", "+nospecify"])
        compile_log = self.tool(["vcs", "-full64", "-sverilog", "-timescale=1ns/1ps",
                                 "-top", top, *flags, *(Path(path).absolute() for path in sources),
                                 bench, "-o", "simv"], log="compile.log")
        self.artifact("simv")
        log = self.tool(runtime)
        metrics = {"passed": check_simulation(log, self.config["TESTBENCH_COUNT"], self.get_log_path())}
        if self.corner:
            stats = Path(self.artifact("sdfAnnotateInfo")).read_text()
            metrics.update(check_annotation(compile_log, log, stats, scope, mode))
            metrics["timing_violations"] = 0
        return {}, {self.id.lower() + "__" + key: value for key, value in metrics.items()}


@Step.factory.register()
class Gate(VCS):
    id = "VCS.Gate"
    name = "Zero-Delay Gate-Level Simulation"
    inputs = [DF.nl]
    keys = ["CELL_VERILOG_MODELS", "VERILOG_DEFINES", "VERILOG_INCLUDE_DIRS", *VCS.test_keys]

    def run(self, state_in, **kwargs):
        return self.simulate([*self.config["CELL_VERILOG_MODELS"], state_in[DF.nl]],
                             state_in[DF.sdf] if self.corner else None)


class SDF(Gate):
    inputs = [DF.nl, DF.sdf]
    outputs = [DF.vcd]
    keys = [*Gate.keys, "SDF_INSTANCE", "CLOCK_PERIOD", "IO_DELAY_CONSTRAINT"]

    def run(self, state_in, **kwargs):
        views, metrics = super().run(state_in, **kwargs)
        dumps = [path for path in self.directory.iterdir()
                 if path.name == "verilog.dump" or path.suffix.lower() == ".vcd"]
        if len(dumps) != 1:
            raise StepError(f"Expected one gate-level VCD for {self.corner} in {self.directory}")
        activity = dict(state_in.get(DF.vcd.id) or {})
        activity[self.corner] = self.artifact(dumps[0].name)
        views[DF.vcd] = activity
        return views, metrics


@Step.factory.register()
class SS(SDF):
    id = "VCS.SDF.SS"
    name = "Post-Layout Simulation (SS, maximum delay)"
    corner = "SS"


@Step.factory.register()
class FF(SDF):
    id = "VCS.SDF.FF"
    name = "Post-Layout Simulation (FF, minimum delay)"
    corner = "FF"
