"""DC screening with extracted supply networks and Voltus instance loads."""
from collections import defaultdict
from pathlib import Path
import re
import subprocess

from librelane.state import DesignFormat as DF
from librelane.steps import Step, StepError

from .base import ToolStep, cadence_path
from .qor import NUMBER, required
from .voltus import instance_currents


def supply_network(spef, net):
    section = required(rf"^\*D_NET {net} .*?\n([\s\S]*?)^\*END", spef, net)[1]
    required(rf"^\*P {net} B", section, f"{net} supply port")
    if "*RES\n" not in section:
        raise StepError(f"Missing {net} supply resistance")
    resistors = []
    graph = defaultdict(set)
    for line in section.split("*RES\n")[-1].splitlines():
        if not line.strip():
            continue
        _, a, b, ohms = line.split()
        if float(ohms) <= 0:
            raise StepError(f"Invalid {net} resistance")
        graph[a].add(b)
        graph[b].add(a)
        resistors.append((a, b, float(ohms)))
    reached = {net}
    todo = [net]
    while todo:
        for neighbor in graph[todo.pop()] - reached:
            reached.add(neighbor)
            todo.append(neighbor)
    if reached != graph.keys() or not resistors:
        raise StepError(f"Disconnected {net} rail")
    return resistors


def current_limits(manual, tech_lef):
    # Design manual section 3.3.48, tables 1 and 2 at 110 C.
    text = subprocess.check_output(["pdftotext", "-layout", manual, "-"], text=True)
    limits = {}
    for layer in ("MET1", "METn", "VIAn"):
        size = r"\s+\(0\.09\*0\.09\)" if layer == "VIAn" else ""
        row = required(rf"^\s*{layer}{size}\s+({NUMBER})\s+110\s*$", text, layer)
        limits[layer] = float(row[1]) * 1000
    lef = Path(tech_lef).read_text()
    widths = {}
    for layer in ("MET1", "MET2", "MET3", "MET4", "MET5"):
        section = lef.split(f"LAYER {layer}\n", 1)[1].split(f"END {layer}", 1)[0]
        widths[layer] = float(required(rf"^\s*MINWIDTH\s+({NUMBER})", section, layer)[1])
    # SPEF lacks layer IDs. Bound each branch against the weakest legal
    # minimum-width metal and a single via independently.
    metal = min(w * limits["MET1" if name == "MET1" else "METn"] for name, w in widths.items())
    return {"metal": metal, "via": limits["VIAn"]}


def write_circuit(directory, networks, loads):
    # Solve voltage losses relative to each ideal supply port at zero volts.
    nodes = {"VDD": "0", "VSS": "0"}
    with (directory / "rails.scs").open("w") as stream:
        stream.write("simulator lang=spectre\n")
        for net, resistors in networks.items():
            for i, (a, b, ohms) in enumerate(resistors):
                for node in (a, b):
                    nodes.setdefault(node, f"n{len(nodes)}")
                stream.write(f"R{net}{i} ({nodes[a]} {nodes[b]}) resistor r={ohms}\n")
        for i, (instance, current) in enumerate(sorted(loads.items())):
            for rail in networks:
                pin = f"X{instance}:{rail}"
                if pin not in nodes:
                    raise StepError(f"Missing extracted supply pin {pin}")
                stream.write(f"I{rail}{i} (0 {nodes[pin]}) isource dc={current}u\n")
        stream.write("options1 options reltol=1e-7 vabstol=1e-12 iabstol=1e-15\n")
        stream.write("dcOp dc\nsaveOptions options save=allpub\n")
    return nodes


def solve_rails(step, raw_spef, loads):
    spef = raw_spef.read_text()
    required(r"^\*R_UNIT 1 OHM", spef, "resistance unit")
    networks = {net: supply_network(spef, net) for net in ("VDD", "VSS")}
    limits = current_limits(step.config["RAIL_EM_MANUAL"], step.config["TECH_LEFS"]["*"])
    nodes = write_circuit(step.directory, networks, loads)
    step.tool(["spectre", "rails.scs", "-format", "psfascii", "-raw", "solution"],
              log=step.directory / "spectre.log", PATH=cadence_path())
    result = (step.directory / "solution/dcOp.dc").read_text()
    voltages = {name: float(value) for name, value in
                re.findall(rf'^\s*"(n\d+)"\s+"V"\s+({NUMBER})\s*$', result, re.M)}
    voltages["0"] = 0
    if set(nodes.values()) != set(voltages):
        raise StepError("Incomplete DC operating point")
    drop = {pin: voltages[node] for pin, node in nodes.items()}
    metrics = {"rail_instances": len(loads), "rail_current_ua": sum(loads.values())}
    for rail in networks:
        values = [drop[f"X{name}:{rail}"] * 1000 for name in loads]
        metrics[f"rail_{rail}_max_mv"] = max(values)
        metrics[f"rail_{rail}_mean_mv"] = sum(values) / len(values)
    with (step.directory / "voltage.tsv").open("w") as report:
        report.write("Instance\tCurrent_uA\tVDD_drop_mV\tVSS_rise_mV\tSupply_V\n")
        supply = []
        for name, current in sorted(loads.items()):
            vdd, vss = (drop[f"X{name}:{rail}"] for rail in networks)
            supply.append(1.08 - vdd - vss)
            report.write(f"{name}\t{current}\t{vdd*1000}\t{vss*1000}\t{supply[-1]}\n")
        metrics["rail_min_voltage_v"] = min(supply)
    with (step.directory / "branches.tsv").open("w") as report:
        report.write("Rail\tFrom\tTo\tOhm\tCurrent_uA\n")
        currents = []
        for rail, resistors in networks.items():
            source_current = 0.0
            for a, b, ohms in resistors:
                current = abs(drop[a] - drop[b]) * 1e6 / ohms
                if rail in (a, b):
                    source_current += current
                currents.append(current)
                report.write(f"{rail}\t{a}\t{b}\t{ohms}\t{current}\n")
            if abs(source_current - sum(loads.values())) > 0.001 * sum(loads.values()):
                raise StepError(f"{rail} current balance error")
    metrics["rail_peak_branch_ua"] = max(currents)
    metrics["rail_branches"] = len(currents)
    for kind, limit in limits.items():
        metrics[f"rail_{kind}_limit_ua"] = limit
        metrics[f"rail_{kind}_candidates"] = sum(value > limit for value in currents)
    return metrics


@Step.factory.register()
class StaticRail(ToolStep):
    id = "Spectre.StaticRail"
    name = "Extracted DC Rail Drop and EM Screening"
    inputs = [DF.spef, DF.rail_power]
    outputs = []
    keys = ["RAIL_EM_MANUAL"]

    def run(self, state_in, **kwargs):
        loads = instance_currents(Path(state_in[DF.rail_power]).read_text())
        raw = self.spef_path(state_in, "RCworst").with_name("raw.spef")
        return {}, solve_rails(self, raw, loads)
