#!/usr/bin/env python3
"""The pre-#144 driver's gate-drive path through its first turn-on (PR #152
review): node voltages, pass-device currents and the resistance they imply,
at a slow and a fast point.  Two single ngspice points, run locally.

The DUT is the netlist of ``BASE_REV`` (sha256 7471007d...), driven by the
ideal-reference MLT-3 bench at the code each corner held.  R of a pass gate is
(V in - V out) / (|I nfet| + |I pfet|).  Writes an append-only record under
records/.
"""

import dataclasses
import datetime as dt
import hashlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("GF180_PDK_PATH", str(Path.home() / ".ciel" / "gf180mcuD"))
HERE = Path(__file__).resolve().parent
SIM = HERE.parent
REPO = SIM.parent
sys.path.insert(0, str(SIM))

from harness import pdk as pdk_mod, report, runner, testbench as tb_mod  # noqa: E402
from harness.corners import default_pvt_grid  # noqa: E402
from measure.tx_grade import STARTUP_NS  # noqa: E402

BASE_REV = "3285abe"
CASES = (("ss", 125.0, 2.97, 30), ("ff", -40.0, 3.63, 28))
#: The first p-side turn-on: 240 ns pattern start plus four UI after startup.
T_ON = STARTUP_NS["ideal"] + 240 + 4 * 8
OFFSETS = (0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0, 8.0)
NODES = {"vgp": "v(xdut.vgp)", "vgp100": "v(xdut.vgp100)", "bank": "v(xdut.xb100p3.g)"}
CURRENTS = {
    "i_pu": "@m.xdut.xpdp.xmpcs.m0[id]", "i_clamp": "@m.xdut.xpdp.xmclamp.m0[id]",
    "i_mn": "@m.xdut.xmpas100p.m0[id]", "i_mp": "@m.xdut.xmpasp100p.m0[id]",
    "i_sn": "@m.xdut.xb100p3.xmpass.m0[id]", "i_sp": "@m.xdut.xb100p3.xmpassp.m0[id]",
}
HEAD = ("| ns after pon | vgp (V) | vgp100 (V) | bank 3 gate (V) | pull-up (mA) | clamp (mA) | "
        "mode gate N + P (mA) | mode gate R (ohm) | selector N + P (mA) | selector R (ohm) |")


def measure(tb, pdk, point, code: int, work: Path, current: str, old: Path) -> list[dict]:
    deck = runner.compose_deck(dataclasses.replace(tb, params={**tb.params, "code100": code}), pdk, point, num_threads=1)
    if current not in deck:
        raise SystemExit("deck does not name the DUT")
    head, _, _ = deck.replace(current, str(old)).partition("\n.control")
    names = list(NODES) + list(CURRENTS)
    exprs = {**NODES, **CURRENTS}
    control = [".control", "set num_threads=1", "set numdgt=10", "save all " + " ".join(CURRENTS.values()),
               f"tran 10p {T_ON + 12}n 0 20p"]
    control += [f"let x_{n} = {exprs[n]}" for n in names]
    control += [f"meas tran s{k}_{n} FIND x_{n} AT={T_ON + off}n" for k, off in enumerate(OFFSETS) for n in names]
    for k in range(len(OFFSETS)):
        control += [f"let m_s{k}_{n} = s{k}_{n}" for n in names] + [f"print m_s{k}_{n}" for n in names]
    work.mkdir(parents=True)
    (work / "deck.spice").write_text(head + "\n" + "\n".join(control + [".endc", ".end", ""]))
    done = subprocess.run([runner.NGSPICE, "-b", "deck.spice"], cwd=work, capture_output=True, text=True, timeout=400, check=True)
    got = runner.parse_measurements(done.stdout)
    return [{n: got[f"s{k}_{n}"] for n in names} for k in range(len(OFFSETS))]


def row(off: float, s: dict) -> str:
    i_m, i_s = abs(s["i_mn"]) + abs(s["i_mp"]), abs(s["i_sn"]) + abs(s["i_sp"])
    r = lambda dv, i: "n/a" if i < 1e-5 or dv <= 0 else f"{dv / i:.0f}"  # noqa: E731
    return (f"| {off:g} | {s['vgp']:.3f} | {s['vgp100']:.3f} | {s['bank']:.3f} | {1e3 * abs(s['i_pu']):.2f} | {1e3 * abs(s['i_clamp']):.2f} | "
            f"{1e3 * i_m:.2f} | {r(s['vgp'] - s['vgp100'], i_m)} | {1e3 * i_s:.2f} | {r(s['vgp100'] - s['bank'], i_s)} |")


def main() -> int:
    pdk = pdk_mod.find_pdk(SIM)
    git = report.git_provenance(REPO)
    record_id = report.format_record_id(git["short"], dt.datetime.now(dt.timezone.utc))
    with tempfile.TemporaryDirectory() as tmp:
        old = Path(tmp) / "tx_line_driver.spice"
        old.write_bytes(subprocess.run(["git", "show", f"{BASE_REV}:design/netlist/tx_line_driver.spice"], cwd=REPO, capture_output=True, check=True).stdout)
        tb = tb_mod.load(SIM / "tx-driver-mlt3" / "testbench")
        current = str(next(p for p in tb.subckt_paths if p.name == old.name))
        lines = [f"# TX line driver -- pre-#144 gate-drive path through the first turn-on ({record_id})", "",
                 f"- **DUT**: design/netlist/tx_line_driver.spice at {BASE_REV}, sha256 {hashlib.sha256(old.read_bytes()).hexdigest()[:16]}",
                 "- **Bench**: sim/tx-driver-mlt3 (ideal reference), local single points (baseline_path.py)",
                 f"- **Sampling**: times after the p-side turn-on edge at {T_ON} ns; code 100-mode as listed; bank 3 of the p side",
                 "- **Evidence class**: schematic; diagnosis only, scores no row", ""]
        for corner, temp, vdd, code in CASES:
            point = next(p for p in default_pvt_grid("mos") if (p.corner.name, p.temp_c, p.vdd) == (corner, temp, vdd))
            samples = measure(tb, pdk, point, code, Path(tmp) / point.corner_id, current, old)
            lines += [f"## {corner} / {temp:g} C / {vdd:g} V, code {code}", "", HEAD, "|---" * 10 + "|",
                      *[row(off, s) for off, s in zip(OFFSETS, samples)], ""]
    path = HERE / "records" / f"{record_id}-baseline-path.md"
    path.write_text("\n".join(lines))
    print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
