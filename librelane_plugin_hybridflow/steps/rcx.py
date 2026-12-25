"""Cell-level RC extraction from the filled GDS and the LVS source netlist."""
from pathlib import Path
import re

from librelane.state import DesignFormat as DF
from librelane.steps import Step, StepError

from .base import ToolStep
from .calibre import layout_deck, lvs_correct


CORNERS = {"RCworst": ("max", 125), "RCbest": ("min", -40)}
SUPPLY_NETS = {"VDD", "VSS"}
SUPPLY_PINS = {"VDD", "VSS", "VNW", "VPW"}


def replace_directive(text, pattern, replacement):
    text, count = re.subn(pattern, lambda _: replacement, text, flags=re.M)
    if count != 1:
        raise StepError(f"Expected exactly one ICsprout55 directive matching {pattern}")
    return text


def instances(cdl):
    # v2lvs emits named pin connections and may wrap the instance line.
    text = re.sub(r"\n\+", " ", cdl.read_text())
    cells = dict(re.findall(r"^(X\S+)\s+(\S+)\s+\$PINS\b", text, re.M))
    if not cells:
        raise StepError(f"No v2lvs standard-cell instances in {cdl}")
    return cells


def timing_node(node, cells, coupling=False):
    instance, sep, pin = node.partition(":")
    if coupling and (instance in SUPPLY_NETS or pin in SUPPLY_PINS):
        return None
    # v2lvs prepends X to a cell instance but not to a net or internal RC node.
    if sep and instance in cells and not pin.isdigit():
        return node[1:]
    return node


def timing_spef(source, destination, cells):
    """Match v2lvs instance names to Verilog and ground coupling to ideal supplies."""
    skip = False
    in_caps = False
    in_ports = False
    with source.open() as raw, destination.open("w") as output:
        for line in raw:
            fields = line.split()
            if not fields:
                if not skip:
                    output.write(line)
                continue
            tag = fields[0]
            if tag == "*D_NET":
                skip = fields[1] in SUPPLY_NETS
                in_ports = False
            if skip or (in_ports and tag in SUPPLY_NETS):
                continue
            if tag == "*PORTS":
                in_ports = True
            if tag.startswith("*"):
                in_caps = tag == "*CAP"
            if tag == "*I":
                fields[1] = timing_node(fields[1], cells)
                line = " ".join(fields) + "\n"
            elif tag.isdigit():
                coupling = in_caps and len(fields) == 4
                nodes = [timing_node(node, cells, coupling) for node in fields[1:-1]]
                fields[1:-1] = [node for node in nodes if node is not None]
                line = " ".join(fields) + "\n"
            output.write(line)


def extraction_deck(template, top, gds, cdl):
    deck = layout_deck(template, top, gds, cdl)
    for name, value in (("RC_EXTRACT", "TRUE"), ("RC_EXTRACT_FLOW", "XRC"), ("SOFT_CHECK", "FALSE")):
        deck = replace_directive(deck, rf"^#DEFINE {name} \w+", f"#DEFINE {name} {value}")
    # The transistor WPE/LOD properties promote devices out of standard cells.
    # Use the deck's LVS MOS definitions to retain the Liberty pin boundaries.
    mos = "#IFDEF RC_EXTRACT FALSE\n//MOS"
    return replace_directive(deck, "^" + mos, "#UNDEFINE RC_EXTRACT\n#DEFINE RC_EXTRACT FALSE\n" + mos)


def cell_list(template, cells, suffix=""):
    return template.read_text().rstrip() + "\n" + "".join(f"{c} {c}{suffix}\n" for c in cells)


@Step.factory.register()
class XRC(ToolStep):
    id = "Calibre.XRC"
    name = "Calibre xRC Parasitic Extraction"
    inputs = [DF.gds, DF.cdl]
    outputs = [DF.spef]
    keys = ["LVS"]
    corners = CORNERS

    def run(self, state_in, **kwargs):
        if state_in.metrics.get("lvs_correct") is False:
            raise StepError("RC extraction requires a matching layout and source netlist.")
        return self.extract_layout(state_in)

    def extract_layout(self, state_in):
        cdl = Path(state_in[DF.cdl]).absolute()
        template = Path(self.config["LVS"]).absolute()
        self.release = template.parents[2]  # <release>/Calibre/LVS/<deck>
        self.instances = instances(cdl)
        self.cells = sorted(set(self.instances.values()))
        self.deck = extraction_deck(template, self.top, state_in[DF.gds], cdl)
        for corner, (_, temperature) in self.corners.items():
            work = self.directory / corner
            work.mkdir()
            self.prepare(work, corner, temperature)
        views = {}
        for corner, (suffix, _) in self.corners.items():
            work = self.directory / corner
            filename = f"{self.top}.{suffix}.spef"
            self.extract(work)
            self.artifact(work / "raw.spef")
            timing_spef(work / "raw.spef", work / filename, self.instances)
            views[corner] = self.artifact(Path(corner) / filename)
            with Path(views[corner]).open(errors="replace") as spef:
                for tag in ("*SPEF", "*D_NET", "*CAP", "*RES", "*END"):
                    if not any(line.lstrip().startswith(tag) for line in spef):
                        raise StepError(f"Incomplete RC SPEF in {work}: missing {tag}")
        return {DF.spef: views}, {}

    def compare(self, work, deck, templates):
        (work / "run.tvf").write_text(deck, encoding="latin1")
        (work / "hcell").write_text(cell_list(templates / "hcell_list", self.cells))
        self.tool(["calibre", "-lvs", "-hier", "-hcell", "hcell", "-spice",
                   f"./svdb/{self.top}.sp", "run.tvf"], cwd=work, log=work / "lvs.log")
        if not lvs_correct(work / "lvs.rep"):
            raise StepError(f"Extraction LVS failed. See {work / 'lvs.rep'}")

    def prepare(self, work, corner, temperature):
        rules = self.release / "XRC" / "rulefile" / corner
        deck = replace_directive(self.deck, r"^PEX NETLIST LUMPED .*", "")
        deck = replace_directive(deck, r"^PEX NETLIST DISTRIBUTED .*",
                                 'PEX NETLIST "raw.spef" SPEF SOURCENAMES GROUND VSS\n'
                                 f'PEX EXTRACT TEMPERATURE {temperature}')
        includes = "".join(f'INCLUDE "{rules}/rules.{ext}"\n' for ext in "RCS")
        deck += "\ntvf::VERBATIM {\n" + includes + "}\n"
        (work / "xcell").write_text(cell_list(rules / "xcell_list", self.cells, " -I"))
        self.compare(work, deck, rules)

    def extract(self, work):
        self.tool(["calibre", "-xrc", "-pdb", "-rcc", "-xcell", "xcell", "run.tvf"],
                  cwd=work, log=work / "pdb.log")
        self.tool(["calibre", "-xrc", "-fmt", "-all", "run.tvf"], cwd=work, log=work / "fmt.log")


@Step.factory.register()
class Typical(XRC):
    id = "Calibre.XRC.Typical"
    name = "Calibre xRC Typical Parasitic Extraction at 25 C"
    inputs = [*XRC.inputs, DF.spef]
    corners = {"TYP": ("typ", 25)}

    def run(self, state_in, **kwargs):
        views, metrics = super().run(state_in, **kwargs)
        views[DF.spef] = {**state_in[DF.spef], **views[DF.spef]}
        return views, metrics
