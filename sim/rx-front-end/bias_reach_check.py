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
  splittail candidate, 1.00 V: ``loaded`` with MTEQ split into two half tails at
            the pair's sources, so RSA / RSB carry no bias current
  gate1v    diagnostic, 1.00 V: ``ideal`` with a selected boost gate at 1 V,
            as the committed replay bench drives it, not at the supply

``ideal`` and ``gate1v`` also run at tt / 27 C / 3.30 V / 1.00 V, where
``gate1v`` repeats the nominal unit of the earlier sequence record.

  python3 sim/rx-front-end/bias_reach_check.py stage main|split
  python3 sim/rx-front-end/bias_reach_check.py submit main|split [--resume]
  python3 sim/rx-front-end/bias_reach_check.py collect [--note TEXT] [--findings FILE]
  python3 sim/rx-front-end/bias_reach_check.py recheck <record.json>
  python3 sim/rx-front-end/bias_reach_check.py local <unit-id>

``split`` is the candidate arm's own request and ``main`` the other four.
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

_named_point = c.point_issue


def _point_issue(uid: str, point: dict, expected: dict[str, dict]) -> str | None:
    """Unit names here end in the launch level, after the point the shared check looks for."""
    return _named_point(re.sub(r"_a[01]p\d\d$", "", uid), point, expected)


# ``c`` is this script's own instance of the campaign, so no other user sees this.
c.point_issue = _point_issue

#: One fleet request, staging and output tree per group of arms.
BUILDS = {"main": HERE / "_build" / "bias-reach", "split": HERE / "_build" / "bias-reach-split"}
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
ARMS = {"loaded": AMPS, "ideal": AMPS, "fulltail": (1.0,), "gate1v": (1.0,), "splittail": (1.0,)}
GROUP = {arm: "split" if arm == "splittail" else "main" for arm in ARMS}
#: The arms on the bias generator; the others take 50 uA.
REAL = ("loaded", "splittail")
TYPICAL_ARMS = ("ideal", "gate1v")
EYE, OUTPUTS = "eye.txt", [batch.SCALARS, "eye.txt"]
#: Codes as ``b1 b0``. Code 01 selects the weaker branch alone.
EYE_CODE = "01"
CODES = tuple(tag for tag, _, _ in gen.CODES)
TAGS = (*CODES, gen.SABOTAGE)
UNIT_TIMEOUT_S = 1800
#: A loaded unit takes about a quarter hour and eight run at once, so two rounds fit one job.
MAX_UNITS = 16
LEN_M = 100
I_TAIL = "205u"
DUT = "eth_rx_fe.spice"
VARIANTS = {"fulltail": "eth_rx_fe_fulltail.spice", "splittail": "eth_rx_fe_splittail.spice"}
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
SUFFIX = "-bias-reach"


def planned(refs: dict) -> dict[str, dict]:
    """``unit id -> {arm, point, amp, params}``."""
    loaded = loaded_points()
    points = {p.corner_id: p for p in c.points()}
    out = {}
    for arm, amps in ARMS.items():
        for cid in (*loaded, *((TYP_ID,) if arm in TYPICAL_ARMS else ())):
            for amp in (1.0,) if cid == TYP_ID else amps:
                uid = f"{arm}_{cid}_a{amp:.2f}".replace("a0.", "a0p").replace("a1.", "a1p")
                code = {"rtrim": refs[points[cid].corner.name]["code"]} if arm in REAL else {}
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
        if arm not in REAL:
            out.append(f"Iib_{tag} avdd ibias_{tag} {gen.I_BIAS}")
        out.append(f"Xd{tag} rxp rxn avdd vss vrefp_{tag} vrefn_{tag} b0_{tag} b1_{tag} "
                   f"eqp{tag} eqn{tag} sp{tag} sn{tag} ibias_{tag} eth_rx_fe")
    if arm in REAL:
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
    devices = {"fulltail": (), "splittail": ("xmteqa", "xmteqb")}.get(arm, ("xmteq",))

    def tail(tag: str) -> str:
        return "+".join(f"@m.xd{tag}.{d}.m0[id]" for d in devices) or I_TAIL

    def drain(tag: str) -> str:
        """The tail's drain node; of a split tail, the lower of the two."""
        p, n = f"v(xd{tag}.esp)", f"v(xd{tag}.esn)"
        return f"({p}+{n}-abs({p}-{n}))/2" if arm == "splittail" else f"v(xd{tag}.st)"

    lines = [*([OPTRAN] if arm in REAL else []), "op"]
    at_op = {"irx_op": "@m.xd00.xmbn.m0[id]", "itail_op": tail("00"), "vst_op": drain("00"), "vibias_op": "v(ibias_00)",
             "vfp_op": "v(xd00.fp)", "eqcm_op": "(v(eqp00)+v(eqn00))/2",
             **({"vdsat_op": f"@m.xd00.{devices[0]}.m0[vdsat]"} if devices else {}),
             **({"vref_op": "v(vref)"} if arm in REAL else {})}
    lines += [f"let {name} = {expr}" for name, expr in at_op.items()]
    measure = {name: f"op1.{name}" for name in at_op}
    saved = [f"@m.xd{tag}.xmbn.m0[id]" for tag in CODES] + [f"@m.xd{tag}.{d}.m0[id]" for tag in CODES for d in devices]
    lines += ["save all " + " ".join(saved), "set interp", f"tran 1n {TSTOP_NS:g}n {SAVE_NS:g}n"]
    lines += [f"let vd{tag} = v(eqp{tag})-v(eqn{tag})" for tag in CODES]
    lines += [f"let d{tag} = v(sp{tag}) + 3*v(sn{tag})" for tag in TAGS]
    lines.append(f"wrdata {EYE} " + " ".join([f"d{tag}" for tag in TAGS] + [f"vd{tag}" for tag in CODES]))

    def meas(name: str, kind: str, vector: str, window: str) -> None:
        lo, hi = WINDOWS[window]
        lines.append(f"meas tran {name} {kind} {vector} from={lo:g}n to={hi:g}n")
        measure[name] = f"tran1.{name}"

    for tag in CODES:
        lines += [f"let irx{tag} = @m.xd{tag}.xmbn.m0[id]", f"let st{tag} = {drain(tag)}", f"let cm{tag} = (v(eqp{tag})+v(eqn{tag}))/2"]
        if devices:
            lines.append(f"let itail{tag} = {tail(tag)}")
        for w in WINDOWS:
            meas(f"irx{tag}_{w}", "avg", f"irx{tag}", w)
        for w in ("w2", "w3"):
            meas(f"cm{tag}_{w}", "avg", f"cm{tag}", w)
            meas(f"stmin{tag}_{w}", "min", f"st{tag}", w)
            if devices:
                meas(f"itail{tag}_{w}", "avg", f"itail{tag}", w)
    if arm in REAL:
        lines += ["let genref = v(vref)", "let pb = v(xbias_00.pbias)"]
        for w in WINDOWS:
            meas(f"vref_{w}", "avg", "genref", w)
            meas(f"pbias_{w}", "avg", "pb", w)
    measure["transient_end"] = "vecmax(time)"
    return lines, measure


def variant_netlist(arm: str, netlist: str) -> str:
    """The DUT with the equalizer tail device replaced by an ideal sink, or split between the pair's sources."""
    device = re.search(r"^XMTEQ (st)( ibias vss vss nfet_03v3 .*\n\+.* )m=4\n", netlist, re.M)
    if not device or netlist.count("\nXMTEQ ") != 1:
        raise SystemExit("the DUT's equalizer tail device is not as expected")
    new = (f"ITEQ st vss {I_TAIL}\n" if arm == "fulltail"
           else "".join(f"XMTEQ{x} {node}{device[2]}m=2\n" for x, node in (("A", "esp"), ("B", "esn"))))
    return netlist.replace(device[0], new)


def build(pdk, refs: dict, wave: list[tuple[float, float]], group: str | None = None, stage_dir: Path | None = None) -> dict[str, dict]:
    """Compose every unit's (or one group's) relocated deck; write it and its includes when ``stage_dir`` is given."""
    benches, blobs, units = {}, {}, {}
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        netlists = REPO / "design" / "netlist"
        for arm, name in VARIANTS.items():
            (work / name).write_text(variant_netlist(arm, (netlists / DUT).read_text()))
        for uid, unit in planned(refs).items():
            arm, amp = unit["arm"], unit["amp"]
            if group not in (None, GROUP[arm]):
                continue
            if (arm, amp) not in benches:
                subckts = [SIM / "models" / "ref_network.spice", work / VARIANTS[arm] if arm in VARIANTS else netlists / DUT]
                if arm in REAL:
                    subckts += [netlists / "bandgap_top.inc.spice", netlists / "bias_gen.spice"]
                lines, measure = analyses(arm)
                name = f"rx_fe_reach_{arm}_{amp:.2f}".replace(".", "p") + ".spice"
                directory = gen.write_experiment(
                    "reach", fragment(arm, amp, wave), lines, measure, {"rtrim": "0"} if arm in REAL else {},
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


def stage(group: str) -> None:
    out, decks_dir = BUILDS[group], BUILDS[group] / "stage"
    pdk = c.staging_pdk()
    models = batch.request_models(pdk)
    stamp = models["pdk_expect"]["stamp_sha256"]
    _, refs = r10.calibration(stamp)
    source = line_source(stamp)
    if decks_dir.exists():
        shutil.rmtree(decks_dir)
    decks_dir.mkdir(parents=True)
    units = build(pdk, refs, parse_wave(pin_bytes(source)), group, decks_dir)
    decks = [{"id": uid, "deck": f"stage/{uid}.spice", "outputs": OUTPUTS, "timeout_s": UNIT_TIMEOUT_S} for uid in units]
    request = {"backend": "batch", "models": models, "decks": decks,
               "options": {"timeout_s": UNIT_TIMEOUT_S, "max_workers": c.POOL, "require_pdk_match": True},
               "batch": {"job_timeout_s": c.JOB_TIMEOUT_S}}
    for name, data in ((REQUEST, request), ("units.json", units), ("line.json", source)):
        (out / name).write_text(json.dumps(data, indent=1) + "\n")
    print(f"{len(decks)} decks")


def submit(group: str, resume: bool) -> int:
    out = BUILDS[group]
    code, _ = batch.run_fleet(
        out / REQUEST, REPO, outdir=out / "out", report_path=out / "report.json",
        transcript=out / "transcript.log", stdout_path=out / "stdout.json",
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


def margin_by_level(times: list[float], vd: list[float], levels: list[int], phase_s: float, t0_s: float) -> dict:
    """The slicing margin's two parts at its phase, mV: zero-level samples inside the thresholds, outer samples past them."""
    samples = eye._samples(vd, times[0], times[1] - times[0], [t0_s + k * eye.UI_S + phase_s - times[0] for k in range(len(levels))])
    zero = min(eye.VTH - abs(s) for s, level in zip(samples, levels) if level == 0)
    outer = min(-level * s - eye.VTH for s, level in zip(samples, levels) if level)
    return {"zero": round(1e3 * zero, 2), "outer": round(1e3 * outer, 2)}


def grade(waveform: bytes, vdd: float) -> dict:
    """The earlier sequence record's grader on this deck's columns, plus both metrics at every phase."""
    names = [f"d{tag}" for tag in TAGS] + [f"vd{tag}" for tag in CODES]
    times, columns = eye.parse_wrdata(waveform.decode(), len(names), Path(EYE))
    if (len(times) not in (n := round(TSTOP_NS - SAVE_NS), n + 1) or abs(times[-1] * 1e9 - TSTOP_NS) > 1e-3):
        raise ValueError("the output does not hold one sample per ns to the end of the launch")
    levels = pat.scrambled_mlt3(pat.LAUNCHED_BITS)[pat.SCORED_BITS:]
    delay = 5.35 * LEN_M
    t0_s, column = (pat.T0_NS + pat.SCORED_BITS * pat.UI_NS) * 1e-9, dict(zip(names, columns))
    result = eye.grade_unit(times, column, levels, vdd, (delay - 20, delay + 40), t0_s=t0_s)
    out = {"latency_ns": round(result["latency_ns"], 3), "codes": {}, "control_errors": result["control"]["errors"]}
    for tag in CODES:
        s, e = result["codes"][tag]["sequence"], result["codes"][tag]["eye"]
        at = max(e["profile"], key=lambda row: row[2])[0] * 1e-9
        out["codes"][tag] = {
            "margin_by_level_mv": margin_by_level(times, column[f"vd{tag}"], levels, at, t0_s),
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


def read_unit(uid: str, meta: dict, found: dict, stamp: str, out: Path) -> dict:
    """The scalars, grades and execution of one verified fleet unit, or ``ValueError``."""
    data = c.verified_check_outputs(uid, meta, found, stamp, out, OUTPUTS)
    execution = c.execution_evidence(uid, found, out, {batch.SCALARS: data[batch.SCALARS]})
    log = "\n".join(c.stream_text(out / "out" / uid / name) or "" for name in c.STREAMS)
    return {"measurements": scalars(meta, execution["outputs"][batch.SCALARS]), "grade": grade(data[EYE], meta["point"]["vdd"]),
            **solver_counts(log), "execution": execution}


def expected_units(stamp: str, source: dict) -> tuple[str, dict]:
    """Rebuild the plan offline from the archived pin waveform. Relocation removes the local PDK path."""
    digest, refs = r10.calibration(stamp)
    return digest, build(c.pinned_pdk(), refs, parse_wave(pin_bytes(source)))


def collect(note: str | None = None, findings: str | None = None) -> int:
    source = json.loads((BUILDS["main"] / "line.json").read_text())
    stamp = c.followup_stamp(BUILDS["main"] / REQUEST)
    if issue := line_issue(source, stamp):
        raise SystemExit(issue)
    digest, plan = expected_units(stamp, source)
    units, jobs = json.loads(json.dumps(plan)), set()
    for group, out in BUILDS.items():
        if c.followup_stamp(out / REQUEST) != stamp or json.loads((out / "units.json").read_text()) != {
                uid: u for uid, u in units.items() if GROUP[u["arm"]] == group}:
            raise SystemExit(f"the staged {group} units are not the ones this check plans: stage again")
    for group, out in BUILDS.items():
        found = c.read_json(out / "report.json")
        remote = (found.get("environment") or {}).get("remote") or {}
        jobs |= {str(s["job_id"]) for s in remote.get("shards") or [remote] if s.get("job_id")}
        for uid, meta in units.items():
            if GROUP[meta["arm"]] != group:
                continue
            try:
                meta.update(read_unit(uid, meta, found, stamp, out), status="pass")
            except (ValueError, KeyError, TypeError, OSError) as exc:
                meta["status"] = f"rejected: {type(exc).__name__}: {exc}"
    git = report.git_provenance(REPO)
    record_id, bundle = report.reserve_record_id(REPO, HERE, git=git, companion_suffixes=(f"{SUFFIX}.md", f"{SUFFIX}.json"))
    record = {"record_id": record_id, "git": git, "note": note, "findings": findings, "pdk_variant": c.PDK_VARIANT,
              "stamp_sha256": stamp, "calibration": r10.SOURCE.name, "calibration_sha256": digest,
              "loaded_record": LOADED.name, "loaded_record_sha256": c.file_sha256(LOADED), "line": source,
              "jobs": sorted(jobs), "units": units}
    c.publish_record(bundle, RECORDS / f"{record_id}{SUFFIX}.md", markdown(record), record)
    graded = sum(u["status"] == "pass" for u in units.values())
    print(f"{graded} of {len(units)} units graded")
    return 0 if graded == len(units) else 1


def unit_issue(uid: str, unit: dict, stamp: str) -> str | None:
    """Why an archived unit's receipt does not cover its deck, scalars and graded waveform, or ``None``."""
    try:
        key, result, outputs = (unit["execution"]["receipt"][k] for k in ("key", "result", "output_sha256"))
        # The waveform is archived by digest alone, so the shared check sees the receipt without it.
        if not sorted(key["outputs"]) == sorted(result["outputs"]) == sorted(outputs) == sorted(OUTPUTS):
            return "the receipt does not list the scalars and the waveform"
        if not re.fullmatch(r"[0-9a-f]{64}", str(outputs[EYE])):
            return "the receipt has no digest of the waveform"
        kept = {**unit["execution"]["receipt"], "key": {**key, "outputs": [batch.SCALARS]},
                "result": {**result, "outputs": [batch.SCALARS]}, "output_sha256": {batch.SCALARS: outputs[batch.SCALARS]}}
        execution = {**unit["execution"], "receipt": kept}
        if issue := c.archived_execution_issue(uid, {**unit, "execution": execution}, stamp, [batch.SCALARS]):
            return issue
        if scalars(unit, execution["outputs"][batch.SCALARS]) != unit["measurements"]:
            return "the archived scalars do not give the recorded measurements"
        return None
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        return f"no usable archived receipt: {type(exc).__name__}: {exc}"


def recheck(path: Path) -> list[str]:
    """Problems with a committed record: its inputs, plan, receipts, scalars and Markdown."""
    record = json.loads(path.read_text())
    stamp = record["stamp_sha256"]
    if issue := line_issue(record["line"], stamp):
        return [issue]
    digest, plan = expected_units(stamp, record["line"])
    problems = [] if digest == record["calibration_sha256"] else ["the calibration record differs"]
    if c.file_sha256(LOADED) != record["loaded_record_sha256"]:
        problems.append("the loaded record differs")
    plan = json.loads(json.dumps(plan))
    if set(plan) != set(record["units"]):
        problems.append("the record does not hold the planned units")
    for uid, unit in record["units"].items():
        if {k: unit.get(k) for k in plan.get(uid, {})} != plan.get(uid):
            problems.append(f"{uid}: not the planned unit")
        elif unit["status"] == "pass" and (issue := unit_issue(uid, unit, stamp)):
            problems.append(f"{uid}: {issue}")
    if markdown(record) != path.with_suffix(".md").read_text():
        problems.append("the Markdown is not what the record gives")
    return problems


# ---------------------------------------------------------------------------
# tables
# ---------------------------------------------------------------------------

def passes(code: dict) -> bool:
    """The screen: no sequence error at the sequence phase and a positive slicing margin at the margin phase."""
    return code["errors"] == 0 and code["slicing_margin_mv"] > 0


def unit_of(units: dict, arm: str, cid: str, amp: float) -> dict | None:
    found = [u for u in units.values() if (u["arm"], u["point"]["corner_id"], u["amp"]) == (arm, cid, amp) and u["status"] == "pass"]
    return found[0] if found else None


def passing(unit: dict | None) -> list[str] | None:
    return None if unit is None else [tag for tag in CODES if passes(unit["grade"]["codes"][tag])]


def listed(codes: list[str] | None) -> str:
    return "not graded" if codes is None else ", ".join(codes) or "none"


def short(unit: dict | None, tag: str) -> str:
    """``errors / margin`` of one code."""
    if unit is None:
        return "not graded"
    g = unit["grade"]["codes"][tag]
    return f"{g['errors']} / {g['slicing_margin_mv']:+.0f}" + (" ✓" if passes(g) else "")


def settling(unit: dict) -> float:
    """Largest relative distance of a window mean of irx from the scored window's mean, over the codes."""
    m, worst = unit["measurements"], 0.0
    for tag in CODES:
        scored = (m[f"irx{tag}_w2"] + m[f"irx{tag}_w3"]) / 2
        worst = max(worst, *(abs(m[f"irx{tag}_{w}"] / scored - 1) for w in WINDOWS))
    return worst


def comparison(units: dict, points: list[str]) -> list[dict]:
    """Every PVT point and launch: the codes that pass the screen in each bias case."""
    return [{"cid": cid, "amp": amp, **{arm: passing(unit_of(units, arm, cid, amp)) for arm in ("loaded", "ideal")}}
            for cid in points for amp in AMPS]


def summary_lines(rows: list[dict]) -> list[str]:
    graded = [r for r in rows if r["loaded"] is not None and r["ideal"] is not None]
    changed = [r for r in graded if bool(r["loaded"]) != bool(r["ideal"])]
    lines = ["| launch, V peak | pairs graded | loaded: a code passes | ideal: a code passes | both | loaded only | ideal only | neither |",
             "|---|---|---|---|---|---|---|---|"]
    for amp in AMPS:
        at = [(bool(r["loaded"]), bool(r["ideal"])) for r in graded if r["amp"] == amp]
        lines.append(f"| {amp:.2f} | {len(at)} of {POINT_COUNT} | {sum(a for a, _ in at)} | {sum(b for _, b in at)} | {at.count((True, True))} | "
                     f"{at.count((True, False))} | {at.count((False, True))} | {at.count((False, False))} |")
    lines += ["", "Passing codes that differ between the bias cases: " + ("; ".join(
        f"{r['cid']} at {r['amp']:.2f} V (loaded {listed(r['loaded'])}, ideal {listed(r['ideal'])})"
        for r in graded if r["loaded"] != r["ideal"]) or "none") + ".", "",
        "Pairs where whether any code passes changes: " + ("; ".join(f"{r['cid']} at {r['amp']:.2f} V" for r in changed) or "none") + "."]
    return lines


def markdown(record: dict) -> str:
    units = record["units"]
    good = {u: v for u, v in units.items() if v["status"] == "pass"}
    points = list(dict.fromkeys(u["point"]["corner_id"] for u in units.values() if u["arm"] == "loaded"))
    rows = comparison(units, points)
    includes = {name: digest for u in units.values() for name, digest in u["includes"].items()}
    line = record["line"]
    lines = [
        f"# 100 m sequence check on the loaded bias at the 21 headroom-limited points ({record['record_id']})", "",
        "- **Issue**: #222. **Evidence class**: schematic (pre-layout), best fixed phase with the launched sequence known. "
        "It scores no spec row: row 17 needs the recovered-phase RMII method of spec section 6.1, mismatch and an extracted netlist.",
        f"- Git commit `{record['git']['commit'][:12]}` ({'dirty' if record['git']['dirty'] else 'clean'}). "
        f"Each counted unit matched worker PDK `{record['pdk_variant']}` and model stamp `{record['stamp_sha256'][:16]}`.",
        "- **DUT**: " + "; ".join(f"{n} {includes[n][:16]}" for n in (DUT, "bias_gen.spice", "bandgap_top.inc.spice") if n in includes) + " (sha256).",
        "- **Deck inputs** (sha256): " + "; ".join(f"{n} {d[:16]}" for n, d in sorted(includes.items())
                                                 if n not in (DUT, "bias_gen.spice", "bandgap_top.inc.spice")) + ". The JSON holds every unit's deck digest.",
        f"- **Launch**: the spec section 4.4 source, 100 m channel and RX magnetics ran once at 1.00 V peak in `{line['unit']}` "
        f"of fleet job {line['job_id']} (`pin.txt` {line['receipt']['output_sha256']['pin.txt'][:16]}, same model stamp). "
        "The JSON archives that pin waveform. Each deck replays it scaled to the launch level.",
        f"- **Calibration**: reference codes from [`{record['calibration']}`](../../bias-gen/records/{record['calibration']}) "
        f"(SHA-256 `{record['calibration_sha256'][:16]}`), chosen at 27 °C / 3.30 V per process case and held. The points are the provisioned "
        f"units of [`{record['loaded_record']}`](../../bias-gen/records/{record['loaded_record']}) "
        f"(SHA-256 `{record['loaded_record_sha256'][:16]}`) with the equalizer tail below saturation.",
        "- **Fleet jobs**: " + ", ".join(record["jobs"]) + ".",
        f"- **Units**: {len(good)} of {len(units)} graded ("
        + ", ".join(f"{arm} {sum(u['arm'] == arm for u in good.values())} of {sum(u['arm'] == arm for u in units.values())}" for arm in ARMS)
        + "). Each has a report row, a worker receipt of the staged deck and includes, and outputs matching the receipt. The JSON keeps the "
          "receipts with their jobs, the scalars and the grades. The 1 ns output waveforms are kept by digest only.",
        *([f"- **Note**: {record['note']}"] if record["note"] else []), "",
        *([record["findings"].strip(), ""] if record["findings"] else []),
        "## Method", "",
        f"- Every deck holds four front ends (codes 00, 01, 10, 11) and one with its reference pair swapped. Both bias cases share the DUT, "
        f"the pin waveform, the solver options, the ideal references tracking each equalizer output common mode at +/- {gen.VTH} V, and the scored window: "
        f"bits {pat.SCORED_BITS} to {pat.LAUNCHED_BITS - 1} of scrambled IDLE, {pat.SCORED_BITS} UIs, after {pat.SCORED_BITS} UIs of traffic.",
        "- `loaded` feeds each `ibias` from its own `bias_gen` on one bandgap, as `sim/bias-rx-ac` does. `ideal` feeds 50 µA.",
        "- A selected boost gate (`b0`, `b1`) is at the supply. The committed replay bench (`gen_benches.py`) drives it at 1 V. The `gate1v` units measure that difference.",
        "- **Sequence errors**: of the eight 1 ns sampling phases of one UI, the one with the fewest errors, then the widest timing margin. One phase is fixed per unit and code.",
        "- **Slicing margin**: the worst signed distance of a scored sample of v(eqp) - v(eqn) to +/- 450 mV, at the 0.25 ns phase that maximizes it. "
        "It is taken at the slicer input and the errors at the slicer output, so the slicer's delay lies between the two phases and they are chosen independently.",
        "- **Screen**: a code passes with 0 errors and a positive slicing margin.", "",
        "## Screen by launch", "", *summary_lines(rows), "",
        "| point | " + " | ".join(f"{amp:.2f} V: loaded / ideal" for amp in AMPS) + " |", "|---|" + "---|" * len(AMPS)]
    for cid in points:
        lines.append(f"| {cid} | " + " | ".join(
            f"{listed(r['loaded'])} / {listed(r['ideal'])}" for r in rows if r["cid"] == cid) + " |")
    lines += miss_lines(units, points) + bias_lines(units, points) + settling_lines(units) + diagnostic_lines(units, points) + eye_lines(units, points) + code_lines(units, points)
    rejected = [f"- {u}: {v['status']}" for u, v in units.items() if u not in good]
    lines += ["", "## Missing or inconclusive units", "", *(rejected or ["None."])]
    return "\n".join(lines) + "\n"


def closest(unit: dict) -> str:
    """The code nearest to passing: fewest errors among those with the largest slicing margin first."""
    codes = unit["grade"]["codes"]
    return max(CODES, key=lambda t: (codes[t]["slicing_margin_mv"], -codes[t]["errors"]))


def miss_lines(units: dict, points: list[str]) -> list[str]:
    """Every loaded miss beside the control and, at 1.00 V, the two arms whose tail has its current."""
    lines = ["", "## Where the loaded case misses", "",
             "A miss is a point and launch where no code passes. The code shown is the one with the largest loaded slicing margin. Its margin is split into the "
             "zero-level samples (room left inside the thresholds) and the outer-level samples (distance past them). Cells of the other arms are that arm's passing codes, "
             "then errors / margin in mV of the same code. Headroom is implicated where an arm that restores the tail current passes and the loaded case does not.", "",
             "| point | launch, V | code | errors | zero-level / outer-level margin, mV | ideal | fulltail | splittail | reading |", "|---|" + "---|" * 8]
    count = 0
    for cid in points:
        for amp in AMPS:
            u = unit_of(units, "loaded", cid, amp)
            if u is None or passing(u):
                continue
            count += 1
            t = closest(u)
            g = u["grade"]["codes"][t]
            others = {arm: unit_of(units, arm, cid, amp) for arm in ("ideal", "fulltail", "splittail")}
            cells = ["not run" if arm in VARIANTS and amp != 1.0 else "not graded" if o is None else f"{listed(passing(o))}; {short(o, t)}"
                     for arm, o in others.items()]
            restored = [passing(others[arm]) for arm in VARIANTS]
            reading = ("no diagnostic at this launch" if amp != 1.0 else "headroom implicated" if any(restored)
                       else "incomplete" if None in restored else "headroom not implicated")
            control = "incomplete" if others["ideal"] is None else "control also misses" if not passing(others["ideal"]) else "control passes"
            lines.append(f"| {cid} | {amp:.2f} | {t} | {g['errors']} | {g['margin_by_level_mv']['zero']:+.1f} / {g['margin_by_level_mv']['outer']:+.1f} | "
                         + " | ".join(cells) + f" | {control}; {reading} |")
    return lines if count else [*lines[:2], "", "None."]


def bias_lines(units: dict, points: list[str]) -> list[str]:
    lines = ["", "## Bias and tail headroom", "",
             "Operating point, from the 1.00 V unit. Headroom is the tail drain voltage less the device's saturation voltage. "
             "The traffic columns are over the scored window and the four codes: the mean tail current and the lowest drain voltage.", "",
             "| point | code | irx, µA | loaded tail, µA (/ irx) | loaded drain / saturation voltage, V | loaded headroom, mV | ideal tail, µA | ideal headroom, mV | "
             "loaded tail in traffic, µA | loaded drain minimum in traffic, mV | transient operating points |", "|---|" + "---|" * 10]
    for cid in points:
        u, i = unit_of(units, "loaded", cid, 1.0), unit_of(units, "ideal", cid, 1.0)
        if u is None or i is None:
            lines.append(f"| {cid} | not graded |" + " |" * 9)
            continue
        m, n = u["measurements"], i["measurements"]
        mean = [5e5 * (m[f"itail{t}_w2"] + m[f"itail{t}_w3"]) for t in CODES]
        low = [1e3 * min(m[f"stmin{t}_w2"], m[f"stmin{t}_w3"]) for t in CODES]
        lines.append(f"| {cid} | {u['params']['rtrim']} | {1e6 * m['irx_op']:.2f} | {1e6 * m['itail_op']:.1f} ({m['itail_op'] / m['irx_op']:.3f}) | "
                     f"{m['vst_op']:.4f} / {m['vdsat_op']:.4f} | {1e3 * (m['vst_op'] - m['vdsat_op']):+.1f} | {1e6 * n['itail_op']:.1f} | "
                     f"{1e3 * (n['vst_op'] - n['vdsat_op']):+.1f} | {min(mean):.1f} to {max(mean):.1f} | {min(low):.1f} | {u['transient_ops']} |")
    return lines


def settling_lines(units: dict) -> list[str]:
    have = {uid: u for uid, u in units.items() if u["arm"] == "loaded" and u["status"] == "pass"}
    if not have:
        return []
    worst = max(have, key=lambda uid: settling(have[uid]))
    shift = max(have, key=lambda uid: abs(mean_irx(have[uid]) / have[uid]["measurements"]["irx_op"] - 1))
    def drift(u: dict, name: str) -> float:
        values = [u["measurements"][f"{name}_{w}"] for w in WINDOWS]
        return max(values) - min(values)
    late = [uid for uid, u in have.items() if settling(u) > SETTLED]
    return ["", "## Settling of the loaded generator", "",
            f"Each transient starts from an operating point, then runs {SCORE_NS / 1e3:.2f} µs, all but the channel delay and 16 ns under traffic, before the scored window. "
            "The mean of `irx` is taken over two 2.048 µs windows before it and over each of its halves. "
            f"The criterion, fixed before the launch, is that every window mean is within {100 * SETTLED:g} % of the scored mean.", "",
            f"- {len(have) - len(late)} of {len(have)} loaded units meet it. The largest difference is {100 * settling(have[worst]):.4f} % ({worst})."
            + (f" Not settled: {', '.join(late)}." if late else ""),
            f"- The largest shift of the scored mean from the operating point is {100 * (mean_irx(have[shift]) / have[shift]['measurements']['irx_op'] - 1):+.4f} % ({shift}).",
            f"- Across the windows the bandgap reference moves by at most {1e6 * max(drift(u, 'vref') for u in have.values()):.0f} µV and the generator's gate line "
            f"`pbias` by at most {1e6 * max(drift(u, 'pbias') for u in have.values()):.0f} µV. These window means carry seven digits, so they resolve 1 µV.",
            f"- {sum(u['transient_ops'] > 0 for u in have.values())} loaded units used a 500 µs transient operating point."]


def mean_irx(unit: dict) -> float:
    return (unit["measurements"]["irx00_w2"] + unit["measurements"]["irx00_w3"]) / 2


def diagnostic_lines(units: dict, points: list[str]) -> list[str]:
    lines = ["", "## Diagnostics at 1.00 V: full tail current, split tail and 1 V boost gates", "",
             f"Cells are errors of {pat.SCORED_BITS} / slicing margin in mV, with ✓ where the code passes. `fulltail` replaces the tail device by an ideal 205 µA sink, "
             "so its drain node may sit below ground. It is not a realizable circuit. `splittail` is the loaded bias with the tail device split into two halves at the "
             "sources of the pair, so the degeneration resistors carry no bias current. `gate1v` is the ideal bias with selected boost gates at 1 V. "
             "The drain and tail columns are the operating point.", "",
             "| point | arm | tail drain, mV | tail, µA | 00 | 01 | 10 | 11 |", "|---|" + "---|" * 7]
    for cid in (*points, TYP_ID):
        for arm in ARMS:
            if cid == TYP_ID and arm not in TYPICAL_ARMS:
                continue
            u = unit_of(units, arm, cid, 1.0)
            bias = f"{1e3 * u['measurements']['vst_op']:.1f} | {1e6 * u['measurements']['itail_op']:.1f}" if u else " | "
            lines.append(f"| {cid} | {arm} | {bias} | " + " | ".join(short(u, t) for t in CODES) + " |")
    u = unit_of(units, "gate1v", TYP_ID, 1.0)
    if u:
        earlier = json.loads(EARLIER.read_text())["units"][EARLIER_UNIT]["transient"]["codes"]
        lines += ["", f"The `gate1v` unit at {TYP_ID} repeats `{EARLIER_UNIT}` of [`{EARLIER.stem}`]({EARLIER.stem}.md): " + "; ".join(
            f"code {t} {u['grade']['codes'][t]['errors']} errors and {u['grade']['codes'][t]['slicing_margin_mv']:+.1f} mV here, "
            f"{earlier[t]['sequence']['errors']} and {1e3 * earlier[t]['eye']['margin_v']:+.1f} mV there" for t in CODES) + "."]
    return lines


def eye_lines(units: dict, points: list[str]) -> list[str]:
    """What the tail current does to the eye of the one code that decodes everywhere, apart from the threshold."""
    arms = ("loaded", "fulltail", "splittail")
    lines = ["", f"## Code {EYE_CODE} at 1.00 V: the eye with and without the tail current", "",
             "Eye height is the smaller opening between adjacent levels at its best phase and does not depend on the threshold. "
             "Zero and outer are the two parts of the slicing margin at +/- 450 mV, as above. All in mV.", "",
             "| point | " + " | ".join(f"{arm}: eye / amplitude | {arm}: zero / outer" for arm in arms) + " |", "|---|" + "---|" * 6]
    for cid in points:
        cells = []
        for arm in arms:
            u = unit_of(units, arm, cid, 1.0)
            g = u and u["grade"]["codes"][EYE_CODE]
            cells += [f"{g['eye_height_mv']:.0f} / {g['amplitude_mv']:.0f}", f"{g['margin_by_level_mv']['zero']:+.0f} / {g['margin_by_level_mv']['outer']:+.0f}"] if g else ["not graded", ""]
        lines.append(f"| {cid} | " + " | ".join(cells) + " |")
    return lines


def code_lines(units: dict, points: list[str]) -> list[str]:
    def cells(u: dict | None, t: str) -> str:
        if u is None:
            return "not graded | | |"
        g = u["grade"]["codes"][t]
        return (f"{g['errors']} of {g['uis']} ({g['sequence_phase_ns']:g}, {g['timing_margin_ns']:g}) | "
                f"{g['slicing_margin_mv']:+.1f} ({g['margin_phase_ns']:g}) | {g['eye_height_mv']:.0f} / {g['amplitude_mv']:.0f} |")
    controls = [u["grade"]["control_errors"] for u in units.values() if u["status"] == "pass"]
    lines = ["", "## Every point, launch and code", "",
             "Errors of scored UIs (sampling phase in the UI in ns, timing margin in ns), slicing margin in mV (its phase in ns), and eye height / outer-level amplitude in mV at the best eye phase. "
             + (f"The swapped-reference instance makes {' to '.join(str(n) for n in sorted({min(controls), max(controls)}))} errors in every graded unit." if controls else ""), "",
             "| point | launch, V | code | loaded errors | loaded margin | loaded eye / amplitude | ideal errors | ideal margin | ideal eye / amplitude |", "|---|" + "---|" * 8]
    for cid in points:
        for amp in AMPS:
            pair = [unit_of(units, arm, cid, amp) for arm in ("loaded", "ideal")]
            lines += [f"| {cid} | {amp:.2f} | {t} | " + " ".join(cells(u, t) for u in pair) for t in CODES]
    return lines


if __name__ == "__main__":
    command, args = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    if command == "stage" and len(args) == 1 and args[0] in BUILDS:
        stage(args[0])
    elif command == "submit" and args[:1] and args[0] in BUILDS and args[1:] in ([], ["--resume"]):
        sys.exit(submit(args[0], bool(args[1:])))
    elif command == "collect" and len(args) % 2 == 0 and set(args[::2]) <= {"--note", "--findings"}:
        given = dict(zip(args[::2], args[1::2]))
        sys.exit(collect(given.get("--note"), Path(given["--findings"]).read_text() if "--findings" in given else None))
    elif command == "recheck" and len(args) == 1:
        problems = recheck(Path(args[0]))
        print("\n".join(problems) or f"{args[0]}: every unit rechecks")
        sys.exit(1 if problems else 0)
    elif command == "local" and len(args) == 1:
        home = BUILDS["split" if args[0].startswith("splittail_") else "main"]
        sys.exit(batch.run_local(home / REQUEST, args[0], cwd=REPO, drop_pdk_match=True))
    else:
        sys.exit(__doc__)
