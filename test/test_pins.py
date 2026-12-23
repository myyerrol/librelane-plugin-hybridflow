"""Check the link between LibreLane pin constraints and Innovus tracks."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from librelane.scripts.odbpy.ioplace_parser import parse

from librelane_plugin_hybridflow.scripts.innovus.pins import distribute, group_pins, place


class PinPlacement(unittest.TestCase):
    def test_order(self):
        names = ["a[10]", "b[10]", "a[2]", "b[2]"]
        self.assertEqual(
            group_pins(parse("#N\n.*"), names, "both")["N"],
            ["a[2]", "a[10]", "b[2]", "b[10]"],
        )
        self.assertEqual(
            group_pins(parse("@bit_major\n#NR\n.*"), names, "both")["N"],
            ["b[10]", "a[10]", "b[2]", "a[2]"],
        )

    def test_virtual_slots_and_track_spacing(self):
        floorplan = """UNITS DISTANCE MICRONS 1000 ;
DIEAREA ( 0 0 ) ( 67200 66000 ) ;
TRACKS X 100 DO 336 STEP 200 LAYER MET2 ;
TRACKS Y 100 DO 330 STEP 200 LAYER MET3 ;
"""
        names = ["rst", "clk", "x", "y"] + [f"a[{i}]" for i in range(32)]
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "pin_order.cfg"
            path.write_text("#N\n@min_distance=0.1\na.*\n#S\n$1\nrst\n#E\nclk\n#W\ny\nx\n")
            config = dict(IO_PIN_ORDER_CFG=path, ERRORS_ON_UNMATCHED_IO="both",
                          IO_PIN_V_LAYER="MET2", IO_PIN_H_LAYER="MET3",
                          IO_PIN_V_THICKNESS_MULT="2", IO_PIN_H_THICKNESS_MULT="2")
            positions = {row[0]: row[1:5] for row in place(config, floorplan, names)}
            self.assertEqual(len(positions), 36)
            for i in range(32):
                self.assertEqual(positions[f"a[{i}]"], ("TOP", "MET2", 2.5 + 2 * i, 66))
            self.assertEqual(positions["rst"], ("BOTTOM", "MET2", 50.1, 0))
            self.assertEqual(positions["clk"], ("RIGHT", "MET3", 67.2, 32.9))
            self.assertEqual(positions["y"], ("LEFT", "MET3", 0, 16.5))
            self.assertEqual(positions["x"], ("LEFT", "MET3", 0, 49.3))
            path.write_text("#S\n@min_distance=2\n.*\n")
            with self.assertRaisesRegex(ValueError, "slots"):
                list(place(config, floorplan, names))

    def test_mismatches(self):
        for cfg in ("#N\nx\n.*", "#E\nmissing", "#S\ny"):
            with self.subTest(cfg=cfg), self.assertRaises(ValueError):
                group_pins(parse(cfg), ["x", "y"], "both")
        self.assertEqual(list(distribute([1, "p"], [10, 20])), [("p", 20)])
