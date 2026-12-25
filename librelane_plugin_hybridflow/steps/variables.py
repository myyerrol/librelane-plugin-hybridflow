"""Variable definitions shared by the registered commercial steps."""
from dataclasses import replace
from decimal import Decimal
from typing import Optional

from librelane.common import Path
from librelane.config import Variable
from librelane.flows.classic import Classic

PDN_KEYS = [
    "PDN_SKIPTRIM", "PDN_VOFFSET", "PDN_VWIDTH", "PDN_VPITCH", "PDN_VSPACING",
    "PDN_HOFFSET", "PDN_HWIDTH", "PDN_HPITCH", "PDN_HSPACING", "PDN_HORIZONTAL_LAYER",
    "PDN_VERTICAL_LAYER", "PDN_MULTILAYER", "PDN_CORE_RING", "PDN_ENABLE_RAILS",
]

# Reuse project types and legacy aliases. LibreLane supplies universal variables
# (including the standard cell views and timing constraints) to every step.
STEP_VARIABLES = {var.name: var for step in Classic.Steps for var in step.config_vars}
STEP_VARIABLES["PDN_CORE_RING"] = replace(STEP_VARIABLES["PDN_CORE_RING"], default=True)
STEP_VARIABLES["FP_CORE_UTIL"] = replace(
    STEP_VARIABLES["FP_CORE_UTIL"], type=Optional[Decimal], default=None
)
for variable in [
    Variable("CLASSIC_RUN", Path, "Read-only Classic run containing resolved.json and final/."),
    Variable("RUN_VCS", bool, "Run RTL, zero-delay and SDF simulations.", default=True),
    next(v for v in Classic.config_vars if v.name == "RUN_CTS"),
    Variable("SDF_INSTANCE", str, "DUT instance relative to the testbench top.", default="dut"),
    Variable("ICS55_ROOT", Path, "External ICsprout55 data directory.", pdk=True),
    Variable("TESTBENCH", Optional[Path], "RTL and gate simulation testbench."),
    Variable("TESTBENCH_TOP", Optional[str], "Testbench module, default <DESIGN_NAME>_tb."),
    Variable("TESTBENCH_COUNT", Optional[int], "Expected number of scoreboard results."),
    Variable("CELL_SUFFIX", str, "Standard cell name suffix.", pdk=True),
    Variable("SS_DB", Path, "Design Compiler slow-corner database.", pdk=True),
    Variable("FF_DB", Path, "Synopsys fast-corner database.", pdk=True),
    Variable("TT_DB", Optional[Path], "Synopsys nominal database.", pdk=True),
    Variable("STA_TOOL", str, "Primary STA and SDF engine (PrimeTime or Tempus).", default="PrimeTime"),
    Variable("RUN_STA_CORRELATION", bool, "Run both STA engines and compare their results.", default=False),
    Variable("STA_CORRELATION_LIMIT_PS", Optional[Decimal], "Maximum matched-path slack difference in ps."),
    Variable("STA_PULSE_WAIVERS", Optional[dict[str, str]], "Exact corner:pin to reviewed reset pulse waiver reason."),
    Variable("FP_DEFAULT_UTIL", Decimal, "Default core utilization percentage.", pdk=True),
    Variable("FP_CORE_MARGINS", list[Decimal], "Left, bottom, right and top core margins in microns.", pdk=True),
    Variable("RCX_TOOL", str, "Signoff extractor (Calibre XRC).", default="XRC"),
    Variable("POWER_BUDGET_UW", Optional[Decimal], "Maximum average power per SS or FF view in microwatts."),
    Variable("POWER_MIN_ACTIVITY_PCT", Optional[Decimal], "Minimum file-annotated net percentage per power view."),
    Variable("RAIL_MIN_VOLTAGE", Optional[Decimal], "Minimum allowed effective SS supply in volts."),
    Variable("RAIL_EM_MANUAL", Path, "Process DC current density limits.", pdk=True),
    Variable("SS_RC", Path, "Innovus RCworst capacitance table.", pdk=True),
    Variable("FF_RC", Path, "Innovus RCbest capacitance table.", pdk=True),
    Variable("MAP", Path, "Innovus GDS layer map.", pdk=True),
    Variable("DRC", Path, "Calibre design rule deck.", pdk=True),
    Variable("ANT", Path, "Calibre antenna deck.", pdk=True),
    Variable("LVS", Path, "Calibre LVS and ERC deck.", pdk=True),
]:
    STEP_VARIABLES[variable.name] = variable


def timing_engines(config):
    if config.get("RUN_STA_CORRELATION", False):
        return ("Tempus", "PrimeTime")
    return (config.get("STA_TOOL", "PrimeTime"),)
