"""B-IP3 bench grading on synthetic tones (no PDK, no simulator)."""
import importlib.util
import json
import math
import sys
import unittest
from pathlib import Path
from unittest import mock

SIM = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SIM.parent))
from sim.bench import runner
from sim.bench.lib import coherent

spec = importlib.util.spec_from_file_location("ip3-bench", SIM / "ip3-design" / "bench.py")
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)

KA4 = bench.ka4()
PINS = bench.PIN_SWEEP_DBM
GAIN = 7.0                      # voltage gain from the source's per-tone peak to the IF
A_IIP3 = KA4.source_oc_amplitude_v(-12.0)
FLOOR_V = 1e-9


def cg_db(gain=GAIN):
    """Power gain in dB of a fundamental of amplitude ``gain * V_oc``."""
    pin = -40.0
    return KA4.delivered_power_dbm(gain * KA4.source_oc_amplitude_v(pin)) - pin


def tones(pin, gain=GAIN, saturation_dbm=None, floor=FLOOR_V):
    """Peak volts per reported tone of a cubic, optionally soft-saturating."""
    a = KA4.source_oc_amplitude_v(pin)
    squash = 1.0
    if saturation_dbm is not None:
        squash = 1.0 / (1.0 + (a / KA4.source_oc_amplitude_v(saturation_dbm)) ** 2)
    fund = gain * a * squash
    im3 = gain * a ** 3 / A_IIP3 ** 2 * squash ** 3
    return {"if1": fund, "if2": fund, "im3l": im3, "im3h": im3, "floor_l": floor, "floor_h": floor}


def levels(**kwargs):
    return {pin: {leg: {window: {name: {method: value for method in bench.METHODS}
                                 for name, value in tones(pin, **kwargs).items()}
                        for window in bench.WINDOWS} for leg in ("s1", "s2")} for pin in PINS}


def intercept_keys(value):
    """Every key in a nested record that carries an intercept value."""
    if isinstance(value, dict):
        return [k for k in value if k.startswith(("iip3_", "per_point_iip3"))] + [
            k for v in value.values() for k in intercept_keys(v)]
    return []


class AssessTests(unittest.TestCase):
    def assert_no_value(self, iip3, fits, failures):
        self.assertEqual(intercept_keys(iip3) + intercept_keys(fits), [])
        text = json.dumps([iip3, fits, failures])
        self.assertNotRegex(text, r"-?\d+\.\d+\)? dBm\) and|IIP3 \(-?\d")

    def test_linear_region_reports_both_sidebands_and_slopes(self):
        iip3, fits, failures = bench.assess(levels(), cg_db())
        self.assertEqual((iip3["status"], failures), ("ok", []))
        self.assertAlmostEqual(iip3["iip3_dbm"], -12.0, places=6)
        for side in bench.SIDES:
            self.assertAlmostEqual(iip3["iip3_dbm_by_sideband"][side], -12.0, places=6)
            self.assertAlmostEqual(iip3["slopes_db_per_db"][side]["fund"], 1.0, places=6)
            self.assertAlmostEqual(iip3["slopes_db_per_db"][side]["im3"], 3.0, places=6)
        self.assertEqual(len(fits), 8)

    def test_every_level_compressed_including_the_lowest(self):
        result = bench.assess(levels(saturation_dbm=-46.0), cg_db())
        self.assertEqual(result[0]["status"], "compression-contaminated")
        self.assert_no_value(*result)

    def test_uniformly_compressed_set_the_fit_alone_would_accept(self):
        # 2 dB below small signal with ideal slopes: only the outside reference can see it.
        low = levels(gain=GAIN * 10 ** (-2 / 20))
        self.assertEqual(bench.fit_path(bench.path_points(low, "s1", "w1", "python_dft_v"))["status"], "ok")
        result = bench.assess(low, cg_db())
        self.assertEqual(result[0]["status"], "compression-contaminated")
        self.assert_no_value(*result)

    def test_upper_levels_in_compression(self):
        result = bench.assess(levels(saturation_dbm=-30.0), cg_db())
        self.assertEqual(result[0]["status"], "compression-contaminated")
        self.assert_no_value(*result)

    def test_im3_at_the_floor_is_not_called_compression(self):
        result = bench.assess(levels(floor=1e-3), cg_db())
        self.assertEqual(result[0]["status"], "unavailable")
        self.assert_no_value(*result)

    def test_failed_gate_is_its_own_status(self):
        result = bench.assess(levels(), cg_db(), ["-40 dBm s1/w1 if1: step-halving delta 0.3 dB"])
        self.assertEqual(result[0]["status"], "gate-failed")
        self.assert_no_value(*result)

    def test_intercept_that_moves_with_the_step_fails_its_gate(self):
        moved = levels()
        for pin in PINS:
            for window in bench.WINDOWS:
                for name in ("im3l", "im3h"):
                    for method in bench.METHODS:
                        moved[pin]["s2"][window][name][method] *= 10 ** (0.4 / 20)
        result = bench.assess(moved, cg_db())
        self.assertEqual(result[0]["status"], "gate-failed")
        self.assert_no_value(*result)


SMALL_LO, N = 200, 1024


def synthetic_leg(pin, leg, **kwargs):
    """One leg as ``run_leg`` returns it, two windows of ``N`` samples."""
    amplitudes = tones(pin, **kwargs)
    samples = [sum(a * math.cos(2 * math.pi * KA4.BINS[name] * i / N) for name, a in amplitudes.items())
               for i in range(N)]
    lo = [0.42 * math.cos(2 * math.pi * SMALL_LO * i / N) for i in range(N)]
    design = bench.v5()
    prints = {f"a_{grid}_{quantity}": 0.8 for grid in design.GRIDS for quantity, _, _ in design.extrema_specs()}
    for window in bench.WINDOWS:
        for name, index in KA4.BINS.items():
            prints[f"a_{window}_{name}"] = coherent.dft_amplitude(samples, index)
        prints[f"a_{window}_lo"] = coherent.dft_amplitude(lo, SMALL_LO)
    return {"pin_dbm": pin, "leg": leg, "dt_s": runner.leg_steps()[leg], "n_window": N, "wall_s": 1.0,
            "prints": prints, "samples": samples * 2, "lo_samples": lo * 2, "deck_sha256": "sha256:0"}


CONTEXT = {"cap_s": 1200.0, "toolchain": {"design": {"mixer.spice": "sha256:0"}},
           "known_answer": {"pass": True}, "reference": {"cg_db": cg_db()}, "steps": bench.leg_steps()}


class RecordTests(unittest.TestCase):
    def record(self, **kwargs):
        legs = {f"m{abs(pin):g}-{leg}": synthetic_leg(pin, leg, **kwargs) for pin in PINS for leg in ("s1", "s2")}
        with mock.patch.object(runner, "BIN_LO", SMALL_LO):
            return bench.make_record(legs, **CONTEXT)

    def test_record_carries_the_reading_netlist_and_validity(self):
        record = self.record()
        self.assertTrue(record["pass"], record["failures"])
        self.assertEqual(record["iip3"]["status"], "ok")
        self.assertAlmostEqual(record["iip3"]["iip3_dbm"], -12.0, places=5)
        self.assertEqual(record["netlist"], {"mixer.spice": "sha256:0"})
        self.assertEqual(record["protocol"]["pin_sweep_dbm_per_tone"], list(PINS))
        self.assertEqual(len(record["hbt_extrema"]), 6)
        # vce = vbe = ic = 0.8 everywhere: ic/Nx is far above the window.
        self.assertFalse(record["model_validity"]["inside"])
        self.assertIn("outside model validity", record["row_claim"])
        json.dumps(record, allow_nan=False)

    def test_refined_step_pair_is_stated(self):
        self.assertEqual(bench.leg_steps(1), {"s1": runner.DT_S / 2, "s2": runner.DT_S / 4})
        record = bench.stopped_record(runner.CapExceeded("m48-s2", 1200.0, 1200.5), {}, levels=PINS,
                                      **{**CONTEXT, "steps": bench.leg_steps(1)})
        self.assertEqual(record["protocol"]["legs"], {"s1": "6.25 ps", "s2": "3.125 ps"})
        self.assertEqual(record["protocol"]["fft_length_by_step"], {"s1": 2 ** 20, "s2": 2 ** 21})
        self.assertIn("--refine 1", record["command"])

    def test_compressed_record_has_no_value(self):
        record = self.record(saturation_dbm=-46.0)
        self.assertFalse(record["pass"])
        self.assertEqual(record["iip3"]["status"], "compression-contaminated")
        self.assertEqual(intercept_keys(record["iip3"]) + intercept_keys(record["fits"]), [])

    def test_cap_stop_is_distinct_and_has_no_value(self):
        record = bench.stopped_record(runner.CapExceeded("m44-s1", 1200.0, 1200.5), {"m40-s1": 3.0},
                                      levels=PINS, **CONTEXT)
        self.assertEqual((record["status"], record["iip3"]["status"]), ("stopped", "stopped"))
        self.assertNotIn("fits", record)
        self.assertEqual(intercept_keys(record["iip3"]), [])


class PreconditionTests(unittest.TestCase):
    def test_deck_has_two_tones_in_place_of_the_v5_source(self):
        deck = bench.compose_deck(-44.0, runner.DT_S, "samples-m44-s1.txt")
        sources = [line.split() for line in deck.splitlines() if line.startswith("vrf")]
        self.assertEqual([s[:3] for s in sources], [["vrf1", "srcrf", "srcmid"], ["vrf2", "srcmid", "0"]])
        for source, index in zip(sources, (16000, 16050)):
            self.assertAlmostEqual(float(source[-1].rstrip(")g")) * 1e9, index * runner.BIN_HZ, places=3)
        for index in (14, 64, 114, 164, 39, 139):
            self.assertIn(f"= am[{index}]", deck)
        self.assertIn("Xdut RF LO_P LO_N", deck)

    def test_failed_known_answer_refuses(self):
        with self.assertRaises(SystemExit):
            bench.check_ka4(1, __file__)
        with mock.patch("builtins.open", mock.mock_open(read_data=b'{"pass": false, "case": "nominal"}')):
            with self.assertRaises(SystemExit):
                bench.check_ka4(0, __file__)

    def test_reference_is_bound_to_the_netlist(self):
        with self.assertRaises(SystemExit):
            bench.small_signal_reference("sha256:" + "0" * 64)
        found = bench.small_signal_reference(bench.file_sha256("design/mixer.spice"))
        self.assertIn("v5-design-cg", found["record"])


if __name__ == "__main__":
    unittest.main()
