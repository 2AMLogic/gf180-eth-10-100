#!/usr/bin/env python3
"""100BASE-TX reception where the equalizer tail runs out of headroom on the real bias (issue #222).

The loaded RX characterization finds the equalizer tail device below
saturation at 21 of the 81 points with the process case's reference code. That
is an operating point. This check replays the spec section 4.4 100 m pin
waveform into the front end at those 21 points, at 0.95, 1.00 and 1.05 V
peak, and grades all four boost codes against the launched sequence. The arms:

  loaded    the bias generator feeds each instance's ``ibias``, at the
            provisioned code
  ideal     the paired control: 50 uA into each ``ibias``, all else equal
  fulltail  diagnostic, 1.00 V: ``ideal`` with the tail device MTEQ replaced
            by an ideal 205 uA sink (4.1 x 50 uA), which needs no headroom
  gate1v    diagnostic, 1.00 V: ``ideal`` with a selected boost gate at 1 V,
            as the committed replay bench drives it, not at the supply

``ideal`` and ``gate1v`` also run at tt / 27 C / 3.30 V / 1.00 V, where
``gate1v`` repeats the nominal unit of the earlier sequence record.

  python3 sim/rx-front-end/bias_reach_check.py stage
  python3 sim/rx-front-end/bias_reach_check.py submit [--resume]
  python3 sim/rx-front-end/bias_reach_check.py collect [--note TEXT]
  python3 sim/rx-front-end/bias_reach_check.py recheck <record.json>
  python3 sim/rx-front-end/bias_reach_check.py local <unit-id>

``stage`` needs the line bench's pin waveform in ``_build/`` first:
``campaign.py stage``, then ``campaign.py attach line klt-sim-d62101629386``
(the finished fleet job; nothing is launched). ``local`` is one debug unit on
this host, never a grid. ``collect`` counts a unit only on the worker's
receipt of the staged deck. ``recheck`` rebuilds every deck from the archived
pin waveform, repeats the receipt match, re-reads the scalars and reproduces
the Markdown. The 1 ns output waveforms are not archived, only their digests
and the grades read from them.
"""

from __future__ import annotations

import base64
import dataclasses
import gzip
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
REPO = SIM.parent
if str(SIM) not in sys.path:
    sys.path.insert(0, str(SIM))

from harness import batch, report, runner  # noqa: E402
from harness import testbench as tb_mod  # noqa: E402
from measure import rx_eye as eye  # noqa: E402
from measure import rx_pattern as pat  # noqa: E402


def _load(name: str, path: Path):
    """The two campaigns share file names, so each is loaded from its path."""
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gen = _load("rx_gen_benches", HERE / "gen_benches.py")
c = _load("bias_campaign", SIM / "bias-gen" / "campaign.py")
# recommit10_check imports its own campaign as ``campaign``.
_outer = sys.modules.get("campaign")
sys.modules["campaign"] = c
try:
    r10 = _load("bias_recommit10_check", SIM / "bias-gen" / "recommit10_check.py")
finally:
    if _outer is None:
        del sys.modules["campaign"]
    else:
        sys.modules["campaign"] = _outer

BUILD = HERE / "_build" / "bias-reach"
STAGE = BUILD / "stage"
REQUEST = "reach.request.json"
RECORDS = HERE / "records"
LINE_UNIT = "line100"
LINE_TREE = HERE / "_build" / "fleet" / "line" / LINE_UNIT
LINE_REPORT = HERE / "_build" / "line-report.json"
LINE_INCLUDES = {"rx_fe_line_chan.spice": "sim/rx-fe-line-chan/testbench", "transformer_ct.spice": "sim/models",
                 "ref_network.spice": "sim/models", "thevenin_launch.spice": "sim/models", "channel_cat5.spice": "sim/models"}
#: The loaded characterization: its provisioned units with the equalizer tail below saturation are the points.
LOADED = SIM / "bias-gen" / "records" / "20270101-211737-742af76-rx-reset.json"
POINT_COUNT = 21
#: The earlier sequence record, whose nominal unit ``gate1v`` repeats.
EARLIER = RECORDS / "20261226-212532-68728da.json"
EARLIER_UNIT = "r100m_tt_27c_3.30v"
TYP_ID = "tt_27c_3.30v"
AMPS = (0.95, 1.0, 1.05)
ARMS = {"loaded": AMPS, "ideal": AMPS, "fulltail": (1.0,), "gate1v": (1.0,)}
TYPICAL_ARMS = ("ideal", "gate1v")
EYE, OUTPUTS = "eye.txt", [batch.SCALARS, "eye.txt"]
CODES = tuple(tag for tag, _, _ in gen.CODES)
TAGS = (*CODES, gen.SABOTAGE)
UNIT_TIMEOUT_S = 1800
#: A loaded unit takes about a quarter hour and eight run at once, so two rounds fit one job.
MAX_UNITS = 16
LEN_M = 100
I_TAIL = "205u"
TAIL_LINE = "XMTEQ st ibias vss vss nfet_03v3 "
DUT, FULLTAIL = "eth_rx_fe.spice", "eth_rx_fe_fulltail.spice"
#: The generator's operating point starts settled even where DC stepping fails (rx_check.py).
OPTRAN = "optran 1 1 1 100n 500u 0"
TSTART_NS, TSTOP_NS = pat.pattern_window(latency_ns=gen.CHANNEL_DELAY_NS * LEN_M / 100)
SCORE_NS = TSTART_NS + 24.0
#: Settling windows, ns: two of 2.048 us before the scored window opens, then its two halves.
WIN = 2048.0
HALF = pat.SCORED_BITS * pat.UI_NS / 2
WINDOWS = {"w0": (SCORE_NS - 2 * WIN, SCORE_NS - WIN), "w1": (SCORE_NS - WIN, SCORE_NS),
           "w2": (SCORE_NS, SCORE_NS + HALF), "w3": (SCORE_NS + HALF, SCORE_NS + 2 * HALF)}
SAVE_NS = WINDOWS["w0"][0] - 24.0
#: Settled: every window mean of irx within this fraction of the scored window's. Fixed before the launch.
SETTLED = 0.005
TAIL_RATIO = 4.1


def planned(refs: dict) -> dict[str, dict]:
    """``unit id -> {arm, point, amp, params}``."""
    loaded = loaded_points()
    points = {p.corner_id: p for p in c.points()}
    out = {}
    for arm, amps in ARMS.items():
        for cid in (*loaded, *((TYP_ID,) if arm in TYPICAL_ARMS else ())):
            for amp in (1.0,) if cid == TYP_ID else amps:
                uid = f"{arm}_{cid}_a{amp:.2f}".replace("a0.", "a0p").replace("a1.", "a1p")
                code = {"rtrim": refs[points[cid].corner.name]["code"]} if arm == "loaded" else {}
                if code and code["rtrim"] != loaded[cid]["code"]:
                    raise SystemExit(f"{cid}: the provisioned code differs from the loaded record's")
                out[uid] = {"arm": arm, "point": points[cid], "amp": amp, "params": code}
    return out


def loaded_points() -> dict[str, dict]:
    """The provisioned points of the loaded record whose equalizer tail is below saturation, with their bias."""
    out = {}
    for unit in json.loads(LOADED.read_text())["units"].values():
        m = unit.get("measurements") or {}
        if unit["group"] == "prov-ramp" and unit["status"] == "pass" and m["v_st"] < m["vdsat_eq"]:
            out[unit["point"]["corner_id"]] = {"code": unit["params"]["rtrim"], "irx_a": m["irx_a"],
                                               "i_tail_eq": m["i_tail_eq"], "v_st": m["v_st"], "vdsat_eq": m["vdsat_eq"]}
    if len(out) != POINT_COUNT:
        raise SystemExit(f"{LOADED.name}: {len(out)} points with the tail below saturation, expected {POINT_COUNT}")
    return out


# ---------------------------------------------------------------------------
# decks
# ---------------------------------------------------------------------------

def instances(arm: str) -> list[str]:
    """Four boost codes and the swapped-reference control (code 11), one bias input each."""
    on = "1" if arm == "gate1v" else "{vdd_val}"
    boost = {**{tag: (b1, b0) for tag, b1, b0 in gen.CODES}, gen.SABOTAGE: (1, 1)}
    out = []
    for tag, bits in boost.items():
        sign = ("-", "+") if tag == gen.SABOTAGE else ("+", "-")
        out += [f"Vb{1 - i}_{tag} b{1 - i}_{tag} 0 {on if bit else 0}" for i, bit in enumerate(bits)]
        out += [f"Bref{p}_{tag} vref{p}_{tag} 0 V='0.5*(v(eqp{tag})+v(eqn{tag})){s}{gen.VTH}'" for p, s in zip("pn", sign)]
        if arm != "loaded":
            out.append(f"Iib_{tag} avdd ibias_{tag} {gen.I_BIAS}")
        out.append(f"Xd{tag} rxp rxn avdd vss vrefp_{tag} vrefn_{tag} b0_{tag} b1_{tag} "
                   f"eqp{tag} eqn{tag} sp{tag} sn{tag} ibias_{tag} eth_rx_fe")
    if arm == "loaded":
        out += ["* One generator per instance from one pinned bandgap, as sim/bias-rx-ac loads them.",
                "Xbg bvdd 0 vref bandgap_top", "Vbvdd bvdd 0 {vdd_val}", "Vm mode10bias 0 0"]
        for tag in TAGS:
            nodes = [f"rt{k}_{tag}" for k in range(5)]
            out.append(f"Xbias_{tag} bvdd 0 vref mode10bias i100_{tag} i10_{tag} ibias_{tag} {' '.join(nodes)} bias_gen")
            out += [f"Vrt{k}_{tag} {n} 0 {{vdd_val*(floor(rtrim/{2 ** k})-2*floor(rtrim/{2 ** (k + 1)}))}}" for k, n in enumerate(nodes)]
            out.append(f"Vl100_{tag} i100_{tag} 0 1.4")
    return out


def fragment(arm: str, amp: float, wave: list[tuple[float, float]]) -> list[str]:
    return [f"* rx_fe_reach -- {arm}: the 100 m pin waveform at {amp:g} V peak into the receive front end (issue #222)",
            "* Netlist FRAGMENT: the harness supplies models, corners, .temp, the .control block and .end.",
            "* Schematic evidence (spec section 2.3): no extraction, no mismatch; scores no row; row 17 is not claimed.",
            "Vavdd avdd 0 {vdd_val}", "Vvss vss 0 0", "Xterm rxp rxn avdd eth_ct_termination",
            *gen.pwl_volts("Vpin", "rxp rxn", [(t, amp * v) for t, v in wave]), *instances(arm)]


def analyses(arm: str) -> tuple[list[str], dict[str, str]]:
    """The control lines and scalars. The loaded and ideal arms read exactly the same names."""
    tail = (lambda tag: I_TAIL) if arm == "fulltail" else (lambda tag: f"@m.xd{tag}.xmteq.m0[id]")
    lines = [*([OPTRAN] if arm == "loaded" else []), "op"]
    at_op = {"irx_op": "@m.xd00.xmbn.m0[id]", "itail_op": tail("00"), "vst_op": "v(xd00.st)", "vibias_op": "v(ibias_00)",
             "vfp_op": "v(xd00.fp)", "eqcm_op": "(v(eqp00)+v(eqn00))/2",
             **({} if arm == "fulltail" else {"vdsat_op": "@m.xd00.xmteq.m0[vdsat]"}),
             **({"vref_op": "v(vref)"} if arm == "loaded" else {})}
    lines += [f"let {name} = {expr}" for name, expr in at_op.items()]
    measure = {name: f"op1.{name}" for name in at_op}
    saved = [f"@m.xd{tag}.xmbn.m0[id]" for tag in CODES] + ([] if arm == "fulltail" else [tail(tag) for tag in CODES])
    lines += ["save all " + " ".join(saved), "set interp", f"tran 1n {TSTOP_NS:g}n {SAVE_NS:g}n"]
    lines += [f"let vd{tag} = v(eqp{tag})-v(eqn{tag})" for tag in CODES]
    lines += [f"let d{tag} = v(sp{tag}) + 3*v(sn{tag})" for tag in TAGS]
    lines.append(f"wrdata {EYE} " + " ".join([f"d{tag}" for tag in TAGS] + [f"vd{tag}" for tag in CODES]))

    def meas(name: str, kind: str, vector: str, window: str) -> None:
        lo, hi = WINDOWS[window]
        lines.append(f"meas tran {name} {kind} {vector} from={lo:g}n to={hi:g}n")
        measure[name] = f"tran1.{name}"

    for tag in CODES:
        lines += [f"let irx{tag} = @m.xd{tag}.xmbn.m0[id]", f"let st{tag} = v(xd{tag}.st)", f"let cm{tag} = (v(eqp{tag})+v(eqn{tag}))/2"]
        if arm != "fulltail":
            lines.append(f"let itail{tag} = {tail(tag)}")
        for w in WINDOWS:
            meas(f"irx{tag}_{w}", "avg", f"irx{tag}", w)
        for w in ("w2", "w3"):
            meas(f"cm{tag}_{w}", "avg", f"cm{tag}", w)
            meas(f"stmin{tag}_{w}", "min", f"st{tag}", w)
            if arm != "fulltail":
                meas(f"itail{tag}_{w}", "avg", f"itail{tag}", w)
    if arm == "loaded":
        lines += ["let genref = v(vref)", "let pb = v(xbias_00.pbias)"]
        for w in WINDOWS:
            meas(f"vref_{w}", "avg", "genref", w)
            meas(f"pbias_{w}", "avg", "pb", w)
    measure["transient_end"] = "vecmax(time)"
    return lines, measure


def fulltail(netlist: str) -> str:
    """The DUT with the equalizer tail device replaced by an ideal sink."""
    lines, out, skipping = netlist.splitlines(), [], False
    for line in lines:
        if line.startswith(TAIL_LINE):
            out.append(f"ITEQ st vss {I_TAIL}")
            skipping = True
        elif not (skipping and line.startswith("+")):
            skipping = False
            out.append(line)
    if out.count(f"ITEQ st vss {I_TAIL}") != 1:
        raise SystemExit("the DUT's equalizer tail device is not as expected")
    return "\n".join(out) + "\n"


def build(pdk, refs: dict, wave: list[tuple[float, float]], stage_dir: Path | None = None) -> dict[str, dict]:
    """Compose every unit's relocated deck; write it and its includes when ``stage_dir`` is given."""
    benches, blobs, units = {}, {}, {}
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        netlists = REPO / "design" / "netlist"
        (work / FULLTAIL).write_text(fulltail((netlists / DUT).read_text()))
        for uid, unit in planned(refs).items():
            arm, amp = unit["arm"], unit["amp"]
            if (arm, amp) not in benches:
                subckts = [SIM / "models" / "ref_network.spice", work / FULLTAIL if arm == "fulltail" else netlists / DUT]
                if arm == "loaded":
                    subckts += [netlists / "bandgap_top.inc.spice", netlists / "bias_gen.spice"]
                lines, measure = analyses(arm)
                name = f"rx_fe_reach_{arm}_{amp:.2f}".replace(".", "p") + ".spice"
                directory = gen.write_experiment(
                    "reach", fragment(arm, amp, wave), lines, measure, {"rtrim": "0"} if arm == "loaded" else {},
                    description="see bias_reach_check.py", directory=work / name[:-6], fragment=name,
                    subckts=tuple(os.path.relpath(p, work / name[:-6]) for p in subckts),
                    options=["klu", "method=gear", "abstol=1e-10", "wnflag=1"])
                tb = tb_mod.load(directory)
                files = {}
                for path, data in zip((tb.netlist, *tb.subckts), (tb.captured_netlist(), *tb.captured_subckts()), strict=True):
                    if blobs.setdefault(path.name, data) != data:
                        raise SystemExit(f"two different inputs are both named {path.name}")
                    files[str(path)] = path.name
                benches[arm, amp] = tb, files
            tb, files = benches[arm, amp]
            variant = dataclasses.replace(tb, params={**tb.params, **unit["params"]})
            deck, included = batch.relocate(batch.with_scalars(
                runner.compose_deck(variant, pdk, unit["point"], num_threads=1), variant.measure), pdk, files)
            units[uid] = {"arm": arm, "amp": amp, "point": unit["point"].as_dict(), "params": unit["params"],
                          "scalars": list(variant.measure), "deck_sha256": hashlib.sha256(deck.encode()).hexdigest(),
                          "includes": {name: hashlib.sha256(blobs[name]).hexdigest() for name in included}}
            if stage_dir is not None:
                (stage_dir / f"{uid}.spice").write_text(deck)
    if stage_dir is not None:
        for name, data in blobs.items():
            (stage_dir / name).write_bytes(data)
    return units


def parse_wave(data: bytes) -> list[tuple[float, float]]:
    """The line bench's pin trace at a 1.00 V launch, whole, on its 1 ns grid."""
    times, columns = eye.parse_wrdata(data.decode(), 1, Path("pin.txt"))
    if abs(times[0]) > 1e-15 or len(times) != round(TSTOP_NS) + 1 or abs(times[-1] * 1e9 - TSTOP_NS) > 1e-3:
        raise ValueError("the pin waveform does not cover the launch on the 1 ns grid")
    return [(t * 1e9, v) for t, v in zip(times, columns[0])]


def line_source(stamp: str) -> dict:
    """The pin waveform with its receipt: a finished fleet unit of the committed line bench, at the pinned models."""
    receipt = json.loads((LINE_TREE / "unit.json").read_text())
    data = (LINE_TREE / "pin.txt").read_bytes()
    found = json.loads(LINE_REPORT.read_text())
    source = {"unit": LINE_UNIT, "job_id": c.unit_job(found, LINE_UNIT), "worker_stamp": c.unit_stamp(found, LINE_UNIT),
              "receipt": {k: receipt[k] for k in ("key", "result", "output_sha256")},
              "pin_gz_b64": base64.b64encode(gzip.compress(data, 9, mtime=0)).decode()}
    if issue := line_issue(source, stamp):
        raise SystemExit(f"{LINE_TREE}: {issue}")
    return source


def line_issue(source: dict, stamp: str) -> str | None:
    """Why the archived pin waveform is not the receipted output of the committed line bench, or ``None``."""
    try:
        key, result = source["receipt"]["key"], source["receipt"]["result"]
        status, why = batch.unit_verdict(result)
        if status != "ok" or result["missing_outputs"] != [] or result["id"] != LINE_UNIT:
            return why or "the receipt is not of a completed run of the line unit"
        if key["deck_sha256"] != result["deck_sha256"] or key["deck"] != f"{LINE_UNIT}.spice":
            return "the receipt is not of the line deck"
        if hashlib.sha256(pin_bytes(source)).hexdigest() != source["receipt"]["output_sha256"]["pin.txt"]:
            return "the pin waveform does not match the receipt"
        if key["includes"] != {name: c.file_sha256(REPO / d / name) for name, d in LINE_INCLUDES.items()}:
            return "the line bench or a channel model differs from this checkout"
        if source["worker_stamp"] != stamp or not re.fullmatch(r"klt-sim-[0-9a-f]+", str(source["job_id"])):
            return "no fleet job at the pinned model stamp"
        parse_wave(pin_bytes(source))
        return None
    except (KeyError, TypeError, ValueError, OSError) as exc:
        return f"no usable line receipt: {type(exc).__name__}: {exc}"


def pin_bytes(source: dict) -> bytes:
    return gzip.decompress(base64.b64decode(source["pin_gz_b64"]))


def stage() -> None:
    pdk = c.staging_pdk()
    models = batch.request_models(pdk)
    stamp = models["pdk_expect"]["stamp_sha256"]
    _, refs = r10.calibration(stamp)
    source = line_source(stamp)
    if STAGE.exists():
        shutil.rmtree(STAGE)
    STAGE.mkdir(parents=True)
    units = build(pdk, refs, parse_wave(pin_bytes(source)), STAGE)
    decks = [{"id": uid, "deck": f"stage/{uid}.spice", "outputs": OUTPUTS, "timeout_s": UNIT_TIMEOUT_S} for uid in units]
    request = {"backend": "batch", "models": models, "decks": decks,
               "options": {"timeout_s": UNIT_TIMEOUT_S, "max_workers": c.POOL, "require_pdk_match": True},
               "batch": {"job_timeout_s": c.JOB_TIMEOUT_S}}
    for name, data in ((REQUEST, request), ("units.json", units), ("line.json", source)):
        (BUILD / name).write_text(json.dumps(data, indent=1) + "\n")
    print(f"{len(decks)} decks")


def submit(resume: bool) -> int:
    code, _ = batch.run_fleet(
        BUILD / REQUEST, REPO, outdir=BUILD / "out", report_path=BUILD / "report.json",
        transcript=BUILD / "transcript.log", stdout_path=BUILD / "stdout.json",
        job_flags=("--max-units-per-job", str(MAX_UNITS), "--max-concurrent-jobs", str(c.MAX_CONCURRENT_JOBS),
                   *(["--resume"] if resume else [])), append=True)
    return code


# ---------------------------------------------------------------------------
# reading one unit
# ---------------------------------------------------------------------------

def scalars(meta: dict, text: str) -> dict:
    """Every scalar of a transient that reached its end, or ``ValueError``."""
    m = runner.parse_measurements(text)
    if why_not := c.incomplete(m, meta["scalars"]):
        raise ValueError(why_not)
    if m["transient_end"] < TSTOP_NS * 1e-9 - 1e-12:
        raise ValueError("transient stopped short")
    return {name: m[name] for name in meta["scalars"]}


def grade(waveform: bytes, vdd: float) -> dict:
    """The earlier sequence record's grader on this deck's columns, plus both metrics at every phase."""
    names = [f"d{tag}" for tag in TAGS] + [f"vd{tag}" for tag in CODES]
    times, columns = eye.parse_wrdata(waveform.decode(), len(names), Path(EYE))
    if (len(times) not in (n := round(TSTOP_NS - SAVE_NS), n + 1) or abs(times[-1] * 1e9 - TSTOP_NS) > 1e-3):
        raise ValueError("the output does not hold one sample per ns to the end of the launch")
    levels = pat.scrambled_mlt3(pat.LAUNCHED_BITS)[pat.SCORED_BITS:]
    delay = 5.35 * LEN_M
    result = eye.grade_unit(times, dict(zip(names, columns)), levels, vdd, (delay - 20, delay + 40),
                            t0_s=(pat.T0_NS + pat.SCORED_BITS * pat.UI_NS) * 1e-9)
    out = {"latency_ns": round(result["latency_ns"], 3), "codes": {}, "control_errors": result["control"]["errors"]}
    for tag in CODES:
        s, e = result["codes"][tag]["sequence"], result["codes"][tag]["eye"]
        out["codes"][tag] = {
            "errors": s["errors"], "uis": s["uis"], "sequence_phase_ns": round(s["phase_ns"], 3) % pat.UI_NS,
            "timing_margin_ns": round(s["timing_margin_ns"], 3), "errors_by_level": s["errors_by_level"],
            "both_high": s["both_high"], "errors_by_phase": s["errors_by_phase"],
            "slicing_margin_mv": round(1e3 * e["margin_v"], 2), "margin_phase_ns": round(e["margin_phase_ns"], 3) % pat.UI_NS,
            "slicing_width_ns": e["slicing_width_ns"], "eye_height_mv": round(e["height_mv"], 2),
            "amplitude_mv": round(1e3 * e["amplitude_v"], 2),
            "margin_by_phase_mv": [round(1e3 * m, 1) for _, _, m in e["profile"]]}
    return out


def solver_counts(log: str) -> dict:
    return {"stepping_failures": log.count("stepping failed"), "transient_ops": log.count("Transient op started")}


def read_unit(uid: str, meta: dict, found: dict, stamp: str) -> dict:
    """The scalars, grades and execution of one verified fleet unit, or ``ValueError``."""
    data = c.verified_check_outputs(uid, meta, found, stamp, BUILD, OUTPUTS)
    execution = c.execution_evidence(uid, found, BUILD, {batch.SCALARS: data[batch.SCALARS]})
    log = "\n".join(c.stream_text(BUILD / "out" / uid / name) or "" for name in c.STREAMS)
    return {"measurements": scalars(meta, execution["outputs"][batch.SCALARS]), "grade": grade(data[EYE], meta["point"]["vdd"]),
            **solver_counts(log), "execution": execution}


if __name__ == "__main__":
    command, args = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    if command == "stage" and not args:
        stage()
    elif command == "submit" and args in ([], ["--resume"]):
        sys.exit(submit(bool(args)))
    elif command == "local" and len(args) == 1:
        sys.exit(batch.run_local(BUILD / REQUEST, args[0], cwd=REPO, drop_pdk_match=True))
    else:
        sys.exit(__doc__)
