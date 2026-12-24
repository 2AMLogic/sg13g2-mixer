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
from design.generate import HBTS, MOSS, NETLIST, PORTS, VBIAS_EN_V, check_netlist, mos_probe
from sim.bench.runner import ngspice_command, require_pinned_ngspice
from sim.tools.verify_pdk import sha256

# A conducting base-collector junction is a saturated device. The junction's
# own small-signal conductance (VBIC gmu) below this fraction of the device
# transconductance means it carries no current: the device is forward active.
GBC_OVER_GM_MAX = 1e-3


def voltage(node):
    if node == "VSS":
        return "0"
    prefix = "" if node in PORTS.split() else "xdut."
    return f"v({prefix}{node})"


def deck():
    # wrdata emits a scale column followed by these columns: five per HBT
    # (vce, vbe, ic/Nx, gm, gmu), then the IF pins, then three per MOS device
    # (headroom, PSP vdss, drain current).
    probes = []
    for name, collector, base, emitter, nx in HBTS:
        probes.extend([
            f"({voltage(collector)}-{voltage(emitter)})",
            f"({voltage(base)}-{voltage(emitter)})",
            f"(@q.xdut.x{name}.qnpn13g2[ic]/{nx})",
            f"(@q.xdut.x{name}.qnpn13g2[gm])",
            f"(@q.xdut.x{name}.qnpn13g2[gmu])",
        ])
    probes.extend(["v(IF_P)", "v(IF_N)"])
    for name, _, _, head, foot in MOSS:
        probes.extend([f"({voltage(head)}-{voltage(foot)})",
                       f"({mos_probe(name, 'vdss')})",
                       f"({mos_probe(name, 'ide')})"])
    return f"""SG13G2 mixer DC smoke
.lib models/cornerHBT.lib hbt_typ
.lib models/cornerMOSlv.lib mos_tt
.lib models/cornerRES.lib res_typ
.lib models/cornerCAP.lib cap_typ
.include mixer.spice
.temp 27
Vsupply VDD 0 1.80
Venable VBIAS_EN 0 {VBIAS_EN_V}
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
wrdata bias.dat {' '.join(probes)}
quit
.endc
.end
"""


def report(values):
    if len(values) != 3 + 5 * len(HBTS) + 3 * len(MOSS) or not all(map(math.isfinite, values)):
        raise SystemExit("incomplete or non-finite operating point")
    print("hbt_typ / mos_tt / res_typ / cap_typ, 27 C, 1.80 V, RF and LO undriven")
    print("HBT      Nx   Vce [V]   Vbe [V]   Ic/Nx [mA]   Gbc/Gm      intended DC state")
    failed = False
    currents = []
    for i, (name, _, _, _, nx) in enumerate(HBTS):
        start = 1 + 5 * i
        vce, vbe, density, gm, gbc = values[start:start + 5]
        state = "amplifying" if name.startswith("gm_") else "sharing LO current"
        model_ok = (1 <= nx <= 10 and 0.4 <= vce <= 2.0
                    and 0.65 <= vbe <= 0.96 and density < 0.003)
        junction_ok = gm > 0 and gbc <= GBC_OVER_GM_MAX * gm
        active = density > 0.00005 and junction_ok  # conducting, B-C junction carrying no current
        faults = []
        if not model_ok:
            faults.append("outside model validity")
        if vce > 1.6:
            faults.append("above Vce reliability limit")
        if not active:
            faults.append("outside intended bias")
        print(f"{name:7} {nx:3} {vce:9.5f} {vbe:9.5f} {density*1000:12.5f} {gbc / gm:11.2e}   "
              f"{state}  {'; '.join(faults) or 'OK'}")
        failed |= bool(faults)
        currents.append(density * nx)
    # Equal LO base voltages steer half of each RF leg into either output.
    for group in (currents[:2], currents[2:]):
        if max(group) - min(group) > 0.01 * max(group):
            print("FAIL: nominal branch currents differ by more than 1%")
            failed = True
    if_p, if_n = values[1 + 5 * len(HBTS):3 + 5 * len(HBTS)]
    print(f"IF_P={if_p:.5f} V  IF_N={if_n:.5f} V")
    start = 3 + 5 * len(HBTS)
    for index, (name, instance, model, head, foot) in enumerate(MOSS):
        headroom, vdss, current = values[start + 3 * index:start + 3 * index + 3]
        print(f"{name:7} ({instance}, {model}): {head}-{foot} = {headroom:.5f} V  "
              f"PSP Vdss={vdss:.5f} V  |Id|={abs(current) * 1000:.5f} mA  "
              f"margin {(headroom - vdss) * 1000:.2f} mV")
        if headroom < vdss or abs(current) <= 0:
            print(f"FAIL: enabled {instance} lacks saturation headroom or drain current")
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
