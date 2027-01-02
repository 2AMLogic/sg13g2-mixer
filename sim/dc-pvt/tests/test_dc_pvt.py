"""The DC PVT sweep's deck rendering and record building, without a PDK or a simulator."""
import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIM = Path(__file__).resolve().parents[2]
sys.path.insert(0, SIM.parent)

spec = importlib.util.spec_from_file_location("dc-pvt-bench", SIM / "dc-pvt" / "bench.py")
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


def values_for(design, **overrides):
    """One enabled operating point near the typical corner, keyed by the op column labels."""
    values = {}
    for hbt in design.hbts:
        density = 0.29e-3 if hbt.name.startswith("gm_") else 0.14e-3
        values.update({f"vce_{hbt.name}": 0.53, f"vbe_{hbt.name}": 0.82, f"icnx_{hbt.name}": density,
                       f"gm_{hbt.name}": 8e-3, f"gmu_{hbt.name}": 1e-12})
    values.update({"IF_P": 1.60, "IF_N": 1.60})
    for mos in design.moss:
        vds = 0.40 if mos.name == "tail" else 0.86
        values.update({f"vds_{mos.name}": vds, f"vdss_{mos.name}": vds / 2, f"id_{mos.name}": 50e-6})
    values.update({"tail": 0.40, "isupply": 5.3e-3, "ienable": 1e-12, "enable": bench.enabled_voltage(bench.NOMINAL, design)})
    for node in design.extra:
        values[node] = 0.8
    values["id_tail"], values["id_bleed_p"], values["id_bleed_n"] = 4.7e-3, 2.06e-3, 2.06e-3
    values.update(overrides)
    return values


class GridTests(unittest.TestCase):
    def test_the_box_is_five_mos_sets_by_three_temperatures_by_three_supplies(self):
        points = bench.points()
        self.assertEqual(len(points), 45)
        ids = [bench.point_id(p) for p in points]
        self.assertEqual(len(set(ids)), 45)
        self.assertTrue(all("/" not in i and ".." not in i for i in ids))
        self.assertEqual(bench.point_id(bench.Point("ss", -40, 1.62)), "ss_-040c_1620mv")
        self.assertEqual(bench.point_id(bench.NOMINAL), "tt_027c_1800mv")

    def test_the_skew_corners_keep_the_other_models_typical_and_the_sets_are_consistent(self):
        for mos in ("tt", "ss", "ff", "sf", "fs"):
            libs = bench.corner_libs(bench.Point(mos, 27, 1.8))
            self.assertIn(f".lib models/cornerMOSlv.lib {mos.replace('tt', 'mos_tt') if mos == 'tt' else 'mos_' + mos}", libs)
        self.assertIn("cornerHBT.lib hbt_typ", bench.corner_libs(bench.Point("sf", 27, 1.8)))
        self.assertIn("cornerRES.lib res_typ", bench.corner_libs(bench.Point("fs", 27, 1.8)))
        self.assertIn("cornerHBT.lib hbt_wcs", bench.corner_libs(bench.Point("ss", 27, 1.8)))
        self.assertIn("cornerCAP.lib cap_bcs", bench.corner_libs(bench.Point("ff", 27, 1.8)))

    def test_the_lo_common_mode_sits_sixty_millivolts_under_every_supply(self):
        self.assertEqual([bench.lo_common_mode_v(v) for v in bench.SUPPLIES_V], [1.56, 1.74, 1.92])
        for dut in ("fixed", "bias"):
            for vdd in bench.SUPPLIES_V:
                deck, unit = bench.op_deck(bench.Point("tt", 27, vdd), bench.dut(dut))
                self.assertIn(f"Vlo locm 0 {vdd - 0.06:.2f}\n", deck)
                self.assertIn(f"Vsupply VDD 0 {vdd:.2f}\n", deck)


class DeckTests(unittest.TestCase):
    def test_archived_bias_grids_include_their_own_startup_control(self):
        for manifest in (SIM / "dc-pvt/records").glob("*-dc-pvt-bias/manifest.json"):
            with self.subTest(archive=manifest.parent.name):
                control = manifest.parent / "mixer-nostartup.spice"
                expected = bench.load_json(manifest)["startup_control"]["sha256"]
                self.assertEqual("sha256:" + bench.sha256(control), expected)

    def test_the_fixed_deck_drives_the_external_bias_and_the_old_port_order(self):
        design = bench.dut("fixed")
        deck, unit = bench.op_deck(bench.Point("ss", -40, 1.62), design)
        self.assertEqual(unit, "ss_-040c_1620mv")
        for line in (".lib models/cornerHBT.lib hbt_wcs", ".lib models/cornerMOSlv.lib mos_ss",
                     ".lib models/cornerRES.lib res_wcs", ".lib models/cornerCAP.lib cap_wcs",
                     ".include mixer.spice", ".temp -40", "Vsupply VDD 0 1.62", "Venable VBIAS_EN 0 0.63",
                     "Xdut RF LO_P LO_N IF_P IF_N VBIAS_EN VDD 0 sg13g2_mixer", "op",
                     "let isupply = -i(vsupply)", "let ienable = -i(venable)",
                     f"wrdata out/{unit}.dat", "pre_osdi osdi/psp103.osdi"):
            self.assertIn(line + "\n" if not line.startswith(("wrdata", "Xdut")) else line, deck)
        self.assertNotIn("-i(vsupply)", deck.split("let")[1].split("\n", 1)[1])

    def test_the_bias_deck_drives_a_logic_level_on_en(self):
        design = bench.dut("bias")
        deck, unit = bench.op_deck(bench.NOMINAL, design)
        self.assertEqual(unit, "tt_027c_1800mv")
        for point in bench.points():
            with self.subTest(point=point):
                self.assertIn(f"Venable EN 0 {point.vdd_v:g}\n", bench.op_deck(point, design)[0])
        self.assertIn("Xdut RF LO_P LO_N IF_P IF_N EN VDD 0 sg13g2_mixer\n", deck)
        deck, unit = bench.op_deck(bench.NOMINAL, design, enabled=False)
        self.assertEqual(unit, "off_tt_027c_1800mv")
        self.assertIn("Venable EN 0 0\n", deck)
        self.assertIn("EN 0 V", deck)

    def test_every_analog_mos_device_and_every_bias_node_is_probed_in_order(self):
        design = bench.dut("bias")
        probes, labels = bench.op_probes(design)
        self.assertEqual(labels[:5 * len(design.hbts):5], ["vce_" + h.name for h in design.hbts])
        self.assertEqual(labels[-10:], ["ng_tail", "pg", "enb", "en_lo", "en_hi", "dn", "dp", "isupply", "ienable", "enable"])
        for mos in design.moss:
            for label in (f"vds_{mos.name}", f"vdss_{mos.name}", f"id_{mos.name}"):
                self.assertIn(label, labels)
        self.assertEqual(len(labels), len(probes))
        self.assertEqual(labels[-1], "enable")
        self.assertEqual(labels.count("tail"), 1)

    def test_the_supply_ramp_fallback_ramps_every_source_and_reads_the_same_columns(self):
        for dut in ("fixed", "bias"):
            design = bench.dut(dut)
            op, unit = bench.op_deck(bench.Point("ff", 125, 1.98), design)
            ramp, fid = bench.ramp_deck(bench.Point("ff", 125, 1.98), design)
            self.assertEqual(fid, f"ramp_{unit}")
            self.assertIn(f"wrdata out/{fid}.dat", ramp)
            self.assertNotIn(f"out/{unit}.dat", ramp)
            self.assertIn("Vsupply VDD 0 PWL(0 0 1e-05 1.98)", ramp)
            drive = 0.63 if dut == "fixed" else 1.98
            self.assertIn(f"Venable {design.enable_port} 0 PWL(0 0 1e-05 {drive:g})", ramp)
            self.assertIn("Vlo locm 0 PWL(0 0 1e-05 1.92)", ramp)
            self.assertIn("tran 5e-09 4e-05 uic\n", ramp)
            self.assertNotIn("\nop\n", ramp)
            self.assertIn("\ntran 5e-09 4e-05 uic\n", ramp)
            op_probes = op.split("wrdata", 1)[1].split("\n", 1)[0]
            ramp_probes = ramp.split("wrdata", 1)[1].split("\n", 1)[0]
            self.assertEqual(op_probes.replace(f"out/{unit}.dat", ""), ramp_probes.replace(f"out/{fid}.dat", ""))

    def test_the_start_up_decks_step_the_enable_and_the_control_drops_the_start_up_path(self):
        design = bench.dut("bias")
        with open(design.netlist_path, encoding="ascii") as fh:
            netlist = fh.read()
        control, removed = bench.without_startup(netlist)
        self.assertEqual(removed, 1)
        self.assertNotIn("Xsu_", control)
        self.assertIn("Xbn1", control)
        for with_startup in (True, False):
            deck, unit, labels = bench.startup_deck(bench.Point("ss", -40, 1.62), design, with_startup=with_startup)
            self.assertIn("Venable EN 0 PWL(0 0 2e-06 0 2.002e-06 1.62)\n", deck)
            self.assertIn("tran 5e-09 1.2e-05 uic\n", deck)
            self.assertNotIn("\nop\n", deck)
            self.assertIn(".temp -40", deck)
            self.assertIn("cornerHBT.lib hbt_wcs", deck)
            self.assertIn("mixer.spice" if with_startup else "mixer-nostartup.spice", deck)
            self.assertNotIn("[ide]", deck)
            self.assertEqual(labels, ["ng_tail", "pg", "tail", "IF_P", "IF_N", "isupply"])
        self.assertEqual(bench.startup_id(bench.Point("ss", -40, 1.62), True), "su_ss_-040c_1620mv")
        self.assertEqual(bench.startup_id(bench.Point("ss", -40, 1.62), False), "sunone_ss_-040c_1620mv")
        self.assertEqual([p.vdd_v for p in bench.startup_points()], [1.62, 1.80, 1.98])
        self.assertTrue(all(p.temp_c == -40 and p.mos == "ss" for p in bench.startup_points()))

    def test_dump_deck_renders_one_operating_point_per_circuit(self):
        for dut, enable in (("fixed", "Venable VBIAS_EN 0 0.63"), ("bias", "Venable EN 0 1.62")):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                status = bench.main(["dump-deck", "--dut", dut, "ss_-040c_1620mv"])
            self.assertEqual(status, 0)
            self.assertIn(enable, out.getvalue())
            self.assertIn(".temp -40\n", out.getvalue())


class RecordTests(unittest.TestCase):
    def record(self, dut="bias", **overrides):
        design = bench.dut(dut)
        return bench.op_record("x", bench.NOMINAL, design, values_for(design, **overrides))

    def test_a_clean_point_names_the_tail_as_the_smallest_margin_and_flags_nothing(self):
        record = self.record(ienable=35e-6)
        self.assertEqual(record["smallest_mos_margin"]["device"], "tail")
        self.assertEqual(record["hbt_flags"], [])
        self.assertEqual(record["failures"], [])
        self.assertAlmostEqual(record["power_w"], 1.8 * (5.3e-3 + 35e-6))
        self.assertEqual(record["lo_common_mode_v"], 1.74)
        self.assertEqual(set(record["bias_nodes"]), {"ng_tail", "pg", "enb", "en_lo", "en_hi", "dn", "dp"})
        self.assertEqual(record["mos"], "tt")
        self.assertEqual(set(record["devices"]), {mos.name for mos in bench.dut("bias").moss})

    def test_lost_headroom_and_a_drained_sink_are_recorded_not_raised(self):
        record = self.record(vds_tail=0.2, vdss_tail=0.3, **{"id_tail": 0.0})
        self.assertFalse(record["devices"]["tail"]["saturated"])
        self.assertEqual(record["failures"], ["tail lacks saturation headroom or drain current"])
        self.assertEqual(record["smallest_mos_margin"]["device"], "tail")
        self.assertAlmostEqual(record["smallest_mos_margin"]["margin_v"], -0.1)
        bias = self.record(vds_bias_n2=0.1)
        self.assertEqual(bias["smallest_mos_margin"]["device"], "bias_n2")
        self.assertEqual(bias["failures"], [])

    def test_hbts_outside_the_window_or_above_the_vce_limit_are_flagged(self):
        record = self.record(vce_sw_lp=0.30, vbe_gm_n=0.60, icnx_gm_p=3.5e-3, vce_gm_p=1.7)
        self.assertEqual(record["hbt_flags"], [
            "gm_p: outside model validity", "gm_p: above Vce reliability limit (1.700 V > 1.6 V)",
            "gm_n: outside model validity", "sw_lp: outside model validity"])

    def test_leg_imbalance_and_if_offset_fail_the_point(self):
        record = self.record(icnx_gm_n=0.29e-3 * 0.98, IF_N=1.603)
        self.assertEqual(record["failures"], ["RF leg currents differ by more than 1%",
                                              "differential IF offset exceeds 1 mV"])

    def test_the_disabled_point_is_reported_without_the_enabled_checks(self):
        design = bench.dut("bias")
        values = values_for(design, id_tail=4e-8, id_bleed_p=1e-10, id_bleed_n=1e-10,
                            isupply=0.501e-3, vds_tail=0.0, enable=0.0, icnx_gm_p=2.5e-9, vbe_gm_p=0.51)
        for mos in design.moss:
            values[f"id_{mos.name}"] = 1e-10
        record = bench.op_record("off", bench.NOMINAL, design, values, enabled=False)
        self.assertFalse(record["enabled"])
        self.assertEqual(record["failures"], [])
        self.assertEqual(record["supply_current_a"], 0.501e-3)
        self.assertTrue(any("gm_p" in flag for flag in record["hbt_flags"]))

    def test_the_start_up_verdict_compares_the_gate_nodes_and_the_supply_current_with_the_op(self):
        op = self.record()
        op["bias_nodes"] = {"ng_tail": 0.63, "pg": 0.80, "enb": 0.0, "su": 0.0}
        entry = {"id": "su", "point": "tt_027c_1800mv", "with_startup": True, "temp_c": 27, "vdd_v": 1.8,
                 "columns": ["scale", "ng_tail", "pg", "tail", "IF_P", "IF_N", "isupply"]}
        off = [0.001, 1.8, 0.6, 1.8, 1.8, 0.5e-3]
        on = [0.631, 0.799, 0.40, 1.60, 1.60, 5.3e-3]
        times = [i * bench.STARTUP_TSTEP_S for i in range(2401)]
        rows = [[t, *(off if t <= bench.STARTUP_EN_STEP_S else on)] for t in times]
        started = bench.startup_record(entry, rows, op, None)
        self.assertTrue(started["started"])
        self.assertEqual(started["before_step"]["supply_current_a"], 0.5e-3)
        self.assertEqual(started["final"]["ng_tail_v"], 0.631)
        stuck = [[t, *off] for t in times]
        not_started = bench.startup_record(entry, stuck, op, None)
        self.assertFalse(not_started["started"])
        self.assertAlmostEqual(not_started["gate_voltage_error_v"]["ng_tail"], 0.629)
        self.assertIsNone(bench.startup_record(entry, [], op, None)["started"])

    def test_startup_needs_a_disabled_pre_edge_sample_and_a_conducting_reference(self):
        archive = SIM / "dc-pvt/records/2026-12-28T041700Z-dc-pvt-bias.json"
        record = json.loads(archive.read_text())
        op = next(point for point in record["points"] if point["id"] == "ss_-040c_1800mv")
        off = record["disabled"]
        entry = {"id": "su", "point": op["id"], "with_startup": True, "temp_c": -40, "vdd_v": 1.80,
                 "columns": ["scale", "ng_tail", "pg", "tail", "IF_P", "IF_N", "isupply"]}

        def sample(time, point):
            return [time, point["bias_nodes"]["ng_tail"], point["bias_nodes"]["pg"], point["tail_node_v"],
                    point["if_p_v"], point["if_n_v"], point["supply_current_a"]]

        for before, after, reference, reason in [
            (op, op, op, "not disabled"),
            (off, off, off, "no conducting enabled reference"),
            (off, off, {**off, "enabled": True, "enable_v": 1.80}, "no conducting enabled reference"),
            (off, op, {**op, "tail": off["tail"]}, "no conducting enabled reference"),
        ]:
            with self.subTest(reason=reason):
                trace = [sample(t, before if t <= bench.STARTUP_EN_STEP_S else after)
                         for t in (i * bench.STARTUP_TSTEP_S for i in range(2401))]
                result = bench.startup_record(entry, trace, reference, None)
                self.assertIsNone(result["started"])
                self.assertIn(reason, result["reason"])
        trace = [sample(0, off), sample(bench.STARTUP_TSTOP_S, op)]
        result = bench.startup_record(entry, trace, op, None)
        self.assertIsNone(result["started"])
        self.assertIn("no complete start-up trace", result["reason"])

    def test_the_table_has_a_row_per_point_with_the_margin_device(self):
        record = {"points": [self.record(id_tail=1e-3, vds_bias_p1=0.3, vdss_bias_p1=0.5, vce_sw_rn=0.2)
                             for _ in range(45)]}
        rows = bench.table(record).splitlines()
        self.assertEqual(len(rows), 47)
        self.assertIn("| tt | 27 | 1.80 | 1.000 | 2.060 | 2.060 | -200 (bias_p1) | 5.300 | 9.54 | outside model validity | — | op |", rows[2])
        json.dumps(record, allow_nan=False)


class CollectionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.stage = Path(tmp.name)
        self.design = bench.dut("bias")
        self.point = bench.Point("ss", -40, 1.62)
        self.pid = bench.point_id(self.point)
        self.ramp = bench.ramp_id(self.pid)
        self.values = values_for(self.design, enable=self.point.vdd_v)
        self.labels = bench.op_probes(self.design)[1]
        self.startup_id = bench.startup_id(self.point, False)
        self.manifest = {
            "dut": "bias", "op_columns": ["scale", *self.labels], "op_points": [self.pid],
            "startup": [], "startup_control": None, "enable": {}, "corner_box": {},
            "netlist": {"sha256": "sha256:" + bench.hashlib.sha256(b"* dut\n").hexdigest()},
            "lo_common_mode_rule": bench.LO_CM_RULE, "pins": {}, "pinned_ngspice_major": "46",
            "crosscheck_points": [self.pid], "command": "fixture", "engine_version": "47",
        }
        self.manifest["deck_sha256"] = {}
        entries = []
        for unit in (self.pid, self.ramp, self.startup_id):
            path = self.stage / f"{unit}.cir"
            path.write_text(f"* {unit}\n.include {bench.unit_netlist(unit)}\n.temp {self.point.temp_c}\n")
            self.manifest["deck_sha256"][unit] = bench.sha256(path)
            entries.append({"id": unit, "deck": path.name, "outputs": [f"out/{unit}.dat"]})
        (self.stage / "request.json").write_text(json.dumps({"decks": entries}))
        (self.stage / "manifest.json").write_text(json.dumps(self.manifest))
        (self.stage / "mixer.spice").write_text("* dut\n")

    def data(self, time, **overrides):
        values = {**self.values, **overrides}
        return [time, *(values[label] for label in self.labels)]

    def run_output(self, tag, unit, rows, *, status="pass", reported_hash=None):
        outdir = self.stage / ("out" + tag)
        rel = f"out/{unit}.dat"
        path = outdir / unit / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(" ".join(map(str, row)) for row in rows) + "\n")
        deck = self.stage / f"{unit}.cir"
        netlist = bench.unit_netlist(unit)
        return {"id": unit, "deck": deck.name, "deck_sha256": bench.sha256(deck), "status": status,
                "include_sha256": {netlist: bench.sha256(self.stage / netlist)},
                "exit_code": 0, "timed_out": False, "duration_s": 0.25,
                "outputs": [rel], "output_sha256": {rel: reported_hash or bench.sha256(path)}}

    def report(self, tag, units, version="47", backend="batch"):
        path = self.stage / f"report{tag}.json"
        path.write_text(json.dumps({"backend": backend, "environment": {"engine": "ngspice", "engine_version": version},
                                    "units": [{"engine_version": version, **u} for u in units]}))
        return str(path)

    def collect(self, reports):
        self.collection = bench.RunCollection(self.stage, self.manifest)
        runs = self.collection.load_runs(reports, backend="batch", version=self.manifest["engine_version"])
        return self.collection.collect(self.manifest, runs)

    def test_fleet_and_followup_read_only_their_paired_outputs(self):
        first = self.report("", [self.run_output("", self.pid, [self.data(1, id_tail=0.0047)])])
        self.report("-crosscheck", [self.run_output("-crosscheck", self.pid, [self.data(1, id_tail=0.009)])], "46", "local")
        rows, _, _ = self.collect(first)
        self.assertEqual(rows[self.pid]["tail"]["id_a"], 0.0047)
        self.assertEqual(rows[self.pid]["source"]["report"], "report.json")
        self.assertEqual(rows[self.pid]["source"]["report_sha256"], bench.sha256(first))
        follow = self.report("-retry", [self.run_output("-retry", self.pid, [self.data(1, id_tail=0.0048)])])
        rows, _, _ = self.collect(",".join((first, follow)))
        self.assertEqual(rows[self.pid]["tail"]["id_a"], 0.0048)
        self.assertEqual(rows[self.pid]["source"]["report"], "report-retry.json")
        comparison = bench.crosscheck_block(self.collection, rows, self.manifest)
        self.assertEqual([p["id"] for p in comparison["points"]], [self.pid])
        self.assertEqual(comparison["points"][0]["tail"]["pinned_a"], 0.009)

    def test_parse_refuses_to_treat_the_pinned_rerun_as_a_fleet_followup(self):
        op = self.run_output("", self.pid, [self.data(1)])
        report = self.report("", [op])
        local = self.run_output("-crosscheck", self.pid, [self.data(1)])
        crosscheck = self.report("-crosscheck", [local], "46", "local")
        with self.assertRaisesRegex(SystemExit, "expected batch backend"):
            bench.main(["parse", "--dut", "bias", "--stage", str(self.stage),
                        "--report", ",".join((report, crosscheck))])

    def test_backend_is_checked_even_when_both_engines_match(self):
        (self.stage / "manifest.json").write_text(json.dumps({**self.manifest, "pinned_ngspice_major": "47"}))
        for grid_backend, check_backend in [("local", "local"), ("batch", "batch"), ("batch", "local")]:
            with self.subTest(grid=grid_backend, crosscheck=check_backend):
                grid = self.report("", [self.run_output("", self.pid, [self.data(1)])], backend=grid_backend)
                self.report("-crosscheck", [self.run_output("-crosscheck", self.pid, [self.data(1)])],
                            backend=check_backend)
                output = self.stage / "comparison.json"
                args = ["parse", "--dut", "bias", "--stage", str(self.stage), "--report", grid, "--record", str(output)]
                if grid_backend == "batch" and check_backend == "local":
                    with contextlib.redirect_stdout(io.StringIO()):
                        self.assertEqual(bench.main(args), 0)
                    self.assertEqual(json.loads(output.read_text())["crosscheck"]["max_relative_current_difference"], 0)
                else:
                    with self.assertRaisesRegex(SystemExit, "backend"):
                        bench.main(args)
                    self.assertFalse(output.exists())

    def test_both_runs_must_match_the_staged_deck_bytes(self):
        for tag in ("", "-crosscheck"):
            with self.subTest(tag=tag):
                fleet = self.run_output("", self.pid, [self.data(1)])
                local = self.run_output("-crosscheck", self.pid, [self.data(1)])
                (fleet if tag == "" else local)["deck_sha256"] = "0" * 64
                grid = self.report("", [fleet])
                self.report("-crosscheck", [local], "46", "local")
                output = self.stage / "comparison.json"
                with self.assertRaisesRegex(SystemExit, "deck_sha256"):
                    bench.main(["parse", "--dut", "bias", "--stage", str(self.stage),
                                "--report", grid, "--record", str(output)])
                self.assertFalse(output.exists())

    def test_reused_output_directory_and_hardlinked_readings_are_rejected(self):
        grid = self.report("", [self.run_output("", self.pid, [self.data(1)])])
        self.report("-crosscheck", [self.run_output("-crosscheck", self.pid, [self.data(1)])], "46", "local")
        directory_alias = self.stage / "alias"
        directory_alias.symlink_to(self.stage / "out-crosscheck", target_is_directory=True)
        output = self.stage / "comparison.json"
        args = ["parse", "--dut", "bias", "--stage", str(self.stage), "--report", grid, "--record", str(output)]
        with self.assertRaisesRegex(SystemExit, "reused output directory"):
            bench.main(args + ["--outdir", str(directory_alias)])
        rel = Path(self.pid, "out", f"{self.pid}.dat")
        local = self.stage / "out-crosscheck" / rel
        local.unlink()
        local.hardlink_to(self.stage / "out" / rel)
        with self.assertRaisesRegex(SystemExit, "reuses an output"):
            bench.main(args)
        self.assertFalse(output.exists())

    def test_an_archived_gzipped_output_reads_like_the_plain_bytes(self):
        unit = self.run_output("", self.pid, [self.data(1)])
        plain = self.stage / "out" / self.pid / "out" / f"{self.pid}.dat"
        rows, _, _ = self.collect(self.report("", [unit]))
        self.assertEqual(rows[self.pid]["source"]["output_sha256"], bench.hashlib.sha256(plain.read_bytes()).hexdigest())
        plain.write_bytes(bench.gzip.compress(plain.read_bytes(), mtime=0))
        plain.rename(plain.with_name(plain.name + ".gz"))
        rows, missing, _ = self.collect(self.report("", [unit]))
        self.assertEqual(missing, [])
        self.assertEqual(rows[self.pid]["tail"]["id_a"], self.values["id_tail"])
        self.assertEqual(rows[self.pid]["source"]["output_sha256"], unit["output_sha256"][f"out/{self.pid}.dat"])

    def test_an_archive_reproduces_its_record_once_the_circuit_is_restaged(self):
        grid = self.report("", [self.run_output("", self.pid, [self.data(1)])])
        self.report("-crosscheck", [self.run_output("-crosscheck", self.pid, [self.data(1, id_tail=0.009)])], "46", "local")
        request = json.loads((self.stage / "request.json").read_text())
        (self.stage / "request-crosscheck.json").write_text(json.dumps(
            {"backend": "local", "engine_version": "46", "decks": request["decks"][:1]}))
        record = self.stage / "record.json"
        evidence = self.stage / "evidence"
        again = self.stage / "again.json"
        commands = [["parse", "--dut", "bias", "--stage", str(self.stage), "--report", grid, "--record", str(record)],
                    ["archive", "--dut", "bias", "--stage", str(self.stage), "--record", str(record), "--dest", str(evidence)]]
        with mock.patch.object(bench, "ARCHIVE_GZIP_BYTES", 10), contextlib.redirect_stdout(io.StringIO()):
            for command in commands:
                self.assertEqual(bench.main(command), 0)
        self.assertFalse((evidence / "out" / self.pid / "out" / f"{self.pid}.dat").exists())
        self.assertTrue((evidence / "out" / self.pid / "out" / f"{self.pid}.dat.gz").is_file())
        self.assertTrue((evidence / "request-crosscheck.json").is_file())
        self.assertFalse((evidence / "out" / self.ramp).exists())
        self.assertEqual(sorted(p.name for p in evidence.glob("*.cir")), sorted(f"{u}.cir" for u in self.manifest["deck_sha256"]))
        bench.shutil.copyfile(self.stage / "mixer.spice", evidence / "mixer.spice")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(bench.main(["parse", "--dut", "bias", "--stage", str(evidence),
                                         "--report", str(evidence / "report.json"), "--record", str(again)]), 0)
        original, copied = json.loads(record.read_text()), json.loads(again.read_text())
        self.assertEqual(copied["points"], original["points"])
        self.assertEqual(copied["crosscheck"]["points"], original["crosscheck"]["points"])
        with self.assertRaisesRegex(SystemExit, "written once"):
            bench.main(commands[1])

    def retry_record(self):
        first = self.report("", [self.run_output("", self.pid, [self.data(1, id_tail=0.0047)])])
        retry = self.report("-retry", [self.run_output("-retry", self.pid, [self.data(1, id_tail=0.0048)])])
        unit = bench.load_json(retry)["units"][0]
        completion = {"key": {"engine": "ngspice", "engine_version": "47", "deck_sha256": unit["deck_sha256"]},
                      "result": unit, "output_sha256": unit["output_sha256"]}
        (self.stage / "out-retry" / self.pid / "unit.json").write_text(json.dumps(completion))
        self.record = self.stage / "retry.json"
        self.evidence = self.stage / "evidence"
        with contextlib.redirect_stdout(io.StringIO()):
            bench.main(["followup", "--dut", "bias", "--stage", str(self.stage),
                        "--decks", self.pid, "--tag", "retry"])
            self.assertEqual(bench.main(["parse", "--dut", "bias", "--stage", str(self.stage),
                                         "--report", f"{first},{retry}", "--record", str(self.record)]), 0)
        return ["archive", "--dut", "bias", "--stage", str(self.stage),
                "--record", str(self.record), "--dest", str(self.evidence)]

    def test_archive_replays_the_selected_retry_from_its_own_directory(self):
        command = self.retry_record()
        original = bench.load_json(self.record)
        self.assertEqual(original["points"][0]["tail"]["id_a"], 0.0048)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(bench.main(command), 0)
        for name in ("report.json", "request.json", "report-retry.json", "request-retry.json",
                     f"out-retry/{self.pid}/unit.json"):
            self.assertEqual((self.evidence / name).read_bytes(), (self.stage / name).read_bytes())
        self.assertFalse((self.evidence / "out" / self.pid).exists())
        bench.shutil.copyfile(self.stage / "mixer.spice", self.evidence / "mixer.spice")
        reports = ",".join(str(self.evidence / job["report"]) for job in original["environment"]["fleet_jobs"])
        again = self.stage / "again.json"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(bench.main(["parse", "--dut", "bias", "--stage", str(self.evidence),
                                         "--report", reports, "--record", str(again)]), 0)
        self.assertEqual(bench.load_json(again)["points"], original["points"])

    def test_archive_rejects_missing_or_changed_evidence_without_publishing(self):
        command = self.retry_record()
        for name in ("report.json", "report-retry.json", "request-retry.json",
                     f"out-retry/{self.pid}/out/{self.pid}.dat"):
            path = self.stage / name
            saved = path.read_bytes()
            with self.subTest(missing=name):
                path.unlink()
                with self.assertRaises(SystemExit):
                    bench.main(command)
                self.assertFalse(self.evidence.exists())
            with self.subTest(changed=name):
                # Whitespace preserves the values, but changes the report or output digest.
                if name.startswith("request"):
                    path.write_text(json.dumps({**json.loads(saved), "backend": "local"}))
                else:
                    path.write_bytes(saved + b" ")
                with self.assertRaises(SystemExit):
                    bench.main(command)
                self.assertFalse(self.evidence.exists())
            path.write_bytes(saved)

    def test_archive_checks_the_record_against_the_copied_outputs(self):
        command = self.retry_record()
        record = bench.load_json(self.record)
        record["points"][0]["tail"]["id_a"] = 0.0047
        self.record.write_text(json.dumps(record))
        with self.assertRaisesRegex(SystemExit, "does not reproduce"):
            bench.main(command)
        self.assertFalse(self.evidence.exists())

    def test_archive_rejects_unresolved_reports_and_unsafe_path_components(self):
        command = self.retry_record()
        original = self.record.read_text()
        for field, value in (("report", "../report.json"), ("report", str(self.stage / "report-retry.json")),
                             ("unit", ".."), ("unit", "sub/unit"), ("unit", str(self.stage / "outside"))):
            with self.subTest(field=field, value=value):
                record = json.loads(original)
                record["points"][0]["source"][field] = value
                if field == "report":
                    record["environment"]["fleet_jobs"][1]["report"] = value
                self.record.write_text(json.dumps(record))
                with self.assertRaisesRegex(SystemExit, "invalid archive name"):
                    bench.main(command)
                self.assertFalse(self.evidence.exists())
                self.assertFalse((self.stage / "outside").exists())
        record = json.loads(original)
        record["points"][0]["source"]["report"] = "report-unknown.json"
        self.record.write_text(json.dumps(record))
        with self.assertRaisesRegex(SystemExit, "unresolved reading"):
            bench.main(command)
        self.assertFalse(self.evidence.exists())

    def test_collected_deck_copy_must_match_its_report(self):
        unit = self.run_output("", self.pid, [self.data(1)])
        (self.stage / "out" / self.pid / unit["deck"]).write_text("* different run")
        with self.assertRaisesRegex(SystemExit, "does not match collected"):
            self.collect(self.report("", [unit]))

    def test_a_changed_included_circuit_is_not_published_under_the_manifest_hash(self):
        unit = self.run_output("", self.pid, [self.data(1)])
        report = self.report("", [unit])
        output = self.stage / "record.json"
        args = ["parse", "--dut", "bias", "--stage", str(self.stage), "--report", report, "--record", str(output)]
        other = bench.hashlib.sha256(b"* other\n").hexdigest()
        unit_dir = self.stage / "out" / self.pid
        # The staged circuit, before the run and when collecting.
        (self.stage / "mixer.spice").write_text("* other\n")
        for command in (args, ["verify", "--stage", str(self.stage)]):
            with self.assertRaisesRegex(SystemExit, "staged mixer.spice"):
                bench.main(command)
        (self.stage / "mixer.spice").write_text("* dut\n")
        # The run's own copy, then its reported digests (report row or unit.json).
        (unit_dir / "mixer.spice").write_text("* other\n")
        with self.assertRaisesRegex(SystemExit, "collected mixer.spice"):
            bench.main(args)
        (unit_dir / "mixer.spice").unlink()
        self.report("", [{**unit, "include_sha256": {"mixer.spice": other}}])
        with self.assertRaisesRegex(SystemExit, "do not match the manifest: mixer.spice"):
            bench.main(args)
        self.report("", [{**unit, "include_sha256": None}])
        (unit_dir / "unit.json").write_text(json.dumps({"key": {"includes": {"mixer.spice": other}}}))
        with self.assertRaisesRegex(SystemExit, "do not match the manifest: mixer.spice"):
            bench.main(args)
        self.assertFalse(output.exists())

    def test_a_unit_that_included_another_file_or_reports_none_is_refused(self):
        unit = self.run_output("", self.pid, [self.data(1)])
        good = unit["include_sha256"]["mixer.spice"]
        # A trial copy under another name, beside or instead of the circuit; then no digests at all.
        for includes, message in [({"trial.spice": "0" * 64}, "mixer.spice, trial.spice"),
                                  ({"mixer.spice": good, "trial.spice": "0" * 64}, "trial.spice"),
                                  (None, "unverified")]:
            with self.subTest(includes=includes):
                with self.assertRaisesRegex(SystemExit, message):
                    self.collect(self.report("", [{**unit, "include_sha256": includes}]))
        deck = self.stage / unit["deck"]
        deck.write_text(".include trial.spice\n")
        with self.assertRaisesRegex(SystemExit, "render-time deck_sha256"):
            bench.main(["verify", "--stage", str(self.stage)])

    def test_the_no_start_control_must_have_run_the_stripped_circuit(self):
        (self.stage / "mixer-nostartup.spice").write_text("* control\n")
        self.manifest["startup_control"] = {"sha256": bench.sha256(self.stage / "mixer-nostartup.spice")}
        unit = self.run_output("", self.startup_id, [self.data(1)])
        unit["include_sha256"] = {"mixer.spice": bench.sha256(self.stage / "mixer.spice")}
        collection = bench.RunCollection(self.stage, self.manifest)
        with self.assertRaisesRegex(SystemExit, "mixer-nostartup.spice, mixer.spice"):
            collection.check_run_inputs(unit, self.startup_id, self.stage / "out" / self.startup_id, "run")

    def test_an_output_differing_from_its_completion_record_is_refused(self):
        unit = self.run_output("", self.pid, [self.data(1)])
        rel = f"out/{self.pid}.dat"
        record = self.stage / "out" / self.pid / "unit.json"
        completion = {"key": {"engine": "ngspice", "engine_version": "47", "deck_sha256": unit["deck_sha256"]},
                      "result": {**unit, "engine_version": "47"}, "output_sha256": dict(unit["output_sha256"])}
        record.write_text(json.dumps(completion))
        rows, _, _ = self.collect(self.report("", [unit]))
        self.assertIn(self.pid, rows)
        completion["output_sha256"][rel] = "0" * 64
        record.write_text(json.dumps(completion))
        with self.assertRaisesRegex(SystemExit, "unit.json"):
            self.collect(self.report("", [unit]))

    def test_same_engine_requires_matching_run_metadata_and_a_report_output_digest(self):
        unit = self.run_output("", self.pid, [self.data(1)])
        directory = self.stage / "out" / self.pid
        completion = {"key": {"engine": "ngspice", "engine_version": "47", "deck_sha256": unit["deck_sha256"]},
                      "result": {**unit, "engine_version": "47"}, "output_sha256": unit["output_sha256"]}
        (directory / "unit.json").write_text(json.dumps(completion))
        for duration, message in [(unit["duration_s"] + 1, "result differs"),
                                  (unit["duration_s"], "no output digest")]:
            report = self.report("", [{**unit, "duration_s": duration, "output_sha256": None}])
            with self.subTest(duration=duration), self.assertRaisesRegex(SystemExit, message):
                self.collect(report)

    def test_changed_temperature_is_refused_before_submission_or_collection(self):
        unit = self.run_output("", self.pid, [self.data(1)])
        path = self.stage / unit["deck"]
        path.write_text(path.read_text().replace(".temp -40", ".temp 125"))
        report = self.report("", [{**unit, "deck_sha256": bench.sha256(path)}])
        record = self.stage / "record.json"
        for args in [["verify", "--stage", str(self.stage)],
                     ["crosscheck", "--dut", "bias", "--stage", str(self.stage)],
                     ["parse", "--dut", "bias", "--stage", str(self.stage), "--report", report,
                      "--record", str(record)]]:
            with self.subTest(command=args[0]), self.assertRaisesRegex(SystemExit, "render-time deck_sha256"):
                bench.main(args)
        self.assertFalse(record.exists())

    def test_retries_refuse_a_legacy_stage_and_do_not_overwrite_a_changed_ramp(self):
        path = self.stage / "manifest.json"
        old_manifest = dict(self.manifest)
        del old_manifest["deck_sha256"]
        path.write_text(json.dumps(old_manifest))
        with self.assertRaisesRegex(SystemExit, "render a fresh stage"):
            bench.main(["verify", "--stage", str(self.stage)])
        path.write_text(json.dumps(self.manifest))
        ramp = self.stage / f"{self.ramp}.cir"
        old_ramp = "* archived ramp without saved device histories\n"
        ramp.write_text(old_ramp)
        for command, args in [("fallback", ["--points", self.pid]),
                              ("followup", ["--decks", self.ramp, "--tag", "retry"])]:
            with self.subTest(command=command), self.assertRaisesRegex(SystemExit, "render-time deck_sha256"):
                bench.main([command, "--dut", "bias", "--stage", str(self.stage), *args])
            self.assertEqual(ramp.read_text(), old_ramp)

    def test_both_retry_commands_select_the_ramp_deck_and_only_an_override_changes_its_timeout(self):
        path = self.stage / "request.json"
        request = bench.load_json(path)
        for deck, timeout in zip(request["decks"], (60, 300, 900), strict=True):
            deck["timeout_s"] = timeout
        request["options"] = {"timeout_s": 60}
        path.write_text(json.dumps(request))
        original = path.read_bytes()
        rendered = next(deck for deck in request["decks"] if deck["id"] == self.ramp)
        self.assertEqual(rendered["timeout_s"], 300)
        for command, args, tag, timeout in [
                ("fallback", ["--points", self.pid], "fallback", 300),
                ("followup", ["--decks", self.ramp, "--tag", "retry"], "retry", 300),
                ("followup", ["--decks", self.ramp, "--tag", "longer", "--timeout-s", "1200"], "longer", 1200)]:
            with self.subTest(tag=tag):
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(bench.main([command, "--dut", "bias", "--stage", str(self.stage), *args]), 0)
                self.assertEqual(bench.load_json(self.stage / f"request-{tag}.json"),
                                 {**request, "decks": [{**rendered, "timeout_s": timeout}]})
                self.assertEqual(path.read_bytes(), original)

    def test_the_ramp_deck_saves_every_device_parameter_it_reads(self):
        for dut in ("fixed", "bias"):
            design = bench.dut(dut)
            deck, _ = bench.ramp_deck(bench.NOMINAL, design)
            save = next(line for line in deck.splitlines() if line.startswith("save all "))
            read = bench.re.findall(r"@[\w.]+\[\w+\]", " ".join(bench.op_probes(design)[0]))
            self.assertEqual(save.split()[2:], list(dict.fromkeys(read)))
            self.assertEqual(len(save.split()[2:]), 3 * len(design.hbts) + 2 * len(design.moss))
            self.assertLess(deck.index("\nsave all "), deck.index("\ntran "))

    def test_mismatched_engine_version_is_refused_for_each_backend(self):
        report = self.report("", [self.run_output("", self.pid, [self.data(1)])], version="46")
        with self.assertRaisesRegex(SystemExit, "expected ngspice 47 for batch"):
            self.collect(report)
        report = self.report("", [self.run_output("", self.pid, [self.data(1)])])
        rows, _, _ = self.collect(report)
        self.report("-crosscheck", [self.run_output("-crosscheck", self.pid, [self.data(1)])], "47", "local")
        with self.assertRaisesRegex(SystemExit, "expected ngspice 46 for local"):
            bench.crosscheck_block(self.collection, rows, self.manifest)

    def test_grid_rejects_mismatched_digest_and_wrong_enable(self):
        for kwargs, digest in [({}, "wrong hash"), ({"enable": 1.8}, None)]:
            unit = self.run_output("", self.pid, [self.data(1, **kwargs)], reported_hash=digest)
            report = self.report("", [unit])
            rows, missing, _ = self.collect(report)
            self.assertFalse(rows)
            self.assertEqual([p["id"] for p in missing], [self.pid])

    def test_supply_ramp_must_pass_reach_its_endpoint_and_settle(self):
        stop = bench.RAMP_TSTOP_S
        first, previous, last = self.data(0), self.data(stop - 5e-9), self.data(stop)
        op = self.run_output("", self.pid, [self.data(1)], status="error")
        for status, trace in [
            ("error", [first, previous, last]),
            ("pass", [first, self.data(2e-9)]),
            ("pass", [first, self.data(stop - 5e-9, isupply=float("nan")), last]),
            ("pass", [first, self.data(stop - 5e-9, isupply=0.002), last]),
        ]:
            with self.subTest(status=status, trace=trace):
                ramp = self.run_output("", self.ramp, trace, status=status)
                report = self.report("", [op, ramp])
                rows, missing, _ = self.collect(report)
                self.assertFalse(rows)
                self.assertEqual([p["id"] for p in missing], [self.pid])
        trace = [self.data(i * bench.RAMP_TSTEP_S) for i in range(8001)]
        supply_index = 1 + self.labels.index("isupply")
        for row in trace:
            fraction = max(0, (row[0] - 30e-6) / 10e-6)
            row[supply_index] = 4.5e-3 + fraction * 0.5e-3
        ramp = self.run_output("", self.ramp, trace)
        rows, missing, _ = self.collect(self.report("", [op, ramp]))
        self.assertFalse(rows)
        self.assertEqual([p["id"] for p in missing], [self.pid])
        for row in trace:
            row[supply_index] = 4.5e-3
        ramp = self.run_output("", self.ramp, trace)
        rows, missing, _ = self.collect(self.report("", [op, ramp]))
        self.assertFalse(missing)
        self.assertEqual(rows[self.pid]["source"]["unit"], self.ramp)
        self.assertTrue(rows[self.pid]["settled"])
        # A transient ``gmu`` jumps with the time step: it neither blocks the reading nor is published.
        gmu_index = 1 + self.labels.index("gmu_gm_p")
        for row in trace[-100:]:
            row[gmu_index] = 1.5e-6
        trace[-1][gmu_index] = 2.0e-6
        ramp = self.run_output("", self.ramp, trace)
        rows, missing, _ = self.collect(self.report("", [op, ramp]))
        self.assertFalse(missing)
        self.assertIsNone(rows[self.pid]["hbt"]["gm_p"]["gbc_over_gm"])

    def test_incomplete_startup_is_distinct_from_a_completed_no_start_control(self):
        startup = {"id": self.startup_id, "point": self.pid, "with_startup": False, "temp_c": -40,
                   "vdd_v": 1.62, "columns": ["scale", "ng_tail", "pg", "tail", "IF_P", "IF_N", "isupply"]}
        (self.stage / "mixer-nostartup.spice").write_text("* control\n")
        control = {"sha256": "sha256:" + bench.sha256(self.stage / "mixer-nostartup.spice")}
        (self.stage / "manifest.json").write_text(json.dumps(
            {**self.manifest, "startup": [startup], "startup_control": control}))
        op = self.run_output("", self.pid, [self.data(1)])
        off = [0.001, 1.62, 0.6, 1.62, 1.62, 0.0004]
        for i, (status, time, started) in enumerate([
            ("error", bench.STARTUP_TSTOP_S, None),
            ("pass", 3e-6, None),
            ("pass", bench.STARTUP_TSTOP_S, False),
        ]):
            trace = [[i * bench.STARTUP_TSTEP_S, *off] for i in range(round(time / bench.STARTUP_TSTEP_S) + 1)]
            unit = self.run_output("", self.startup_id, trace, status=status)
            report = self.report("", [op, unit])
            record = self.stage / f"record-{i}.json"
            with contextlib.redirect_stdout(io.StringIO()):
                rc = bench.main(["parse", "--dut", "bias", "--stage", str(self.stage),
                                 "--report", report, "--record", str(record)])
            self.assertEqual(rc, int(started is None))
            self.assertIs(json.loads(record.read_text())["startup"][0]["started"], started)


@unittest.skipUnless(os.environ.get("PDK_ROOT") and os.environ.get("NGSPICE"),
                     "needs the pinned PDK and ngspice (PDK_ROOT, NGSPICE)")
class SimulatorRampTests(unittest.TestCase):
    @unittest.skipUnless(bench.shutil.which("klt"), "needs KLT to replay the archived deck")
    def test_local_ramp_completion_cannot_be_attributed_to_the_archived_fleet_job(self):
        archive = SIM / "dc-pvt/records/2026-12-28T041700Z-dc-pvt-fixed"
        uid = "ramp_ss_027c_1800mv"
        report = archive / "report-f1.json"
        unit = next(row for row in bench.load_json(report)["units"] if row["id"] == uid)
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            pins = bench.pinned_inputs(tmp)
            circuit = stage / "mixer.spice"
            bench.shutil.copyfile(bench.FIXED_NETLIST, circuit)
            deck = stage / unit["deck"]
            bench.shutil.copyfile(archive / "decks" / deck.name, deck)
            # Reproduce the legacy deck bytes to isolate the completion check.
            manifest = {"netlist": {"sha256": bench.sha256(circuit)}, "pins": pins,
                        "startup_control": None, "deck_sha256": {uid: bench.sha256(deck)}}
            binary = os.environ["NGSPICE"]
            bench.runner.require_pinned_ngspice(binary, "archived ramp replay")
            request = {"engine": "ngspice", "engine_version": "46", "backend": "local",
                       "options": {"ngspice_binary": binary}, "decks": [{
                           "id": uid, "deck": deck.name, "outputs": unit["outputs"], "timeout_s": 120}]}
            path = stage / "request.json"
            path.write_text(json.dumps(request))
            out = stage / "out-local"
            bench.subprocess.run(["klt", "sim", path, "-o", out, "--backend", "local", "--format", "json"],
                                 check=True, capture_output=True, timeout=180,
                                 env={**os.environ, "OMP_THREAD_LIMIT": "1"})
            completion = bench.load_json(out / uid / "unit.json")
            self.assertEqual(str(completion["key"]["engine_version"]), "46")
            self.assertTrue((out / uid / unit["outputs"][0]).is_file())
            collection = bench.RunCollection(tmp, manifest)
            runs = collection.load_runs(str(report), backend="batch", version="47", output_dirs=str(out))
            with self.assertRaisesRegex(SystemExit, "unit.json engine differs from report"):
                collection.unit_rows({uid: (unit, runs[0])}, uid, len(bench.op_probes(bench.dut("fixed"))[1]) + 1)

    def test_saved_device_parameters_have_a_history_in_the_ramp_output(self):
        design = bench.dut("bias")
        deck, unit = bench.ramp_deck(bench.Point("ss", 27, 1.8), design)
        short = deck.replace(f"tran {bench.RAMP_TSTEP_S:g} {bench.RAMP_TSTOP_S:g} uic", "tran 5e-09 2e-07 uic")
        self.assertNotEqual(short, deck)
        with tempfile.TemporaryDirectory() as tmp:
            bench.pinned_inputs(tmp)
            bench.shutil.copyfile(design.netlist_path, os.path.join(tmp, "mixer.spice"))
            os.mkdir(os.path.join(tmp, "out"))
            Path(tmp, "ramp.cir").write_text(short)
            bench.subprocess.run([os.environ["NGSPICE"], "-b", "ramp.cir"], cwd=tmp, check=True,
                                 capture_output=True, timeout=240)
            rows = [[float(v) for v in line.split()] for line in Path(tmp, f"out/{unit}.dat").read_text().splitlines()]
        labels = ["scale", *bench.op_probes(design)[1]]
        for label in ("id_tail", "gm_gm_p", "gmu_gm_p"):
            column = labels.index(label)
            self.assertNotEqual(rows[0][column], rows[-1][column], label)


class RenderingTests(unittest.TestCase):
    def test_the_stage_layout_pins_every_model_file_and_osdi_binary_beside_the_decks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stage = root / "stage"
            pdk = root / "pdk"
            rel = Path("libs.tech/ngspice/models")
            model_dir = pdk / "ihp-sg13g2" / rel
            osdi_dir = root / "osdi"
            model_dir.mkdir(parents=True)
            osdi_dir.mkdir()
            libraries = {}
            for name in ("cornerHBT.lib", "cornerMOSlv.lib", "cornerRES.lib", "cornerCAP.lib"):
                path = model_dir / name
                path.write_text(f"* fixture {name}\n")
                libraries[str(rel / name)] = bench.sha256(path)
            binaries = {}
            for name in ("psp103.osdi", "r3_cmc.osdi"):
                path = osdi_dir / name
                path.write_bytes(name.encode())
                binaries[name] = bench.sha256(path)
            artifact = root / "pdk-artifact.json"
            artifact.write_text(json.dumps({"install_subtree": "ihp-sg13g2", "upstream": {"tag": "fixture"},
                                           "files": {}, "profiles": {"mixer": {"files": libraries}}}))
            toolchain = root / "toolchain.json"
            toolchain.write_text(json.dumps({"ngspice": {"major": 49}, "mixer_osdi": {"files": binaries}}))
            with (mock.patch.dict(os.environ, {"PDK_ROOT": str(pdk)}),
                  mock.patch.multiple(bench, PDK_ARTIFACT=artifact, OSDI_DIR=osdi_dir),
                  mock.patch.object(bench.runner, "TOOLCHAIN_MANIFEST", toolchain),
                  contextlib.redirect_stdout(io.StringIO())):
                self.assertEqual(bench.main(["render", "--dut", "fixed", "--stage", str(stage),
                                             "--engine-version", "47"]), 0)
            request = json.loads((stage / "request.json").read_text())
            self.assertEqual(request["backend"], "batch")
            self.assertEqual(request["engine_version"], "47")
            self.assertEqual(request["models"], {"pdk": "ihp-sg13g2"})
            ids = [d["id"] for d in request["decks"]]
            self.assertEqual(len(ids), 91)
            self.assertEqual(len(set(ids)), len(ids))
            self.assertEqual(sum(i.startswith("ramp_") for i in ids), 45)
            self.assertIn("off_tt_027c_1800mv", ids)
            manifest = json.loads((stage / "manifest.json").read_text())
            self.assertEqual(manifest["pinned_ngspice_major"], "49")
            self.assertEqual(manifest["engine_version"], "47")
            self.assertEqual(len(manifest["pins"]["files"]), 6)
            for pin in manifest["pins"]["files"]:
                self.assertEqual(bench.sha256(stage / pin["name"]), pin["sha256"])
            self.assertEqual(sorted(os.listdir(os.path.join(stage, "models"))), sorted(
                os.path.basename(f["name"]) for f in manifest["pins"]["files"] if f["kind"] == "library"))
            self.assertEqual(sorted(os.listdir(os.path.join(stage, "osdi"))), ["psp103.osdi", "r3_cmc.osdi"])
            self.assertTrue(all(d["outputs"] == [f"out/{d['id']}.dat"] for d in request["decks"]))


if __name__ == "__main__":
    unittest.main()
