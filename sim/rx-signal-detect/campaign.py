#!/usr/bin/env python3
"""The 100BASE-TX signal-detect bench (issue #67; spec row 18).

  python3 sim/rx-signal-detect/campaign.py stage <group> ...
  python3 sim/rx-signal-detect/campaign.py submit <group> ...
  python3 sim/rx-signal-detect/campaign.py local <group> <unit-id>   # one debug point
  python3 sim/rx-signal-detect/campaign.py linear   # idle100's pin.txt by frequency response
  python3 sim/rx-signal-detect/campaign.py collect [--note "..."]

Groups, each one ``klt sim`` deck list on the batch fleet:

  line  the section 4.4 launch through the RX magnetics (and 100 m of Cat 5)
        with no DUT: the pin waveforms of the IDLE case and of one link pulse.
        The models are linear and do not depend on PVT, so each runs once.
  mc    per M45 point: the four static thresholds (both polarities, both
        select states) for 200 local-mismatch draws, and once without mismatch.
  pins  per M45 point: the detector in a transient, driven at its pins by
        (step) 0.50 Vpp IDLE stepping to 0.19 Vpp and (neg) 0.18 Vpp IDLE with
        the forced-low-threshold control; and at 3.63 V (term) the terminal
        voltages at the largest input.
  dut   per M45 point, from the `line` waveforms: (idle) the 100 m case and
        (pulse) link pulses, both polarities, with and without the channel.

Every DUT-side deck (mc, pins, dut) pins ngspice to one thread
(``set num_threads=1``): the worker pool runs several decks side by side on one instance, and an OpenMP ngspice
left at its default takes a thread per vCPU for each of them. The request's
``threads_per_worker`` is not enough on its own: a fleet runner that does not
apply it reports the option as null and runs the decks oversubscribed.
The three ``line`` decks are the exception: they predate the pin and are left
as run, because their text is hashed into ``line_inputs`` and the completed
fleet run stands. Pin them when the stimulus next changes and they run again.

Each DUT group is one job. Its units take seconds each on a worker (0.6 to
21 s, eight workers on one 16-vCPU instance), so a whole group is one to
four minutes there, and a launch, not compute, is what the fleet's shared
vCPU budget rations.

``collect`` (collect.py) turns each transient's comparator outputs into hit
intervals, replays them into rtl/eth_signal_detect.v with Icarus (cosim_tb.v;
the RTL's sd picks the select state's comparator pair) and writes the record.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
REPO = SIM.parent
sys.path.insert(0, str(SIM))

import run_evidence
from harness.batch import unit_verdict
from harness.corners import CORNERS, default_pvt_grid  # noqa: E402
from measure import rx_pattern as pat  # noqa: E402

BUILD = HERE / "_build"
RECORDS = HERE / "records"
MODELS = ("transformer_ct.spice", "ref_network.spice", "thevenin_launch.spice", "channel_cat5.spice")
DUT = REPO / "design" / "netlist" / "eth_sig_det.spice"
RTL = REPO / "rtl" / "eth_signal_detect.v"
PDK = "gf180mcuD"
PDK_ROOT = Path.home() / ".ciel"

#: Threshold levels below AVDD, V (differential peak at the pins), and the
#: forced-low level of the negative control.
VTH_ON, VTH_OFF, VTH_SABOTAGE = 0.180, 0.150, 0.050
#: Stimulus levels, V differential peak (launch peak for AMP_100M).
AMP_100M, VPEAK_HALF, VPEAK_BELOW, VPEAK_NEG, PULSE_PEAK = 0.95, 0.25, 0.095, 0.09, 2.80
#: The step below threshold and the length of the step run, ns.
STEP_NS, STEP_STOP_NS = 25_000.0, 52_000.0
#: The MLT-3 levels of scrambled IDLE repeat every 8188 UI = 65.504 us, so the
#: 0.18 Vpp run holds one whole period of its stimulus.
NEG_STOP_NS = 65_600.0
NEG_HOLD_NS = 2_000_000.0
LEVEL_PERIOD_NS = 8188 * pat.UI_NS
MC_DRAWS = 200
#: The analog run holds three pulses at the FLP clock-to-data spacing; the
#: replay composes NLP trains (8 ms apart, the 16 - 8 ms minimum) and FLP
#: bursts (33 pulses, every clock and data position) from their responses.
PULSE_SPACING_NS = 62_500.0
PULSE_TIMES = [1000.0 + PULSE_SPACING_NS * k for k in range(3)]
PULSE_STOP_NS = 130_000.0
#: NLP trains in the replay: 3 pulses 8 ms apart (the 16 - 8 ms minimum).
NLP_TIMES = [1000.0 + 8_000_000.0 * k for k in range(3)]
#: The line runs' ends, ns: sd has asserted by about 22 us behind 100 m, and a
#: pulse behind 100 m is over (the transformer's droop tail is millivolts).
IDLE100_STOP_NS, PULSE_LINE_STOP_NS = 26_000.0, 8_000.0
PULSE_CASES = [(sign, path) for path in ("direct", "100m") for sign in (1, -1)]

GROUPS = {"line": dict(timeout=3000, per_job=3, jobs=1, pool=3),
          "mc": dict(timeout=2400, per_job=90, jobs=1, pool=8),
          "pins": dict(timeout=2400, per_job=105, jobs=1, pool=8),
          "dut": dict(timeout=2400, per_job=90, jobs=1, pool=8)}

#: (tag, gate, drain, source) of the pin-facing followers and of the comparator
#: inputs they drive (both comparators take fp and fn).
TERMINALS = (("mfp", "pa", "avdd", "x0.fp"), ("mfn", "na", "avdd", "x0.fn"),
             ("xcp_msp", "x0.fp", "x0.xcp.oa", "x0.xcp.ns"), ("xcp_msn", "x0.fn", "x0.xcp.ob", "x0.xcp.ns"),
             ("xcn_msp", "x0.fn", "x0.xcn.oa", "x0.xcn.ns"), ("xcn_msn", "x0.fp", "x0.xcn.ob", "x0.xcn.ns"))


def points() -> list[tuple[str, str, float, float]]:
    return [(p.corner_id.replace("-", "m").replace(".", "p"), p.corner.name, p.temp_c, p.vdd)
            for p in default_pvt_grid("mos")]


def header(title: str, corner: str, temp: float, vdd: float, mismatch: int) -> list[str]:
    base = f"$PDK_ROOT/{PDK}/libs.tech/ngspice"
    return ([f"* {title} -- GENERATED by sim/rx-signal-detect/campaign.py, do not edit",
             f'.include "{base}/design.ngspice"']
            + [f'.lib "{base}/sm141064.ngspice" {s}' for s in CORNERS[corner].sections]
            + [f".param sw_stat_mismatch={mismatch}", f".temp {temp:g}", f".param vdd={vdd:g}"])


def instance(tag: str, rxp: str, rxn: str, vron: str, vroff: str, sel: str) -> str:
    return f"X{tag} {rxp} {rxn} avdd 0 {vron} {vroff} {sel} dp{tag} dn{tag} eth_sig_det"


def references(sabotage: bool = False) -> list[str]:
    out = ["Vavdd avdd 0 {vdd}",
           "* IDEAL threshold levels below AVDD (placeholders for the bias generator, issue #65).",
           f"Vron vron 0 {{vdd-{VTH_ON}}}", f"Vroff vroff 0 {{vdd-{VTH_OFF}}}"]
    if sabotage:
        out.append(f"Vsab vsab 0 {{vdd-{VTH_SABOTAGE}}}")
    return out


def pwl(name: str, nodes: str, pts: list[tuple[float, float]], per_line: int = 4) -> list[str]:
    tok = [x for t, v in pts for x in (f"{t:.9g}n", f"{v:.5g}")]
    chunks = [" ".join(tok[i:i + 2 * per_line]) for i in range(0, len(tok), 2 * per_line)]
    return [f"{name} {nodes} PWL({chunks[0]}"] + [f"+ {c}" for c in chunks[1:]] + ["+)"]


def pins(tag: str, pts: list[tuple[float, float]]) -> list[str]:
    """One pin pair: the 49.9 ohm termination holds the common mode at AVDD and
    the PWL sets the differential voltage."""
    return [f"Xterm{tag} p{tag} n{tag} avdd eth_ct_termination"] + pwl(f"V{tag}", f"p{tag} n{tag}", pts)


def code_tail(tags: list[str], tran: str, half: float) -> list[str]:
    """Run ``tran`` and write one integer per time point: two bits per instance
    (dp low, dn low), instance 0 in the low bits."""
    expr = " + ".join(f"{4 ** i}*(v(dp{t}) lt {half:g}) + {2 * 4 ** i}*(v(dn{t}) lt {half:g})"
                      for i, t in enumerate(tags))
    saves = " ".join(f"v(dp{t}) v(dn{t})" for t in tags)
    return [".control", "set num_threads=1", "set wr_singlescale", "set numdgt=9", f"save {saves}", tran, f"let code = {expr}",
            "wrdata code.txt code", "echo DONE", ".endc", ".end", ""]


def idle_points(vpeak: float, stop_ns: float, step_ns: float | None = None, after: float = 0.0) -> list[tuple[float, float]]:
    levels = pat.scrambled_mlt3(int(stop_ns / pat.UI_NS))
    return [(t, level * (vpeak if step_ns is None or t < step_ns else after))
            for t, level in pat.trapezoid(levels, pat.UI_NS, pat.EDGE_NS, pat.T0_NS)]


def pin_samples(data: bytes) -> list[tuple[float, float]]:
    """ngspice wrdata time (seconds) and differential voltage, in ns and V."""
    return [(float(t) * 1e9, float(v)) for t, v in (row.split() for row in data.splitlines())]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verified_unit(record: Path, deck: str, inputs: dict[str, str], trace: str | None = None,
                  stop_ns: float | None = None, *, stage: Path | None = None) -> dict | None:
    """The producer at ``record``, if it ran the deck and input files named
    here and the files beside it are still the ones that run wrote. ``trace``
    is a declared output that has to reach ``stop_ns``: ngspice can end a
    transient early and still exit 0 after ``echo DONE``. With a ``stage``
    directory, every input the receipt declares is read from there and checked
    against the digests of that same parsed receipt; ``inputs`` then holds only
    what has to match regardless of the receipt, the detector."""
    try:
        raw = record.read_bytes()
        unit = json.loads(raw)
        if unit["result"]["id"] != record.parent.name or unit_verdict(unit["result"])[0] != "ok":
            return None
        key = unit["key"]
        ran = {**(key.get("includes") or {}), **key["inputs"]}
        if key["deck_sha256"] != hashlib.sha256(deck.encode()).hexdigest():
            return None
        if stage is not None:
            # klt replaces a unit directory on retry: an input named by another
            # copy of the receipt than these digests would go unchecked.
            inputs = {name: sha(stage / name) for name in ran} | inputs
        if any(ran.get(name) != digest for name, digest in inputs.items()):
            return None
        outputs = unit.get("output_sha256") or {}
        if any(sha(record.parent / name) != digest for name, digest in outputs.items()):
            return None
        stdout = (record.parent / "stdout.bin").read_bytes()
        if b"DONE" not in stdout.splitlines() or b"simulation(s) aborted" in stdout:
            return None
        if unit["result"].get("stdout_sha256") not in (None, hashlib.sha256(stdout).hexdigest()):
            return None
        stderr = record.parent / "stderr.bin"
        if stderr.is_file() and b"simulation(s) aborted" in stderr.read_bytes():
            return None
        if trace is not None:
            if trace not in outputs:
                return None
            last = (record.parent / trace).read_bytes().splitlines()[-1]
            if not math.isclose(float(last.split()[0]) * 1e9, stop_ns, abs_tol=1e-3):
                return None
        producer = run_evidence.producer(record, raw, unit, build=BUILD, deck=deck)
        if trace:
            producer["trace_sha256"] = outputs[trace]
        return producer
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError):
        return None


def linear_inputs() -> dict[str, str]:
    """Everything the FFT route's waveform and pulse comparison come from: the
    three line decks (launch and netlist), the models and linear.py itself."""
    out = {f"{uid}.spice": hashlib.sha256(deck.encode()).hexdigest() for uid, (deck, _, _) in line_decks().items()}
    out.update({name: sha(SIM / "models" / name) for name in MODELS})
    out["linear.py"] = sha(HERE / "linear.py")
    return out


def line_units(uid: str, sources: tuple[str, ...]):
    """Only receipts eligible to supply this line waveform at DUT staging."""
    stop_ns = line_stimuli()[uid][2]
    deck, models, _ = line_decks()[uid]
    inputs = {name: sha(SIM / "models" / name) for name in models}
    for source in sources:
        for record in sorted((BUILD / source / "line").rglob(f"{uid}/unit.json")):
            producer = verified_unit(record, deck, inputs, "pin.txt", stop_ns)
            if producer:
                yield record.parent, producer


def line_input(uid: str) -> tuple[list[tuple[float, float]], dict]:
    """Select one complete waveform and freeze the producer of the bytes staged."""
    stop_ns = line_stimuli()[uid][2]
    candidates = [(directory, {"source": producer["source"], "producer": producer})
                  for directory, producer in line_units(uid, ("fleet", "local"))]
    if uid == "idle100":
        candidates.append((BUILD / "linear", {"source": "linear"}))
    for directory, info in candidates:
        path = directory / "pin.txt"
        try:
            data = path.read_bytes()
        except OSError:
            continue
        digest = hashlib.sha256(data).hexdigest()
        if info["source"] == "linear":
            try:
                made = json.loads((directory / "manifest.json").read_text())
                if made["inputs"] != linear_inputs() or made["pin_sha256"] != digest:
                    continue
                info["pulse_check"] = made["pulse_check"]
                info["pulse_reference_sha256"] = made["pulse_reference_sha256"]
            except (OSError, ValueError, KeyError):
                continue
        elif digest != info["producer"]["trace_sha256"]:
            continue
        points = pin_samples(data)
        if not points or points[0][0] != 0 or not math.isclose(points[-1][0], stop_ns):
            continue
        info["sha256"] = digest
        if uid == "idle100":
            info["arrival_ns"] = next((t for t, v in points if abs(v) > 0.05), None)
        return points, info
    raise FileNotFoundError(f"{uid}: no complete pin waveform ending at {stop_ns:g} ns")


def simplify(pts: list[tuple[float, float]], tol: float = 1e-3) -> list[tuple[float, float]]:
    """Douglas-Peucker on the vertical error: drop points within ``tol`` volts."""
    keep = {0, len(pts) - 1}
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        (ta, va), (tb, vb) = pts[a], pts[b]
        worst, at = 0.0, None
        for i in range(a + 1, b):
            t, v = pts[i]
            err = abs(v - (va + (vb - va) * (t - ta) / (tb - ta)))
            if err > worst:
                worst, at = err, i
        if at is not None and worst > tol:
            keep.add(at)
            stack += [(a, at), (at, b)]
    return [pts[i] for i in sorted(keep)]


def pulse_response(wave: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """The pin response to one positive pulse launched at 1000 ns, as
    (time after the launch, V), ending where it has settled to zero."""
    live = [i for i, (_, v) in enumerate(wave) if abs(v) > 2e-3]
    body = simplify(wave[max(live[0] - 1, 0):live[-1] + 2])
    return [(t - 1000.0, v) for t, v in body[1:-1]]


def pulse_train(response, times, sign) -> list[tuple[float, float]]:
    out = [(0.0, 0.0)]
    for at in times:
        out.append((at + response[0][0] - 1.0, 0.0))
        out += [(at + t, sign * v) for t, v in response]
        out.append((at + response[-1][0] + 1.0, 0.0))
    return out


# ---------------------------------------------------------------------------
# decks: unit id -> (deck text, input file names, output file names)
# ---------------------------------------------------------------------------

def line_stimuli() -> dict[str, tuple[list[tuple[float, float]], bool, float]]:
    """unit id -> (launch PWL, through the channel, end in ns)."""
    pulse = [(0.0, 0.0), (995.0, 0.0), (1005.0, PULSE_PEAK), (1095.0, PULSE_PEAK), (1105.0, 0.0), (20_000.0, 0.0)]
    idle = [(t, v * AMP_100M) for t, v in
            pat.trapezoid(pat.scrambled_mlt3(pat.LAUNCHED_BITS), pat.UI_NS, pat.EDGE_NS, pat.T0_NS)]
    return {"idle100": (idle, True, IDLE100_STOP_NS), "pulse_direct": (pulse, False, 20_000.0),
            "pulse_100m": (pulse, True, PULSE_LINE_STOP_NS)}


def line_decks() -> dict[str, tuple[str, list[str], list[str]]]:
    out = {}
    for uid, (pts, channel, stop) in line_stimuli().items():
        models = list(MODELS[:4 if channel else 3])
        deck = [f"* {uid}: the section 4.4 launch and RX magnetics, no DUT"]
        deck += [f'.include "{m}"' for m in models]
        deck += [".temp 27", "Vavdd avdd 0 3.3"] + pwl("Vin", "in 0", pts)
        deck += (["Xsrc mdi 0 in 0 eth_mdi_thevenin", "Xch mdi rxl eth_tp_cat5 len_m=100"] if channel
                 else ["Xsrc rxl 0 in 0 eth_mdi_thevenin"])
        deck += ["Xrx rxp rxn avdd rxl 0 eth_xfmr_ct", "Xterm rxp rxn avdd eth_ct_termination",
                 "* a fixed capacitor per pin stands in for the followers' gate capacitance",
                 "Cp rxp 0 100f", "Cn rxn 0 100f", ".options klu method=gear abstol=1e-10",
                 ".control", "set wr_singlescale", "set numdgt=8", "set interp", f"tran 1n {stop:g}n",
                 "let vd = v(rxp)-v(rxn)", "wrdata pin.txt vd", "echo DONE", ".endc", ".end", ""]
        out[uid] = ("\n".join(deck), models, ["pin.txt"])
    return out


def mc_decks() -> dict[str, tuple[str, list[str], list[str]]]:
    out = {}
    for pid, corner, temp, vdd in points():
        for uid, mismatch, draws in ((f"mc_{pid}", 1, MC_DRAWS), (f"dc_{pid}", 0, 1)):
            deck = header(uid, corner, temp, vdd, mismatch) + [f'.include "{DUT.name}"']
            deck += references() + ["Vcm cm 0 {vdd}", "Vd vd 0 0", "Ep p cm vd 0 0.5", "En n cm vd 0 -0.5",
                                    "Vsel sel 0 0", instance("0", "p", "n", "vron", "vroff", "sel")]
            # The loop counter lives in `const`, which survives `destroy all`.
            deck += [".control", "set num_threads=1", "set numdgt=8", "let const.k = 1", f"while const.k <= {draws}",
                     "  set s = $&const.k", "  setseed $s", "  reset"]
            deck += [f"  set {name} = nan" for name in ("th_on_p", "th_on_n", "th_off_p", "th_off_n")]
            for state, level in (("on", 0.0), ("off", vdd)):
                deck.append(f"  alter Vsel dc = {level:g}")
                for pol, sign, node in (("p", 1, "dp0"), ("n", -1, "dn0")):
                    deck += [f"  dc Vd {sign * 0.06:g} {sign * 0.30:g} {sign * 0.002:g}",
                             f"  meas dc x when v({node})={vdd / 2:g} fall=1",
                             f"  set th_{state}_{pol} = $&x", "  unlet x"]
            deck += ["  echo TH $s $th_on_p $th_on_n $th_off_p $th_off_n", "  destroy all",
                     "  let const.k = $s + 1", "end", "echo DONE", ".endc", ".end", ""]
            out[uid] = ("\n".join(deck), [DUT.name], [])
    return out


def transient_decks(line: dict | None = None) -> dict[str, tuple[str, list[str], list[str]]]:
    inputs = [DUT.name, MODELS[1]]
    if line:
        idle100 = simplify(line["idle100"])
        idle_stop = idle100[-1][0]
        responses = {p: pulse_response(line[f"pulse_{p}"]) for p in ("direct", "100m")}
    half = idle_points(VPEAK_HALF, STEP_STOP_NS, STEP_NS, VPEAK_BELOW)
    neg = idle_points(VPEAK_NEG, NEG_STOP_NS)
    out = {}
    for pid, corner, temp, vdd in points():
        def base(title):
            return header(title, corner, temp, vdd, 0) + [f'.include "{DUT.name}"', f'.include "{MODELS[1]}"']

        def finish(uid, deck, count, tran):
            text = "\n".join(deck + code_tail([str(i) for i in range(count)], tran, vdd / 2))
            out[uid] = (text, inputs, ["code.txt"])

        if line:
            deck = base(f"idle_{pid}") + references() + pins("a", idle100)
            deck += [instance("0", "pa", "na", "vron", "vroff", "0"), instance("1", "pa", "na", "vron", "vroff", "avdd")]
            finish(f"idle_{pid}", deck, 2, f"tran 1n {idle_stop:.9g}n 0 1n")

            deck = base(f"pulse_{pid}") + references()
            for i, (sign, path) in enumerate(PULSE_CASES):
                deck += pins(f"c{i}", pulse_train(responses[path], PULSE_TIMES, sign))
                deck.append(instance(str(i), f"pc{i}", f"nc{i}", "vron", "vroff", "0"))
            finish(f"pulse_{pid}", deck, len(PULSE_CASES), f"tran 1n {PULSE_STOP_NS:g}n 0 1u")

            continue

        deck = base(f"step_{pid}") + references() + pins("a", half)
        deck += [instance("0", "pa", "na", "vron", "vroff", "0"), instance("1", "pa", "na", "vron", "vroff", "avdd")]
        finish(f"step_{pid}", deck, 2, f"tran 1n {STEP_STOP_NS:g}n 0 1n")

        deck = base(f"neg_{pid}") + references(sabotage=True) + pins("b", neg)
        deck += [instance("0", "pb", "nb", "vron", "vroff", "0"), instance("1", "pb", "nb", "vsab", "vsab", "0")]
        finish(f"neg_{pid}", deck, 2, f"tran 1n {NEG_STOP_NS:g}n 0 1n")

        if vdd == 3.63:
            # Both polarities of a 50 ns Manchester half-bit square wave at
            # +/- 2.80 V differential: pins 2.23 .. 5.03 V (spec section 6.6).
            square = [(t, level * PULSE_PEAK) for t, level in
                      pat.trapezoid(pat.manchester_levels(1), 50.0, pat.EDGE10_NS, pat.T0_10_NS)]
            deck = base(f"term_{pid}") + references() + pins("a", square)
            deck += [instance("0", "pa", "na", "vron", "vroff", "0"),
                     ".control", "set num_threads=1", f"tran 0.5n {square[-1][0] + 200:g}n 0 0.5n"]
            for tag, g, d, s in TERMINALS:
                for term, expr in (("vgs", f"v({g})-v({s})"), ("vgd", f"v({g})-v({d})"), ("vgb", f"v({g})"),
                                   ("vds", f"v({d})-v({s})"), ("vbs", f"0-v({s})"), ("vbd", f"0-v({d})")):
                    deck += [f"let y = {expr}", "let lo = vecmin(y)", "let hi = vecmax(y)",
                             f"echo TERM {tag} {term} $&lo $&hi"]
            deck += ["echo DONE", ".endc", ".end", ""]
            out[f"term_{pid}"] = ("\n".join(deck), inputs, [])
    return out


DECKS = {"line": line_decks, "mc": mc_decks, "pins": transient_decks}


def stage(group: str) -> Path:
    sources = {}
    if group == "dut":
        waves = {}
        for uid in line_stimuli():
            waves[uid], sources[uid] = line_input(uid)
        decks = transient_decks(waves)
    else:
        decks = DECKS[group]()
    directory = BUILD / "stage" / group
    if directory.exists():
        shutil.rmtree(directory)
    directory.mkdir(parents=True)
    shutil.copyfile(DUT, directory / DUT.name)
    for name in MODELS:
        shutil.copyfile(SIM / "models" / name, directory / name)
    if sources:
        (directory / "line-inputs.json").write_text(json.dumps(sources, indent=2) + "\n")
    entries = []
    for uid, (deck, inputs, outputs) in decks.items():
        (directory / f"{uid}.spice").write_text(deck)
        entries.append({"id": uid, "deck": f"{uid}.spice", "inputs": inputs, "outputs": outputs,
                        "timeout_s": GROUPS[group]["timeout"]})
    request = {"backend": "batch", "models": {"pdk": PDK}, "decks": entries,
               "options": {"timeout_s": GROUPS[group]["timeout"], "threads_per_worker": 1,
                           "max_workers": GROUPS[group]["pool"]},
               "batch": {"job_timeout_s": 3500}}
    path = directory / "request.json"
    path.write_text(json.dumps(request, indent=1) + "\n")
    print(f"{group}: {len(entries)} units staged")
    return path


def submit(group: str, resume: bool) -> int:
    cfg = GROUPS[group]
    cmd = ["klt", "sim", str(BUILD / "stage" / group / "request.json"), "--backend", "batch",
           "--wait-for-capacity", "600", "--max-units-per-job", str(cfg["per_job"]),
           "--max-concurrent-jobs", str(cfg["jobs"]), "--format", "json",
           "--report-out", str(BUILD / f"{group}-report.json")]
    if resume:
        cmd.append("--resume")
    with open(BUILD / f"{group}-transcript.log", "a") as fh:
        done = run_evidence.run(cmd, BUILD / "fleet" / group, cwd=REPO, stderr=fh)
    (BUILD / f"{group}-stdout.json").write_text(done.stdout)
    print(f"{group}: klt sim exit {done.returncode}")
    return done.returncode


def local(group: str, uid: str) -> int:
    """One unit on this host, for debugging (never a grid)."""
    directory = BUILD / "stage" / group
    request = json.loads((directory / "request.json").read_text())
    request["decks"] = [d for d in request["decks"] if d["id"] == uid]
    request["backend"] = "local"
    del request["batch"]
    one = directory / f"local-{uid}.json"
    one.write_text(json.dumps(request))
    env = dict(os.environ, KLT_SIM_MAX_WORKERS="1", OMP_THREAD_LIMIT="1", PDK_ROOT=str(PDK_ROOT))
    cmd = ["klt", "sim", str(one), "--backend", "local", "--format", "json",
           "--report-out", str(directory / f"local-{uid}-report.json")]
    return run_evidence.run(cmd, BUILD / "local" / group, cwd=REPO, pdk=PDK_ROOT / PDK, env=env).returncode


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("stage", "submit", "local", "linear", "collect"))
    ap.add_argument("args", nargs="*")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--note", default="")
    ns = ap.parse_args()
    if ns.command == "stage":
        for g in ns.args:
            stage(g)
        return 0
    if ns.command == "submit":
        return max(submit(g, ns.resume) for g in ns.args)
    if ns.command == "local":
        return local(*ns.args)
    if ns.command == "linear":
        import linear  # noqa: PLC0415 -- beside this file
        linear.run()
        return 0
    import collect  # noqa: PLC0415 -- beside this file
    return collect.collect(ns.note)


if __name__ == "__main__":
    sys.exit(main())
