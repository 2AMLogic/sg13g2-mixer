"""Terminal stress on the bias devices, including the two enable edges."""
from itertools import combinations
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bench


def bias_mos_cards(include_core=False):
    """MOS cards of the bias and enable devices; with the driven tail and bleeds on request."""
    design = bench.dut("bias")
    core = set() if include_core else {mos.instance.lower() for mos in bench.FIXED_MOSS}
    for line in Path(design.netlist_path).read_text().splitlines():
        fields = line.split()
        if len(fields) > 5 and fields[5] in ("sg13_lv_pmos", "sg13_lv_nmos") and fields[0].lower() not in core:
            yield fields


class BiasLimitsTests(unittest.TestCase):
    def test_drawn_bias_lengths_and_per_finger_widths_are_characterized(self):
        # sg13g2_moslv_parm.lib at the mixer PDK pin, dimensions in microns.
        for instance, _, _, _, _, _, *parameters in bias_mos_cards():
            with self.subTest(instance=instance):
                dims = dict(p.split("=") for p in parameters)
                length = float(dims["l"].removesuffix("u"))
                width = float(dims["w"].removesuffix("u")) / int(dims.get("ng", 1))
                self.assertTrue(0.13 <= length <= 10, length)
                self.assertTrue(0.15 <= width <= 10, width)

    @unittest.skipUnless(os.environ.get("PDK_ROOT") and os.environ.get("NGSPICE"),
                         "requires the pinned PDK and ngspice")
    def test_terminal_pairs_at_dc_and_through_a_complete_enable_cycle(self):
        binary = os.environ["NGSPICE"]
        bench.runner.require_pinned_ngspice(binary, "bias terminal limits")
        design = bench.dut("bias")
        cards = list(bias_mos_cards(include_core=True))
        self.assertEqual({card[0].lower() for card in cards}, {
            mos.instance for mos in design.moss
        } | {"xin", "xne", "xpe"})
        nodes = sorted({node for card in cards for node in card[1:5]} - {"VSS"})
        # Column zero is the scale. Represent VSS with a final, explicit zero.
        index = {node: i for i, node in enumerate(nodes, 1)}
        index["VSS"] = -1
        pairs = [(card[0], a, b, index[a], index[b]) for card in cards
                 for a, b in combinations(card[1:5], 2) if a != b]
        probes = " ".join(bench.voltage(node, bench.ports(design)) for node in nodes)

        with tempfile.TemporaryDirectory() as tmp:
            bench.pinned_inputs(tmp)
            bench.shutil.copyfile(design.netlist_path, Path(tmp, "mixer.spice"))
            for point, state in [(bench.NOMINAL, "high"), (bench.NOMINAL, "low"),
                                 (bench.Point("ss", -40, 1.98), "cycle"),
                                 (bench.Point("ff", 125, 1.98), "cycle")]:
                with self.subTest(point=point, state=state):
                    analysis = "op"
                    drive = f"{point.vdd_v if state == 'high' else 0:g}"
                    if state == "cycle":
                        drive = f"PWL(0 0 2u 0 2.002u {point.vdd_v} 8u {point.vdd_v} 8.002u 0)"
                        # Start from the disabled op and resolve each 2 ns edge.
                        analysis = "tran 5n 12u 0 0.5n"
                    card = f"Venable EN 0 {drive}"
                    deck = (f"Bias terminal limits {point} {state}\n{bench.corner_libs(point)}"
                            f".param SWSOA=1\n.options method=gear reltol=1e-4 trtol=1 gmin=1e-11 itl4=200\n"
                            f".include mixer.spice\n{bench.fixture(point, design, card)}"
                            f".control\n{bench.PRELUDE}{bench.WRDATA}{analysis}\n"
                            f"wrdata limits.dat {probes}\nquit\n.endc\n.end\n")
                    path = Path(tmp, "limits.dat")
                    path.unlink(missing_ok=True)
                    Path(tmp, "limits.cir").write_text(deck)
                    subprocess.run([binary, "-n", "-b", "limits.cir"], cwd=tmp,
                                   env={**os.environ, "OMP_THREAD_LIMIT": "1"},
                                   capture_output=True, check=True, timeout=120)
                    rows = [[*map(float, line.split()), 0.] for line in path.read_text().splitlines()]
                    self.assertTrue(rows and all(len(r) == len(nodes) + 2 and all(map(math.isfinite, r))
                                                 for r in rows))
                    if state == "cycle":
                        self.assertTrue(bench.complete_trace(rows, 0.5e-9, 12e-6))
                        for t, low, high in [(1e-6, 0, 0.05), (7e-6, 0.3, 1), (12e-6, 0, 0.05)]:
                            sample = next(r for r in rows if r[0] >= t)
                            self.assertTrue(low <= sample[index["ng_tail"]] <= high)
                    else:
                        self.assertEqual(len(rows), 1)
                    worst = max((abs(r[i] - r[j]), device, a, b, r[0])
                                for device, a, b, i, j in pairs for r in rows)
                    self.assertLessEqual(worst[0], 1.6, (point, state, worst))
                    # The model header gives a stricter maximum for |Vds|.
                    for device, drain, _, source, *_ in cards:
                        peak = max(abs(r[index[drain]] - r[index[source]]) for r in rows)
                        self.assertLessEqual(peak, 1.5, (point, state, device, peak))
