"""Run the nominal, enabled mixer operating point with zero RF and LO tones."""

import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from design.generate import HBTS, NETLIST, PORTS, check_netlist
from sim.bench.runner import ngspice_command, require_pinned_ngspice
from sim.tools.verify_pdk import sha256


def voltage(node):
    if node == "VSS":
        return "0"
    prefix = "" if node in PORTS.split() else "xdut."
    return f"v({prefix}{node})"


def deck():
    # wrdata emits a scale column followed by these three columns per HBT.
    probes = []
    for name, collector, base, emitter, nx in HBTS:
        probes.extend([
            f"({voltage(collector)}-{voltage(emitter)})",
            f"({voltage(base)}-{voltage(emitter)})",
            f"(@q.xdut.x{name}.qnpn13g2[ic]/{nx})",
        ])
    return f"""SG13G2 mixer DC smoke
.lib models/cornerHBT.lib hbt_typ
.lib models/cornerMOSlv.lib mos_tt
.lib models/cornerRES.lib res_typ
.lib models/cornerCAP.lib cap_typ
.include mixer.spice
.temp 27
Vsupply VDD 0 1.80
Venable VBIAS_EN 0 0.34
Rsource RF 0 50
Vlo locm 0 1.74
Rlo_p locm LO_P 50
Rlo_n locm LO_N 50
Rload IF_P IF_N 1k
Cload IF_P IF_N 2p
Xdut RF LO_P LO_N IF_P IF_N VBIAS_EN VDD 0 sg13g2_mixer
.control
pre_osdi osdi/psp103.osdi
pre_osdi osdi/r3_cmc.osdi
op
set wr_singlescale
set numdgt=12
wrdata bias.dat {' '.join(probes)} v(IF_P) v(IF_N) v(xdut.tail) @n.xdut.xtail.nsg13_lv_nmos[vdss] @n.xdut.xtail.nsg13_lv_nmos[ide]
quit
.endc
.end
"""


def report(values):
    if len(values) != 1 + 3 * len(HBTS) + 5 or not all(map(math.isfinite, values)):
        raise SystemExit("incomplete or non-finite operating point")
    print("hbt_typ / mos_tt / res_typ / cap_typ, 27 C, 1.80 V, RF and LO undriven")
    print("HBT      Nx   Vce [V]   Vbe [V]   Ic/Nx [mA]   intended DC state")
    failed = False
    currents = []
    for i, (name, _, _, _, nx) in enumerate(HBTS):
        start = 1 + 3 * i
        vce, vbe, density = values[start:start + 3]
        state = "amplifying" if name.startswith("gm_") else "sharing LO current"
        model_ok = (1 <= nx <= 10 and 0.4 <= vce <= 2.0
                    and 0.65 <= vbe <= 0.96 and density < 0.003)
        active = density > 0.00005 and vce >= vbe  # conducting, reverse-biased B-C
        faults = []
        if not model_ok:
            faults.append("outside model validity")
        if vce > 1.6:
            faults.append("above Vce reliability limit")
        if not active:
            faults.append("outside intended bias")
        print(f"{name:7} {nx:3} {vce:9.5f} {vbe:9.5f} {density*1000:12.5f}   "
              f"{state}  {'; '.join(faults) or 'OK'}")
        failed |= bool(faults)
        currents.append(density * nx)
    # Equal LO base voltages steer half of each RF leg into either output.
    for group in (currents[:2], currents[2:]):
        if max(group) - min(group) > 0.01 * max(group):
            print("FAIL: nominal branch currents differ by more than 1%")
            failed = True
    if_p, if_n, vds, vdss, tail_current = values[-5:]
    print(f"IF_P={if_p:.5f} V  IF_N={if_n:.5f} V")
    print(f"Tail sink: Vds={vds:.5f} V  PSP Vdss={vdss:.5f} V  "
          f"Id={tail_current * 1000:.5f} mA")
    if vds < vdss or tail_current <= 0:
        print("FAIL: enabled tail sink lacks saturation headroom or drain current")
        failed = True
    if abs(if_p - if_n) > 0.001:
        print("FAIL: nominal differential IF offset exceeds 1 mV")
        failed = True
    if failed:
        raise SystemExit(1)


def main():
    check_netlist()
    if not os.environ.get("PDK_ROOT"):
        raise SystemExit("set PDK_ROOT to the directory containing ihp-sg13g2/")
    pdk = Path(os.environ["PDK_ROOT"]).resolve()
    subprocess.run([sys.executable, "-I", ROOT / "sim/tools/verify_pdk.py",
                    "--pdk-root", pdk, "--profile", "mixer"], check=True)
    tech = pdk / "ihp-sg13g2/libs.tech/ngspice"
    osdi = ROOT / ".tools/mixer-osdi"
    pins = json.loads((ROOT / "sim/toolchain.json").read_text())["mixer_osdi"]["files"]
    for name, expected in pins.items():
        binary = osdi / name
        if not binary.is_file() or sha256(binary) != expected:
            raise SystemExit(f"missing or mismatched OSDI artifact: {binary}")
    ngspice = ngspice_command(os.environ.get("NGSPICE", "ngspice"))
    print(require_pinned_ngspice(ngspice, "mixer DC smoke"), flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "models").symlink_to(tech / "models", target_is_directory=True)
        (work / "osdi").symlink_to(osdi, target_is_directory=True)
        (work / "mixer.spice").symlink_to(NETLIST)
        (work / "dc.cir").write_text(deck())
        sim = subprocess.run([ngspice, "-n", "-b", "dc.cir"], cwd=work,
                             capture_output=True, text=True, timeout=60)
        output = work / "bias.dat"
        log = sim.stdout + sim.stderr
        if sim.returncode or "error" in log.lower() or not output.is_file():
            raise SystemExit(log or "ngspice did not produce an operating point")
        report([float(field) for field in output.read_text().split()])


if __name__ == "__main__":
    main()
