"""Commercial tool design formats."""
from librelane.state import DesignFormat

for identifier, extension, description in [
    ("enc", "enc.dat.tar.gz", "Innovus design archive"),
    ("ddc", "ddc", "Design Compiler database"),
    ("synth", "v", "Synthesized netlist"),
    ("rail_power", "rpt", "Voltus instance power"),
    ("svf", "svf", "Formality synthesis guidance"),
]:
    DesignFormat(identifier, extension, description).register()

DesignFormat("vcd", "vcd", "Post-layout switching activity", multiple=True).register()
