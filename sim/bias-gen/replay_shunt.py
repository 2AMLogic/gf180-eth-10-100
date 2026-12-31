#!/usr/bin/env python3
"""Replay one direct ``rtrim`` transition with 1 ps edges (debug, one point).

The start-up bench's circuit with the supply up and ``mode10`` high: the code
steps from ``--from-code`` to ``--to-code``, all bits at once, at 10 ns, with a
10 ps maximum timestep. The bench's own sequence (selected -> 31 -> 0) never
takes the selected code straight to 0, which is what a reset does.

    python3 sim/bias-gen/replay_shunt.py --from-code 18 --to-code 0

Prints the lowest VDB / VSB over the five shunts (-0.30 V screen), the highest
and lowest voltage of the gate resistors' terminals against their grounded
substrate, iref10 before the step, and the PDK stamp and ngspice version.
``--netlist`` swaps in another ``bias_gen.spice`` (for a before / after pair).
Runs one local ``ngspice -b``; it scores no row.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM))

from harness import batch, corners, pdk as pdk_mod, testbench  # noqa: E402
from harness.runner import compose_deck, ngspice_version, parse_measurements  # noqa: E402
from measure.reference_trim import RT_BITS  # noqa: E402

EDGE_NS, STOP_NS = 10.0, 300.0


def deck(args: argparse.Namespace, pdk) -> str:
    tb = testbench.load(SIM / "bias-gen-startup" / "testbench")
    point = corners.PvtPoint(corners.CORNERS[args.corner], args.temp, args.vdd)
    text = compose_deck(tb, pdk, point, num_threads=1)

    fragment = tb.include_path.read_text()
    sources = {"Vbvdd": "Vbvdd bvdd 0 {vdd_val}", "Vm": "Vm mode10 0 {vdd_val}"}
    for k in range(RT_BITS):
        old, new = (f"{{vdd_val*{(code >> k) & 1}}}" for code in (args.from_code, args.to_code))
        sources[f"Vrt{k}"] = f"Vrt{k} rt{k} 0 PWL(0 {old} {EDGE_NS}n {old} {EDGE_NS + 0.001}n {new})"
    for name, line in sources.items():
        fragment, count = re.subn(rf"(?m)^{name} .*$", line, fragment)
        if count != 1:
            raise SystemExit(f"start-up fragment has {count} lines for {name}")
    include = f'.include "{tb.include_path}"'
    if include not in text:
        include = next(x for x in text.splitlines() if x.endswith(f'{tb.include_path.name}"'))
    text = text.replace(include, fragment)

    if args.netlist:
        line = next(x for x in text.splitlines() if x.startswith(".include") and x.endswith('bias_gen.spice"'))
        text = text.replace(line, f'.include "{args.netlist.resolve()}"')

    control = [".control", "set numdgt=10", "set num_threads=1", f"tran 10p {STOP_NS}n 0 10p"]
    names = []
    for k in range(RT_BITS):
        source = f"v(xb.rt{k - 1})" if k else "0"
        for name, expr in ((f"vdb{k}", f"v(xb.rt{k})"), (f"vsb{k}", f"{source}+0*time"),
                           (f"rg{k}", f"v(xb.rg{k})"), (f"port{k}", f"v(rt{k})")):
            control.append(f"let {name} = {expr}")
            for kind in ("min", "max"):
                control.append(f"meas tran {name}_{kind} {kind} {name}")
                names.append(f"{name}_{kind}")
    control.append(f"meas tran i10pre find i(vi10) at={EDGE_NS - 1}n")
    control.append("meas tran tend max time")
    names += ["i10pre", "tend"]
    control += [f"let m_{n} = {n}" if n not in ("i10pre", "tend") else f"let m_{n} = tran1.{n}" for n in names]
    control += [f"print m_{n}" for n in names] + [".endc", ".end", ""]
    return text[:text.index("\n.control")] + "\n" + "\n".join(control)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from-code", type=int, required=True, choices=range(2 ** RT_BITS), metavar="0..31")
    ap.add_argument("--to-code", type=int, required=True, choices=range(2 ** RT_BITS), metavar="0..31")
    ap.add_argument("--corner", default="tt")
    ap.add_argument("--temp", type=float, default=27.0)
    ap.add_argument("--vdd", type=float, default=3.63)
    ap.add_argument("--netlist", type=Path, help="bias_gen.spice to simulate instead of the committed one")
    args = ap.parse_args()
    pdk = pdk_mod.find_pdk(SIM)
    with tempfile.TemporaryDirectory() as work:
        path = Path(work) / "replay.spice"
        path.write_text(deck(args, pdk))
        run = subprocess.run(["ngspice", "-b", path.name], cwd=work, capture_output=True, text=True, timeout=600)
    m = parse_measurements(run.stdout)
    if run.returncode or m.get("tend", 0.0) < STOP_NS * 1e-9 * (1 - 1e-6):
        print(run.stdout[-3000:], run.stderr[-3000:], file=sys.stderr)
        raise SystemExit("replay did not finish")
    junction = min(m[f"{n}{k}_min"] for n in ("vdb", "vsb") for k in range(RT_BITS))
    # a netlist from before the gate resistors has no rg<k> nodes
    terminals = [t for n in ("rg", "port") for k in range(RT_BITS) if (t := f"{n}{k}") + "_min" in m]
    print(f"{args.corner} / {args.temp:g} C / {args.vdd:.2f} V, code {args.from_code} -> {args.to_code}")
    print(f"lowest VDB/VSB {junction:.4f} V ({'pass' if junction >= -0.30 else 'FAIL'} against -0.30 V)")
    print(f"gate resistor terminals {min(m[t + '_min'] for t in terminals):.4f} to "
          f"{max(m[t + '_max'] for t in terminals):.4f} V")
    print(f"iref10 before the step {1e3 * m['i10pre']:.4f} mA")
    print(f"PDK stamp {batch.request_models(pdk)['pdk_expect']['stamp_sha256']}; {ngspice_version()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
