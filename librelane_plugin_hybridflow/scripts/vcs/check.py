"""Validate the ICsprout55 scoreboard and VCS SDF annotation reports."""
import re

from librelane.steps import StepError


def check_simulation(log, count, log_path):
    if re.search(r"Timing violation|^Fatal:|^Error[-:]", log, re.M | re.I):
        raise StepError(f"Simulation or timing violation. See {log_path}")
    tests = re.findall(r"^expected (.*)$", log, re.M)
    if not tests or (count is not None and len(tests) != count):
        raise StepError(f"Unexpected scoreboard count ({len(tests)}). See {log_path}")
    for test in tests:
        row = re.fullmatch(r"([0-9a-fA-F]+), got ([0-9a-fA-F]+) \(ok\s*\)\s*", test)
        if not row or int(row[1], 16) != int(row[2], 16):
            raise StepError(f"Scoreboard mismatch or unknown value. See {log_path}")
    return len(tests)


def check_annotation(compile_log, log, stats, scope, mode):
    selection = {"max": "MAXIMUM", "min": "MINIMUM"}[mode]
    if (f"Annotation scope: {scope}\n" not in compile_log
            or f'MTM selection: "{selection}"' not in compile_log
            or "SDF annotation completed" not in compile_log
            or not re.search(r"Doing SDF annotation \.+ Done", log)
            or "timing checks disabled" in log.lower()):
        raise StepError(f"Missing {mode} SDF annotation or disabled timing checks for {scope}")

    # VCS converts an interconnect to a top-level output into a driver DEVICE delay.
    fallbacks = compile_log.count("Warning-[SDFCOM_UHICD]")
    if (not re.search(r"Total errors:\s+0\b", compile_log)
            or not re.search(rf"Total warnings:\s+{fallbacks}\b", compile_log)
            or len(re.findall(r"ignored, DEVICE Delay on port '[^']+' applied\.", compile_log)) != fallbacks):
        raise StepError("Unexpected SDF annotation diagnostics. See compile.log")

    def values(label, expected=1):
        entries = re.findall(rf"^#\s+{re.escape(label)}\s+=\s+(\d+)", stats, re.M)
        if len(entries) != expected:
            raise StepError(f"Missing {label} counts in sdfAnnotateInfo")
        return list(map(int, entries))

    arcs = values("IOPATH")[0]
    nets = values("INTERCONNECT")[0]
    checks = values("TIMINGCHECK(ALL)")[0]
    annotated, static = values("IOPATH Delays", 2)
    annotated_checks, static_checks = values("Timing Checks", 2)
    interconnect = values("INTERCONNECT(MIPD)")[0] + values("INTERCONNECT(MSID)")[0]
    instances = values("Annotated instances")[0]
    if (min(arcs, nets, checks, instances) <= 0 or arcs != static or annotated < static
            or interconnect + fallbacks != nets or annotated_checks != static_checks
            or annotated_checks < checks):
        raise StepError("Incomplete SDF annotation. See sdfAnnotateInfo")
    return {"iopath": arcs, "interconnect": interconnect, "device_fallbacks": fallbacks,
            "timing_checks": annotated_checks, "instances": instances}
