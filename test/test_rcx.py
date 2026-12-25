"""Regression tests for extraction selection and the CDL-to-SPEF boundary."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from librelane.config import Config
from librelane.flows import Flow
from librelane.state import DesignFormat
from librelane.steps import Step

from librelane_plugin_hybridflow.steps.variables import STEP_VARIABLES
from librelane_plugin_hybridflow.steps.rcx import instances, timing_spef


class Extraction(unittest.TestCase):
    def test_one_extractor_per_flow(self):
        commercial = Flow.factory.get("Commercial")
        config = Config(dict(
            DESIGN_NAME="sample", DESIGN_DIR=".", CLOCK_PORT="clk", CLOCK_PERIOD=10,
            FP_SIZING="relative", FP_CORE_UTIL=None, DIE_AREA=None, CORE_AREA=None,
            IO_PIN_ORDER_CFG=None, TESTBENCH=None, TESTBENCH_COUNT=None,
            RUN_VCS=False, RUN_CTS=True, PNR_SDC_FILE=None, SIGNOFF_SDC_FILE=None,
            FP_DEFAULT_UTIL=45, FP_CORE_MARGINS=[1] * 4, FP_ASPECT_RATIO=1,
            STA_CORNERS=["SS", "FF", "SS_RCbest", "FF_RCworst", "TT"], TT_DB="typ.db",
            POWER_BUDGET_UW=None, POWER_MIN_ACTIVITY_PCT=None, STA_CORRELATION_LIMIT_PS=None,
            **{key: STEP_VARIABLES[key].default for key in ("RCX_TOOL", "STA_TOOL", "RUN_STA_CORRELATION")},
        ))
        for primary, compare, count in (("PrimeTime", False, 30), ("Tempus", False, 28),
                                        ("PrimeTime", True, 36), ("Tempus", True, 36)):
            with self.subTest(primary=primary, compare=compare):
                flow = commercial(config.copy(STA_TOOL=primary, RUN_STA_CORRELATION=compare))
                steps = [step.id for step in flow.Steps]
                extractors = [step.id for step in flow.Steps if DesignFormat.spef in step.outputs]
                self.assertEqual(extractors, ["Calibre.XRC", "Calibre.XRC.Typical"])
                self.assertEqual(steps[steps.index("Calibre.LVS") + 1], "Calibre.XRC")
                self.assertEqual(len(steps), count)
                self.assertEqual("Tempus.SS" in steps, compare or primary == "Tempus")
                self.assertEqual("PrimeTime.SS" in steps, compare or primary == "PrimeTime")
                self.assertEqual("PrimeTime.SI.FF" in steps, "PrimeTime.SS" in steps)
                self.assertEqual("Checker.TimingCorrelation" in steps, compare)
        default_steps = [step.id for step in commercial(config).Steps]
        self.assertIn("PrimeTime.SS", default_steps)
        self.assertNotIn("Tempus.SS", default_steps)
        self.assertIsNone(Step.factory.get("Innovus.RCX"))
        with self.assertRaisesRegex(ValueError, "RCX_TOOL"):
            commercial(config.copy(RCX_TOOL="Innovus"))
        with self.assertRaisesRegex(ValueError, "STA_TOOL"):
            commercial(config.copy(STA_TOOL="unknown"))
        with self.assertRaisesRegex(ValueError, "RUN_STA_CORRELATION"):
            commercial(config.copy(STA_CORRELATION_LIMIT_PS=5))

    def test_supply_coupling_and_instance_names(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdl = root / "design.cdl"
            cdl.write_text("XU1 BUF $PINS Y=n\nXX2 INV\n+ $PINS A=n\n")
            raw = root / "raw.spef"
            raw.write_text("""*SPEF "2.0"
*PORTS
 VDD B
 a[1] I
*D_NET VSS 1
*END
*D_NET n 1
*CONN
*I XU1:Y B
*I XX2:A B
*CAP
1 XU1:Y VDD:23 0.1
2 XU1:VSS XX2:A 0.2
3 XX2:A a[1]:2 0.3
4 XU1:7 0.4
*RES
5 XU1:Y XX2:A 1
*END
""")
            result = root / "design.max.spef"
            timing_spef(raw, result, instances(cdl))
            self.assertEqual(result.read_text(), """*SPEF "2.0"
*PORTS
 a[1] I
*D_NET n 1
*CONN
*I U1:Y B
*I X2:A B
*CAP
1 U1:Y 0.1
2 X2:A 0.2
3 X2:A a[1]:2 0.3
4 XU1:7 0.4
*RES
5 U1:Y X2:A 1
*END
""")
