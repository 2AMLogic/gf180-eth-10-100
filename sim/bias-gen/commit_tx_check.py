#!/usr/bin/env python3
"""The first transmission at the loaded MDI after a reference-code commit (#155).

Spec section 6.3: the host writes the three fields, reads them back and
commits them together; hardware enables TX only after a post-commit settling
wait, before the first NLP, FLP or data emission. The pairs walk timed the
reference current alone, with TX disabled. This check enables the real driver
into the section 4.2 load a fixed wait after the commit and reads what it
emits first.

One unit holds a speed, a transition, a wait and a PVT point. It starts at
the DC operating point with the supply up, TX disabled and the mode held:

  first      rtrim 0, both amplitude words 0 (the reset state): at 100 ns all
             three codes commit together to the unit's provisioned set
  recommit   rtrim 31 (the top code), both amplitude words already the
             provisioned pair: at 100 ns rtrim commits to the provisioned code
             and the amplitude words do not move

The edges are 1 ps from ideal sources, as in the walk. TX enables at
100 ns + wait and the committed traffic pattern follows 40 ns later: the
MLT-3 runs of the 100BASE-TX bench and the Manchester bytes, idle and one
NLP of the 10BASE-TX bench, shifted whole. Read per unit: the reference
current before the commit, 1 ns before enable and late, its last entry
into ±1 % of the late value, the MDI extrema from 20 ns to 1 ns before
enable and the first crossing of ±50 mV from enable. The final 1 ns of
inhibition is unmeasured. MLT-3 samples follow measured entries by 20 ns.
Manchester and NLP samples follow scheduled edges by 25 and 50 ns.

``first_emission_check.py`` measures through enable and samples every lobe
from its own entering edge, over other commits. Use it for new runs. The
staged 100BASE-TX rerun below was never executed on the fleet.

  python3 sim/bias-gen/commit_tx_check.py stage
  python3 sim/bias-gen/commit_tx_check.py submit [--resume]
  python3 sim/bias-gen/commit_tx_check.py local <unit-id>
  python3 sim/bias-gen/commit_tx_check.py collect
  python3 sim/bias-gen/commit_tx_check.py recheck <record.json>
  python3 sim/bias-gen/commit_tx_check.py restate

``local`` runs one staged unit on this host (a debug point, never a grid).
``collect`` counts a unit only on the worker's receipt of the staged deck,
requires the pre-commit current to agree within 1 % with the pairs walk at
the same code, and keeps the receipt and the scalars' text. A unit whose deck
and includes are byte for byte those of the checksum-pinned first record
(:data:`CARRIED`) is not run again: ``stage`` leaves it out of the request and
``collect`` carries its archived execution forward, re-read here. ``restate``
files a corrected report of that first record from its archive alone. ``recheck``
rebuilds the plan, repeats the receipt match and reproduces the Markdown.
"""

from __future__ import annotations

import dataclasses
import functools
import hashlib
import json
import re
import shutil
import sys
from collections import Counter
from pathlib import Path

import campaign as c
import recommit10_check as r10
import shunt_check as sc
import transition_check as tc
from harness import batch, report, runner, testbench
from measure.reference_trim import RT_BITS

BUILD = c.BUILD / "commit-tx"
STAGE = BUILD / "stage"
REQUEST = "commit_tx.request.json"
OUTPUTS = [batch.SCALARS]
MAX_UNITS = 81
UNIT_TIMEOUT_S = 900
#: The real-bias traffic benches (sim/bias-tx-{mlt3,10baset}), their fragment, TX enable, pattern start and end in ns.
BENCH = {"100": ("bias-tx-mlt3", "bias_tx_mlt3.spice"), "10": ("bias-tx-10baset", "bias_tx_10baset.spice")}
COMMITTED_EN_NS = 5200.0
COMMITTED_END_NS = {"100": 5720.0, "10": 9500.0}
#: 10BASE-TX: the NLP starts 3660 ns after the pattern (3900 ns bench time, pattern at 240 ns).
NLP_AFTER_PATTERN_NS = 3660.0
T_COMMIT_NS = 100.0
EDGE_NS = 0.001
WAITS_NS = (250.0, 500.0, 1000.0)
KINDS = ("first", "recommit")
#: rtrim before the commit, by transition.
PRE = {"first": c.RTRIM_RESET, "recommit": 2 ** RT_BITS - 1}
#: The amplitude words the campaign committed per process case (record 20270101-002943-56f239b).
WORDS_RECORD = c.RECORDS / "20270101-002943-56f239b.json"
WORDS_SHA256 = "081019b71befdb33bd852ea3350eb94f0710e0dd1cc92f248412bf39d179dab5"
#: Row 9 and row 14 peak windows at the MDI (sim/limits), proposed.
WINDOW = {"100": (0.95, 1.05), "10": (2.2, 2.8)}
#: The first record. Its 10BASE-TX decks are unchanged here; its 100BASE-TX decks sampled the MLT-3
#: lobes at fixed times, the first + lobe 3 to 5 ns early, and are superseded.
CARRIED = c.RECORDS / "20270101-223827-5c29a57-commit-tx.json"
CARRIED_SHA256 = "b2ea82d9d0f0733d3e94368b5fc1b884d74cb2c35f7856faca416332f674a904"
FIRST_RESTATEMENT = c.RECORDS / "20270101-232525-b5b9da5-commit-tx-restated.md"
UI_NS = 8.0
#: The MLT-3 runs read, by lobe: start of the run in ns from the pattern and its length in UI. pon drives
#: the negative MDI level and non the positive one. first_*: the first run of at least three UI of each
#: polarity. late_*: the last runs of the same lengths.
RUNS = {"first_n": (32.0, 4), "first_p": (72.0, 3), "late_p": (280.0, 3), "late_n": (384.0, 4)}
#: Spec section 2.4: the midpoint of the third UI, counted from the entering edge's 50 % crossing, as
#: measure.tx_waveform.find_holds does. Half the nominal level stands for half the step.
SAMPLE_NS = 2.5 * UI_NS
HALF_V = 0.5
#: The entering edge must cross within this time of its scheduled edge (half a UI short of the third UI).
ENTER_WINDOW_NS = 1.5 * UI_NS
DIS_LIMIT_V = 0.01
EMIT_V = 0.05
#: Keep the archived probe times for deck reuse. Despite its name, ref_at_en is a pre-enable sample.
PRE_ENABLE_NS = 1.0
COMMON = ("dis_pos", "dis_neg", "ref_pre", "ref_at_en", "ref_late", "ready_min", "ready_max", "t_ready", "t_emit_p", "t_emit_n")
LOBES = {"100": ("first_p", "first_n"), "10": ("first_p", "first_n", "nlp_v")}
#: 100BASE-TX: each run's 50 % entry, and both extrema of each first lobe from the start of its third UI to the sample.
EXTRA = {"100": (*(f"enter_{n}" for n in RUNS), "hold_p_min", "hold_p_max", "hold_n_min", "hold_n_max"), "10": ("nlp_max",)}
NAMES = (*COMMON, "first_p", "first_n", "late_p", "late_n", "nlp_v", *EXTRA["100"], *EXTRA["10"], "transient_end")
DERIVED = {"ready_error": ("ref_at_en", "ref_late"), "ready_min_error": ("ready_min", "ref_late"),
           "ready_max_error": ("ready_max", "ref_late"), "first_p_error": ("first_p", "late_p"),
           "first_n_error": ("first_n", "late_n")}
#: Derived scalars, as expressions on the tran plot's meas vectors.
EXPRESSION = {"ready_error": "abs(tran1.ref_at_en-tran1.ref_late)/abs(tran1.ref_late)",
              "ready_min_error": "abs(tran1.ready_min-tran1.ref_late)/abs(tran1.ref_late)",
              "ready_max_error": "abs(tran1.ready_max-tran1.ref_late)/abs(tran1.ref_late)",
              "first_p_error": "tran1.first_p/tran1.late_p-1", "first_n_error": "tran1.first_n/tran1.late_n-1"}
MODES = {"100": "100BASE-TX", "10": "10BASE-TX"}


def level(bit: int) -> str:
    return "{vdd_val}" if bit else "0"


def unit_id(kind: str, mode: str, wait: float, corner_id: str) -> str:
    return f"ct-{kind}-{mode}-w{wait:g}_{corner_id}"


def words() -> dict[str, dict[str, int]]:
    """Both amplitude words per process case, from the committed record."""
    raw = WORDS_RECORD.read_bytes()
    if hashlib.sha256(raw).hexdigest() != WORDS_SHA256:
        raise ValueError("the amplitude-code record changed")
    return {corner: {"code100": pair["100"], "code10": pair["10"]} for corner, pair in json.loads(raw)["codes"]["real"].items()}


def shift_ns(line: str, shift: float) -> str:
    """Move every ``<n>n`` time of a PWL line by ``shift`` ns."""
    return re.sub(r"(?<![\w.])(\d+(?:\.\d+)?)n", lambda m: f"{float(m.group(1)) + shift:g}n", line)


def fragment(source: str, mode: str, kind: str, t_en: float, code: int, pair: dict[str, int]) -> str:
    """The committed real-bias traffic fragment with the commit at 100 ns and TX enabled at ``t_en``."""
    out, replaced = [], Counter()
    for line in source.splitlines():
        if line.startswith("*"):
            continue
        if m := re.fullmatch(r"Vrt(\d) rt\d 0 \{.*\}", line):
            k = int(m[1])
            pre, post = PRE[kind] >> k & 1, code >> k & 1
            out.append(f"Vrt{k} rt{k} 0 PWL(0 {level(pre)} {T_COMMIT_NS:g}n {level(pre)} {T_COMMIT_NS + EDGE_NS:g}n {level(post)})")
            replaced["rt"] += 1
        elif line.startswith("Vmode mode10 0 "):
            out.append("Vmode mode10 0 " + ("0" if mode == "100" else "{vdd_val}"))
            replaced["mode"] += 1
        elif line.startswith("Ven en 0 "):
            out.append(f"Ven en 0 PWL(0 0 {t_en:g}n 0 {t_en + 1:g}n {{vdd_val}})")
            replaced["en"] += 1
        elif line.startswith(("Vpon pon 0 PWL(", "Vnon non 0 PWL(")):
            out.append(shift_ns(line, t_en - COMMITTED_EN_NS))
            replaced["pattern"] += 1
        elif m := re.fullmatch(r"Btb(100|10)_(\d) (\S+) 0 V=.*", line):
            if kind == "first":  # the recommit rewrites both words with their provisioned values: no edge
                bit = pair[f"code{m[1]}"] >> int(m[2]) & 1
                out.append(f"V{m[3]} {m[3]} 0 PWL(0 0 {T_COMMIT_NS:g}n 0 {T_COMMIT_NS + EDGE_NS:g}n {level(bit)})")
            else:
                out.append(line)
            replaced["amp"] += 1
        else:
            out.append(line)
    if (replaced["rt"], replaced["mode"], replaced["en"], replaced["pattern"]) != (RT_BITS, 1, 1, 2) or replaced["amp"] not in (0, 12):
        raise SystemExit(f"the {BENCH[mode][0]} fragment is not as expected: {dict(replaced)}")
    return "\n".join([f"* {BENCH[mode][0]} with the three codes committed at {T_COMMIT_NS:g} ns and TX enabled at {t_en:g} ns ({kind}, issue #155)",
                      *out]) + "\n"


def schedule(mode: str, wait: float) -> dict[str, float]:
    """The unit's times in ns: commit, enable, pattern, NLP and the end of the transient."""
    t_en = T_COMMIT_NS + wait
    out = {"commit": T_COMMIT_NS, "enable": t_en, "pattern": t_en + 40, "end": COMMITTED_END_NS[mode] + t_en - COMMITTED_EN_NS}
    if mode == "10":
        out["nlp"] = out["pattern"] + NLP_AFTER_PATTERN_NS
    return out


def enter_line(name: str, pattern: float) -> str:
    """The meas that times the 50 % crossing of the edge entering one MLT-3 run."""
    start = pattern + RUNS[name][0]
    level_v, edge = (HALF_V, "RISE") if name.endswith("_p") else (-HALF_V, "FALL")
    return f"meas tran enter_{name} WHEN v(mdi)={level_v:g} {edge}=1 FROM={start:g}n TO={start + ENTER_WINDOW_NS:g}n"


def analyses(mode: str, wait: float) -> list[str]:
    """One transient; every scalar is a meas on it, at the times of :func:`schedule`."""
    s = schedule(mode, wait)
    t_c, t_en, t_p, end = s["commit"], s["enable"], s["pattern"], s["end"]
    t_pre = t_en - PRE_ENABLE_NS
    live = tc.LIVE[mode]
    if mode == "100":
        lines = [f"tran 10p {end:g}n 0 50p"]
        # Each lobe is sampled from its own measured entering edge, never at a fixed time: the driver and
        # the magnetics delay the line by about 5 ns, and a 3-UI hold starts to leave its level right
        # after the section 2.4 point.
        for name, (start, _) in RUNS.items():
            lines += [enter_line(name, t_p), f"let at_{name} = enter_{name} + {SAMPLE_NS:g}n",
                      f"meas tran {name} FIND v(mdi) AT=$&at_{name}"]
        for pol in "pn":
            lines += [f"let third_{pol} = enter_first_{pol} + {2 * UI_NS:g}n",
                      *(f"meas tran hold_{pol}_{x} {x.upper()} v(mdi) FROM=$&third_{pol} TO=$&at_first_{pol}" for x in ("min", "max"))]
    else:
        lines = [f"tran 0.5n {end:g}n 0 0.5n"]
        # Manchester FF: + then - in the first bit (non first, then pon); 00 gives - then + in its
        # first bit. non is the positive MDI side. 25 ns into each half-bit.
        lines += [f"meas tran first_p FIND v(mdi) AT={t_p + 25:g}n", f"meas tran first_n FIND v(mdi) AT={t_p + 75:g}n",
                  f"meas tran late_n FIND v(mdi) AT={t_p + 825:g}n", f"meas tran late_p FIND v(mdi) AT={t_p + 875:g}n",
                  f"meas tran nlp_v FIND v(mdi) AT={s['nlp'] + 50:g}n",
                  f"meas tran nlp_max MAX v(mdi) FROM={s['nlp'] + 10:g}n TO={s['nlp'] + 90:g}n"]
    return [lines[0], "let mdi = v(mdi_p) - v(mdi_m)", *lines[1:],
        f"meas tran dis_pos MAX v(mdi) FROM=20n TO={t_pre:g}n", f"meas tran dis_neg MIN v(mdi) FROM=20n TO={t_pre:g}n",
        f"meas tran ref_pre FIND {live} AT={t_c - 1:g}n", f"meas tran ref_at_en FIND {live} AT={t_pre:g}n",
        f"meas tran ref_late FIND {live} AT={end - 10:g}n",
        f"meas tran ready_min MIN {live} FROM={t_en - 100:g}n TO={t_pre:g}n",
        f"meas tran ready_max MAX {live} FROM={t_en - 100:g}n TO={t_pre:g}n",
        # held outside the band before the commit, so the last crossing is the last entry
        f"let o = (time lt {t_c:g}n) + (time ge {t_c:g}n)*(abs({live}-ref_late)-0.01*abs(ref_late))",
        f"meas tran t_ready WHEN o=0 CROSS=LAST FROM={t_c:g}n TO={end:g}n",
        f"meas tran t_emit_p WHEN v(mdi)={EMIT_V:g} RISE=1 FROM={t_en:g}n TO={end:g}n",
        f"meas tran t_emit_n WHEN v(mdi)=-{EMIT_V:g} FALL=1 FROM={t_en:g}n TO={end:g}n"]


def scalars_of(mode: str) -> list[str]:
    return [*COMMON, *LOBES[mode], "late_p", "late_n", *EXTRA[mode], "transient_end"]


def bench(tb, mode: str, wait: float, pair: dict[str, int]):
    names = scalars_of(mode)
    measure = {n: f"tran1.{n}" for n in names}
    measure.update({k: v for k, v in EXPRESSION.items() if all(d in names for d in DERIVED[k])})
    measure["transient_end"] = "vecmax(tran1.time)"
    return dataclasses.replace(tb, params={**tb.params, "code100": pair["code100"], "code10": pair["code10"]},
                               analyses=analyses(mode, wait), measure=measure, checks={})


def check_deck(uid: str, meta: dict, deck: str, fragment_text: str) -> None:
    """The fragment commits the unit's codes at 100 ns, enables at its wait and selects its mode; the deck measures there."""
    lines = [line.strip() for line in fragment_text.splitlines()]
    pre, post, s = PRE[meta["kind"]], meta["code"], meta["timing"]
    bits = re.findall(rf"(?m)^Vrt(\d) rt\d 0 PWL\(0 (\S+) {T_COMMIT_NS:g}n \S+ {T_COMMIT_NS + EDGE_NS:g}n (\S+)\)$", fragment_text)
    if (sorted(bits) != sorted((str(k), level(pre >> k & 1), level(post >> k & 1)) for k in range(RT_BITS))
            or f"Ven en 0 PWL(0 0 {s['enable']:g}n 0 {s['enable'] + 1:g}n {{vdd_val}})" not in lines
            or f"Vmode mode10 0 {('0' if meta['mode'] == '100' else '{vdd_val}')}" not in lines
            or sum(l.startswith(("Vpon pon 0 PWL(", "Vnon non 0 PWL(")) for l in lines) != 2):
        raise ValueError(f"{uid} fragment does not commit its codes, wait and mode")
    amps = re.findall(rf"(?m)^V(t(?:100|10)_\d) \S+ 0 PWL\(0 0 {T_COMMIT_NS:g}n 0 {T_COMMIT_NS + EDGE_NS:g}n (\S+)\)$", fragment_text)
    if meta["kind"] == "first":
        want = sorted((f"t{m}_{k}", level(meta[f"code{m}"] >> k & 1)) for m in ("100", "10") for k in range(6))
        if sorted(amps) != want or any(l.startswith("Btb") for l in lines):
            raise ValueError(f"{uid} first commit does not write both amplitude words")
    elif amps or sum(l.startswith("Btb") for l in lines) != 12:
        raise ValueError(f"{uid} recommit must hold both amplitude words")
    deck_lines = [line.strip() for line in deck.splitlines()]
    if meta["mode"] == "100":
        lobes = [x for name in RUNS for x in (enter_line(name, s["pattern"]), f"let at_{name} = enter_{name} + {SAMPLE_NS:g}n",
                                              f"meas tran {name} FIND v(mdi) AT=$&at_{name}")]
    else:
        lobes = [f"meas tran first_p FIND v(mdi) AT={s['pattern'] + 25:g}n"]
    t_pre = s["enable"] - PRE_ENABLE_NS
    if (f'.include "{meta["fragment"]}"' not in deck_lines or f".param code100={meta['code100']}" not in deck_lines
            or f".param code10={meta['code10']}" not in deck_lines or any(line not in deck_lines for line in lobes)
            or f"meas tran dis_pos MAX v(mdi) FROM=20n TO={t_pre:g}n" not in deck_lines
            or f"meas tran dis_neg MIN v(mdi) FROM=20n TO={t_pre:g}n" not in deck_lines
            or f"meas tran ref_at_en FIND {tc.LIVE[meta['mode']]} AT={t_pre:g}n" not in deck_lines
            or sum(bool(re.match(rf"tran \S+ {s['end']:g}n 0 ", l)) for l in deck_lines) != 1):
        raise ValueError(f"{uid} deck does not measure at its fragment's times")


@functools.cache
def pairs_walk() -> dict:
    """The checksum-pinned pairs walk, read once."""
    return sc.pairs_archive()


def walk_settled(mode: str, point, code: int, inputs: dict) -> float:
    """Current after arrival at ``code`` in the checksum-pinned fleet walk, at the same point and mode."""
    pairs_ = pairs_walk()
    uid = tc.unit_id("pairs", mode, point.corner_id)
    unit = pairs_["units"][uid]
    # The walk loads the generator with the RX front end and no magnetics; the three netlists it shares
    # with the traffic bench must be the same files.
    shared = ("bandgap_top.inc.spice", "bias_gen.spice", "tx_line_driver.spice")
    if (unit["status"] != "pass" or unit["point"] != point.as_dict()
            or any(unit["includes"].get(name) != inputs.get(name) for name in shared)
            or c.archived_execution_issue(uid, unit, pairs_["stamp_sha256"], tc.OUTPUTS)):
        raise ValueError(f"{uid} does not match the traffic bench's circuit")
    walk = tc.pair_steps(unit["params"]["rtrim"])
    rows = tc.table(unit["execution"]["outputs"][tc.TABLE], len(walk))
    return next(row["settled_a"] for step, row in zip(walk, rows, strict=True) if step.code == code)


def plan(pdk, stage: Path | None = None, *, sim_dir: Path | None = None) -> tuple[str, dict]:
    """Compose every unit's relocated deck; write it and its includes when ``stage`` is given."""
    sim_dir = sim_dir or c.SIM
    stamp = pairs_walk()["stamp_sha256"]
    digest, refs = r10.calibration(stamp)
    pairs = words()
    blobs, shared, units = {}, {}, {}
    for mode in MODES:
        exp, name = BENCH[mode]
        tb = testbench.load(sim_dir / exp / "testbench")
        if tb.netlist.name != name:
            raise SystemExit(f"{exp}: expected the fragment {name}")
        for path, data in zip((tb.netlist, *tb.subckts), (tb.captured_netlist(), *tb.captured_subckts()), strict=True):
            if blobs.setdefault(path.name, data) != data:
                raise SystemExit(f"two different inputs are both named {path.name}")
        shared[mode] = (tb, {p.name: hashlib.sha256(blobs[p.name]).hexdigest() for p in tb.subckts})
    for point in c.points():
        ref, pair = refs[point.corner.name], pairs[point.corner.name]
        for mode in MODES:
            tb, includes = shared[mode]
            files = {str(p): p.name for p in (tb.netlist, *tb.subckts)}
            settled = {k: walk_settled(mode, point, code, includes) for k, code in PRE.items()}
            for kind in KINDS:
                for wait in WAITS_NS:
                    mine = f"ct_{kind}_{mode}_w{wait:g}_c{ref['code']}_a{pair['code100']}_{pair['code10']}.spice"
                    if mine not in blobs:
                        blobs[mine] = fragment(tb.captured_netlist().decode(), mode, kind, T_COMMIT_NS + wait, ref["code"], pair).encode()
                    variant = bench(tb, mode, wait, pair)
                    uid = unit_id(kind, mode, wait, point.corner_id)
                    deck, included = batch.relocate(batch.with_scalars(
                        runner.compose_deck(variant, pdk, point, num_threads=1), variant.measure), pdk, files)
                    if deck.count(f'"{tb.netlist.name}"') != 1 or set(included) != {tb.netlist.name, *includes}:
                        raise SystemExit(f"{BENCH[mode][0]}: the composed deck no longer includes the bench as expected")
                    deck = deck.replace(f'"{tb.netlist.name}"', f'"{mine}"')
                    included = [mine if x == tb.netlist.name else x for x in included]
                    meta = {"point": point.as_dict(), "mode": mode, "kind": kind, "wait_ns": wait, "from": PRE[kind], "code": ref["code"],
                            "code100": pair["code100"], "code10": pair["code10"], "timing": schedule(mode, wait),
                            "baseline_a": settled[kind], "source_sha256": digest, "source_unit": f"bias-gen-op_{ref['source']}",
                            "words_sha256": WORDS_SHA256, "fragment": mine,
                            "deck_sha256": hashlib.sha256(deck.encode()).hexdigest(),
                            "includes": {x: hashlib.sha256(blobs[x]).hexdigest() for x in included}}
                    check_deck(uid, meta, deck, blobs[mine].decode())
                    units[uid] = meta
                    if stage is not None:
                        (stage / f"{uid}.spice").write_text(deck)
    if stage is not None:
        for name, data in blobs.items():
            (stage / name).write_bytes(data)
    return stamp, units


@functools.cache
def carried_record() -> dict:
    """The checksum-pinned first record, read once."""
    raw = CARRIED.read_bytes()
    if hashlib.sha256(raw).hexdigest() != CARRIED_SHA256:
        raise ValueError("the first record changed")
    return json.loads(raw)


def carried(uid: str, meta: dict, stamp: str) -> dict | None:
    """The first record's execution of this very deck, re-read, or ``None`` when it ran another deck."""
    old = carried_record()["units"].get(uid, {})
    if "execution" not in old or any(old.get(k) != v for k, v in meta.items()):
        return None
    unit = {**meta, "execution": old["execution"]}
    return {**archived(uid, unit, stamp), "execution": old["execution"], "carried_from": CARRIED.name}


def stage() -> None:
    pdk = c.staging_pdk()
    models = batch.request_models(pdk)
    if STAGE.exists():
        shutil.rmtree(STAGE)
    STAGE.mkdir(parents=True)
    stamp, units = plan(pdk, STAGE)
    if models["pdk_expect"]["stamp_sha256"] != stamp:
        raise ValueError("the staged PDK differs from the reference walk")
    decks = [{"id": uid, "deck": f"stage/{uid}.spice", "outputs": OUTPUTS, "timeout_s": UNIT_TIMEOUT_S}
             for uid, meta in units.items() if carried(uid, meta, stamp) is None]
    request = {"backend": "batch", "models": models, "decks": decks,
               "options": {"timeout_s": UNIT_TIMEOUT_S, "max_workers": c.POOL, "require_pdk_match": True},
               "batch": {"job_timeout_s": c.JOB_TIMEOUT_S}}
    (BUILD / REQUEST).write_text(json.dumps(request, indent=1) + "\n")
    (BUILD / "units.json").write_text(json.dumps(units, indent=1) + "\n")
    print(f"{len(decks)} decks")


def submit(resume: bool) -> int:
    code, _ = batch.run_fleet(
        BUILD / REQUEST, c.REPO, outdir=BUILD / "out", report_path=BUILD / "report.json",
        transcript=BUILD / "transcript.log", stdout_path=BUILD / "stdout.json",
        job_flags=("--max-units-per-job", str(MAX_UNITS), "--max-concurrent-jobs", str(c.MAX_CONCURRENT_JOBS),
                   *(["--resume"] if resume else [])), append=True)
    return code


# ---------------------------------------------------------------------------
# reading one unit
# ---------------------------------------------------------------------------

def scalars(meta: dict, text: str) -> dict:
    """Every scalar of a run that reached its end, or ``ValueError``."""
    m = runner.parse_measurements(text)
    names = [*scalars_of(meta["mode"]), *EXPRESSION]
    if why := c.incomplete(m, names):
        raise ValueError(why)
    if m["transient_end"] < meta["timing"]["end"] * 1e-9 - 1e-12:
        raise ValueError("transient stopped short")
    if abs(m["ref_pre"] / meta["baseline_a"] - 1) > tc.BAND:
        raise ValueError("pre-commit current differs from the settled walk by more than 1%")
    if m["ref_late"] <= 0 or m["late_p"] <= 0 or m["late_n"] >= 0:
        raise ValueError("the late reference or a late lobe has the wrong polarity")
    s = meta["timing"]
    entries = [(f"enter_{n}", s["pattern"] + start, s["pattern"] + start + ENTER_WINDOW_NS)
               for n, (start, _) in RUNS.items()] if meta["mode"] == "100" else []
    for name, low, high in (("t_emit_p", s["enable"], s["pattern"] + 400), ("t_emit_n", s["enable"], s["pattern"] + 400),
                            ("t_ready", s["commit"], s["end"]), *entries):
        if not low * 1e-9 - 1e-15 <= m[name] <= high * 1e-9 + 1e-15:
            raise ValueError(f"{name} lies outside its window")
    return m


def grade(meta: dict, m: dict) -> dict:
    """Inhibition, readiness and the first lobes against their windows; times from the commit."""
    s, mode = meta["timing"], meta["mode"]
    t_c, t_en = s["commit"] * 1e-9, s["enable"] * 1e-9
    low, high = WINDOW[mode]
    # The committed patterns drive first_p and the NLP positive, first_n negative.
    lobes = {}
    for name in LOBES[mode]:
        peak = -m[name] if name == "first_n" else m[name]
        lobes[name] = {"v": m[name], "in_window": low <= peak <= high, "margin": min(peak - low, high - peak)}
    first = min(m["t_emit_p"], m["t_emit_n"])
    return {"inhibited": m["dis_pos"] <= DIS_LIMIT_V and m["dis_neg"] >= -DIS_LIMIT_V,
            "ready": m["ready_error"] <= tc.BAND, "lobes": lobes,
            "first_in_window": all(l["in_window"] for l in lobes.values()),
            "settle_s": m["t_ready"] - t_c, "commit_to_emit_s": first - t_c, "enable_to_emit_s": first - t_en}


def read_unit(uid: str, meta: dict, found: dict, stamp: str) -> dict:
    """The scalars and execution of one verified fleet unit, or ``ValueError``."""
    data = c.verified_check_outputs(uid, meta, found, stamp, BUILD, OUTPUTS)
    check_deck(uid, meta, (STAGE / f"{uid}.spice").read_text(), (STAGE / meta["fragment"]).read_text())
    execution = c.execution_evidence(uid, found, BUILD, data)
    if issue := c.archived_execution_issue(uid, {**meta, "execution": execution}, stamp, OUTPUTS):
        raise ValueError(issue)
    m = scalars(meta, execution["outputs"][batch.SCALARS])
    return {"measurements": m, "grade": grade(meta, m), "execution": execution}


def archived(uid: str, unit: dict, stamp: str) -> dict:
    """Re-read an archived unit: its receipt must cover its outputs, which must parse and grade again."""
    if issue := c.archived_execution_issue(uid, unit, stamp, OUTPUTS):
        raise ValueError(issue)
    m = scalars(unit, unit["execution"]["outputs"][batch.SCALARS])
    return {"measurements": m, "grade": grade(unit, m)}


# ---------------------------------------------------------------------------
# tables
# ---------------------------------------------------------------------------

def verified(unit: dict) -> bool:
    """Only count the complete execution state validated by collect or recheck."""
    execution = unit.get("execution")
    return ("rejected" not in unit and "grade" in unit and "measurements" in unit
            and isinstance(execution, dict) and bool(execution.get("receipt")))


def good(units: dict, kind: str, mode: str, wait: float) -> dict[str, dict]:
    """The verified units of one transition, mode and wait."""
    return {uid: u for uid, u in units.items() if u["kind"] == kind and u["mode"] == mode and u["wait_ns"] == wait and verified(u)}


def provenance(units: dict, git: dict) -> list[str]:
    """The recording revision, the fleet jobs and what this record replaces."""
    kept = [u for u in units.values() if "carried_from" in u]
    jobs = {new: sorted({u["execution"]["job_id"] for u in units.values() if ("carried_from" not in u) == new})
            for new in (True, False)}
    L = [f"- Git commit `{git['commit'][:12]}`{' (dirty)' if git.get('dirty') else ''}.",
         f"- **Fleet jobs run for this record**: {', '.join(jobs[True]) or 'none'}."]
    if kept:
        L += [f"- **Carried forward**: {len(kept)} units whose decks and includes did not change, with their receipts, from "
              f"[{CARRIED.stem}]({CARRIED.with_suffix('.md').name}) (JSON SHA-256 `{CARRIED_SHA256}`; jobs {', '.join(jobs[False])})."]
    if any(u["mode"] == "100" for u in units.values()):
        L += [f"- Verified MLT-3 readings here supersede the corresponding scheduled samples in "
              f"[{CARRIED.stem}]({CARRIED.with_suffix('.md').name}). That record's extrema did not bound the difference, "
              "and its first + lobe error column held the worse of both polarities."]
    return [*L, ""]


def results(units: dict, stamp: str, git: dict) -> str:
    counted = {uid: u for uid, u in units.items() if verified(u)}
    L = ["# First transmission after the reference-code commit (#155)", "",
         "Schematic evidence. No spec row scored. "
         f"{len(counted)} of {len(units)} planned fleet units verified on gf180mcuD `{stamp}`.", "",
         *provenance(counted, git),
         "Each unit starts at the DC operating point with the supply up and TX disabled, commits the three codes "
         f"together at {T_COMMIT_NS:g} ns on 1 ps edges, enables TX after its wait and runs the committed traffic "
         "pattern 40 ns later into the section 4.2 load. The pre-commit current must agree within 1 % with the pairs "
         "walk at the same code.", "",
         "The inhibition screen requires |MDI| at most 10 mV from 20 ns to 1 ns before enable. The readiness screen "
         "requires the reference at that endpoint to be within 1 % of its late value. The ±50 mV emission search begins "
         "when the enable ramp starts. The final 1 ns before enable is outside both MDI checks.", "",
         "The first lobes must have the driven signs (+ and − for data, + for the NLP) and magnitudes inside the "
         "row 9 (0.95–1.05 V) or row 14 (2.2–2.8 V) window. For 100BASE-TX, sample each MLT-3 lobe "
         f"{SAMPLE_NS:g} ns after the MDI crosses ±{HALF_V:g} V into the run, starting with the first run of at least "
         "three UI of each polarity. For 10BASE-T, sample Manchester data 25 ns after the scheduled half-bit boundary "
         "and the NLP 50 ns after the scheduled pulse start. The line delay shifts these samples earlier in the lobe "
         "than section 2.4 specifies. The difference is unmeasured.", ""]
    head = ["Transition", "Mode", "Wait (ns)", "Planned", "Verified", "Inhibited", "Ready", "First lobes in window",
            "First + lobe (V)", "First − lobe (V)", "NLP (V)", "Worst lobe margin (V)"]
    body = []
    for kind in KINDS:
        for mode in MODES:
            for wait in WAITS_NS:
                planned = [u for u in units.values() if u["kind"] == kind and u["mode"] == mode and u["wait_ns"] == wait]
                ok = good(units, kind, mode, wait)
                row = [kind, MODES[mode], f"{wait:g}", len(planned), len(ok)]
                if not ok:
                    body.append([*row, *("—" for _ in head[5:])])
                    continue
                fp = [u["measurements"]["first_p"] for u in ok.values()]
                fn = [u["measurements"]["first_n"] for u in ok.values()]
                nlp = [u["measurements"]["nlp_v"] for u in ok.values()] if mode == "10" else None
                margins = [(uid, l["margin"]) for uid, u in ok.items() for l in u["grade"]["lobes"].values()]
                worst = min(margins, key=lambda r: r[1])
                body.append([*row, sum(u["grade"]["inhibited"] for u in ok.values()), sum(u["grade"]["ready"] for u in ok.values()),
                             sum(u["grade"]["first_in_window"] for u in ok.values()),
                             f"{min(fp):.4f} to {max(fp):.4f}", f"{min(fn):.4f} to {max(fn):.4f}",
                             "—" if nlp is None else f"{min(nlp):.4f} to {max(nlp):.4f}", f"{worst[1]:.4f} (`{worst[0]}`)"])
    L += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head), *("| " + " | ".join(map(str, r)) + " |" for r in body), ""]
    rejected = [f"- `{uid}` — {u['rejected']}" for uid, u in sorted(units.items()) if "rejected" in u]
    L += [*timing_table(units), *plateau_table(units), *candidate(units), *failures(units), *scope(units), "## Rejected units", "", *(rejected or ["None."]), ""]
    return "\n".join(L)


def timing_table(units: dict) -> list[str]:
    """Per transition, mode and wait: the reference's last entry into ±1 % and the first ±50 mV emission."""
    L = ["## Timing", "", "Times in ns: from the commit, and the first emission from TX enable as well.", "",
         "| Transition | Mode | Wait (ns) | Last entry into ±1 % of the late reference (ns) | Commit to first emission (ns) | "
         "Enable to first emission (ns) | Reference 1 ns before enable, worst error | First + lobe against its late value, worst | "
         "First − lobe against its late value, worst |",
         "|---|---|---|---|---|---|---|---|---|"]
    for kind in KINDS:
        for mode in MODES:
            for wait in WAITS_NS:
                ok = good(units, kind, mode, wait)
                if not ok:
                    continue
                settle = [u["grade"]["settle_s"] * 1e9 for u in ok.values()]
                c2e = [u["grade"]["commit_to_emit_s"] * 1e9 for u in ok.values()]
                e2e = [u["grade"]["enable_to_emit_s"] * 1e9 for u in ok.values()]
                err = max(u["measurements"]["ready_error"] for u in ok.values())
                drift = {p: max(abs(u["measurements"][f"first_{p}_error"]) for u in ok.values()) for p in "pn"}
                L.append(f"| {kind} | {MODES[mode]} | {wait:g} | {min(settle):.1f} to {max(settle):.1f} | {min(c2e):.1f} to {max(c2e):.1f} | "
                         f"{min(e2e):.1f} to {max(e2e):.1f} | {100 * err:.3f} % | {100 * drift['p']:.3f} % | {100 * drift['n']:.3f} % |")
    return [*L, ""]


def plateau_table(units: dict) -> list[str]:
    """100BASE-TX: when each first run is entered, and the least magnitude in the half UI before its sample."""
    L = ["## 100BASE-TX sample points", "",
         "Entry: the ±0.5 V crossing after the run's scheduled edge. Least magnitude: over the first half of the third UI, "
         "16 to 20 ns after entry, the sample included. Spread: largest less least magnitude there, worst unit.", "",
         "| Transition | Wait (ns) | First + entry (ns) | First − entry (ns) | + lobe least magnitude (V) | − lobe least magnitude (V) | "
         "+ lobe spread (mV) | − lobe spread (mV) | Units below 0.95 V in that window |", "|---|---|---|---|---|---|---|---|---|"]
    for kind in KINDS:
        for wait in WAITS_NS:
            ok = good(units, kind, "100", wait)
            if not ok:
                continue
            row, low, spread = [], {}, {}
            for p in "pn":
                late = [u["measurements"][f"enter_first_{p}"] * 1e9 - u["timing"]["pattern"] - RUNS[f"first_{p}"][0] for u in ok.values()]
                row.append(f"{min(late):.2f} to {max(late):.2f}")
                # the sample is interpolated at the window's end, so it can lie outside the two extrema
                ends = {uid: sorted(abs(u["measurements"][n]) for n in (f"hold_{p}_min", f"hold_{p}_max", f"first_{p}"))
                        for uid, u in ok.items()}
                low[p] = {uid: e[0] for uid, e in ends.items()}
                spread[p] = max(e[-1] - e[0] for e in ends.values())
            below = sorted(uid for uid in ok if min(low["p"][uid], low["n"][uid]) < WINDOW["100"][0])
            L.append(f"| {kind} | {wait:g} | {row[0]} | {row[1]} | {min(low['p'].values()):.4f} | {min(low['n'].values()):.4f} | "
                     f"{1e3 * spread['p']:.2f} | {1e3 * spread['n']:.2f} | {', '.join(below) or 'none'} |")
    return [*L, ""]


def candidate(units: dict) -> list[str]:
    """Per transition and mode: the waits at which every verified unit passed all three screens."""
    L = ["## Candidate wait", "",
         "A candidate must pass all three screens as measured at all 81 points of each transition and mode. "
         "The final 1 ns of inhibition and the edge-relative 10BASE-T amplitudes remain open.", "",
         "| Transition | Mode | Wait (ns) | Verified | All screens pass | Units failing |", "|---|---|---|---|---|---|"]

    def passes(u):
        return u["grade"]["inhibited"] and u["grade"]["ready"] and u["grade"]["first_in_window"]

    def complete_at(k, m, w):
        ok = good(units, k, m, w)
        return len(ok) == 81 and all(passes(u) for u in ok.values())
    for kind in KINDS:
        for mode in MODES:
            for wait in WAITS_NS:
                ok = good(units, kind, mode, wait)
                if not ok:
                    L.append(f"| {kind} | {MODES[mode]} | {wait:g} | 0 | — | — |")
                    continue
                passing = sum(passes(u) for u in ok.values())
                L.append(f"| {kind} | {MODES[mode]} | {wait:g} | {len(ok)} | {passing} | {', '.join(sorted(uid for uid, u in ok.items() if not passes(u))) or 'none'} |")
    L.append("")
    complete = {(k, m): [w for w in WAITS_NS if complete_at(k, m, w)] for k in KINDS for m in MODES}
    full = [w for w in WAITS_NS if all(w in complete[k, m] for k in KINDS for m in MODES)]
    partial = [w for w in WAITS_NS if any(w in complete[k, m] for k in KINDS for m in MODES)]
    L += [(f"The smallest wait at which all 81 points of both transitions and both modes pass every screen is "
           f"**{min(full):g} ns**." if full else "No wait verified at all 81 points of both transitions and both modes passed every screen."),
          (f"Waits at which some but not all transition and mode pairs pass at all 81 points: {', '.join(f'{w:g} ns' for w in partial if w not in full)}."
           if [w for w in partial if w not in full] else ""), ""]
    return L


def scope(units: dict) -> list[str]:
    """What the verified units support for the post-commit wait, and what they leave open."""
    ok = {uid: u for uid, u in units.items() if verified(u)}
    L = ["## What this supports and leaves open", ""]
    if ok:
        worst_mdi = max(max(abs(u["measurements"]["dis_pos"]), abs(u["measurements"]["dis_neg"])) for u in ok.values())
        missed = sum(not u["grade"]["inhibited"] for u in ok.values())
        verdict = (f"{missed} of {len(ok)} verified units exceeded the 10 mV inhibition limit" if missed
                   else f"All {len(ok)} verified units met the 10 mV inhibition limit")
        L += [f"{verdict} from 20 ns to 1 ns before enable. The largest |MDI| in that interval was {1e3 * worst_mdi:.3g} mV.", ""]
    L += ["The following limits apply.", "",
          f"- The plan covers only waits of {', '.join(f'{w:g}' for w in WAITS_NS)} ns.",
          "- The edges are 1 ps and simultaneous. The walk's slower edges and skews settle more slowly (up to 0.5401 µs at "
          "100 ns of skew) and were not repeated with TX enabled. The amplitude words were written either with the "
          "reference code at once (first) or not at all (recommit).",
          "- The recommit covers one pre-code, 31, with both amplitude words held. The other 30 pre-codes and a recommit "
          "that moves an amplitude word were not run.",
          "- The start is the DC operating point at the pre-commit code with the supply up. A commit during the supply "
          "ramp, or before the reference has settled at code 0, is not covered.",
          "- One load: the section 4.2 nominal magnetics and 100 Ω, with no mismatch and no extraction.",
          "- The MLT-3 entry threshold uses half the nominal level for half the step. The 10BASE-T samples follow the "
          "schedule. One NLP lobe stands for the FLP lobe (the same nominal 100 ns pulse). No FLP burst was run.",
          "- Rows 9 and 14 are proposed. A pass here is not a pass against a ratified spec, and the wait stays open until "
          "DR-0006 is ratified.", ""]
    return L


def failures(units: dict) -> list[str]:
    """Every verified unit that failed a screen, with its readings."""
    found = []
    for uid, u in sorted(units.items()):
        if not verified(u):
            continue
        g, m = u["grade"], u["measurements"]
        why = []
        if not g["inhibited"]:
            why.append(f"MDI {m['dis_pos']:.4g} / {m['dis_neg']:.4g} V while inhibited")
        if not g["ready"]:
            why.append(f"reference {100 * m['ready_error']:.3f} % off 1 ns before enable")
        why += [f"{n} {l['v']:.4g} V" for n, l in g["lobes"].items() if not l["in_window"]]
        if why:
            found.append(f"- `{uid}` ({u['kind']}, {MODES[u['mode']]}, wait {u['wait_ns']:g} ns): " + "; ".join(why))
    return ["## Failures", "", *(found or ["None."]), ""]


def metadata(stamp: str) -> dict:
    return {"pdk_variant": c.PDK_VARIANT, "stamp_sha256": stamp, "source_sha256": pairs_walk()["source_sha256"],
            "words_sha256": WORDS_SHA256, "carried_sha256": CARRIED_SHA256, "waits_ns": list(WAITS_NS), "t_commit_ns": T_COMMIT_NS,
            "window": {k: list(v) for k, v in WINDOW.items()}, "names": list(NAMES), "expression": EXPRESSION}


def collect() -> int:
    stamp, expected = plan(c.pinned_pdk())
    if c.followup_stamp(BUILD / REQUEST) != stamp:
        raise ValueError("staged worker stamp differs from the reference walk")
    found = c.read_json(BUILD / "report.json")
    if not found.get("units"):
        raise ValueError("no fleet report with unit results")
    returned = {u["id"] for u in found["units"]}
    unexpected = returned - expected.keys()
    if unexpected:
        raise ValueError(f"unexpected units {sorted(unexpected)}")
    units = {}
    for uid, meta in expected.items():
        try:
            kept = None if uid in returned else carried(uid, meta, stamp)
            units[uid] = {**meta, **(kept or read_unit(uid, meta, found, stamp))}
        except (ValueError, KeyError, TypeError, OSError) as exc:
            units[uid] = {**meta, "rejected": f"{type(exc).__name__}: {exc}"}
    git = report.git_provenance(c.REPO)
    text = results(units, stamp, git)
    rid, bundle, path = c.reserve_record(git, "-commit-tx")
    c.publish_record(bundle, path, text, {**metadata(stamp), "record_id": rid, "git": git, "units": units})
    return 0


def recheck(path: Path) -> None:
    """Run at the recording revision, with the pinned PDK configuration but no host PDK."""
    record = c.read_json(path)
    stamp, expected = plan(c.pinned_pdk())
    units = record["units"]
    commit = record["git"]["commit"]
    if (not re.fullmatch(r"[0-9a-f]{40}", commit) or not report.RECORD_ID_RE.fullmatch(record["record_id"])
            or not record["record_id"].endswith("-" + commit[:7])):
        raise ValueError("archive ID does not match the recorded revision")
    if units.keys() != expected.keys() or any(record.get(key) != value for key, value in metadata(stamp).items()):
        raise ValueError("the recorded plan or PDK differs")
    for uid, meta in expected.items():
        unit = units[uid]
        if any(unit.get(k) != v for k, v in meta.items()):
            raise ValueError(f"{uid} differs from plan")
        if "rejected" in unit:
            reason = unit["rejected"]
            if not isinstance(reason, str) or not reason.strip() or unit.keys() - meta.keys() != {"rejected"}:
                raise ValueError(f"{uid} has ambiguous status")
        elif "carried_from" in unit:
            if carried(uid, meta, stamp) != {k: v for k, v in unit.items() if k not in meta}:
                raise ValueError(f"{uid} is not the first record's unit")
        elif unit != {**meta, **archived(uid, unit, stamp), "execution": unit["execution"]}:
            raise ValueError(f"{uid} does not re-read")
    if results(units, stamp, record["git"]) != path.with_suffix(".md").read_text():
        raise ValueError("archive does not reproduce the filed results")
    print(f"{path}: plan, counted executions and report rechecked")


# ---------------------------------------------------------------------------
# the first record, restated
# ---------------------------------------------------------------------------

def first_record_readings(stamp: str) -> dict[str, dict]:
    """The first record's measurements, read again from its receipted outputs."""
    out = {}
    for uid, u in carried_record()["units"].items():
        if issue := c.archived_execution_issue(uid, u, stamp, OUTPUTS):
            raise ValueError(issue)
        m = runner.parse_measurements(u["execution"]["outputs"][batch.SCALARS])
        if m != u["measurements"] or grade(u, m) != u["grade"]:
            raise ValueError(f"{uid} does not re-read")
        out[uid] = {**u, "measurements": m}
    return out


def archived_timing(units: dict) -> list[str]:
    """Separate the reference sample from the independent final-entry measurement."""
    lines = ["## Inhibition and readiness", "",
             "The enable ramp starts at the 100 ns commit time plus the wait. The MDI extrema run from 20 ns to "
             "1 ns before enable. The ±50 mV emission search starts at enable, leaving the final 1 ns of inhibition "
             "unchecked. The reference sample `ref_at_en` and its error also refer to 1 ns before enable. "
             "The archive gives no error value at enable.", "",
             "The last column independently counts references whose last entry into the ±1 % band (`t_ready`) "
             "occurred by the start of the enable ramp. All times except the wait are from transient start.", "",
             "| Wait (ns) | Enable (ns) | End of MDI window and reference sample (ns) | MDI min to max (µV) | "
             "Worst error at sample | Within 1 % at sample | Final entry by enable |", "|" + "---|" * 7]
    for wait in WAITS_NS:
        group = [u for u in units.values() if u["wait_ns"] == wait and verified(u)]
        enabled = group[0]["timing"]["enable"]
        readings = [u["measurements"] for u in group]
        low = min(m["dis_neg"] for m in readings)
        high = max(m["dis_pos"] for m in readings)
        error = max(m["ready_error"] for m in readings)
        ready = sum(u["grade"]["ready"] for u in group)
        settled = sum(m["t_ready"] <= enabled * 1e-9 for m in readings)
        lines.append(f"| {wait:g} | {enabled:g} | {enabled - PRE_ENABLE_NS:g} | {low * 1e6:.4f} to {high * 1e6:.4f} | "
                     f"{100 * error:.3f} % | {ready} of {len(group)} | {settled} of {len(group)} |")
    return lines


def restated(git: dict) -> str:
    """The corrected report of the first record. Its decks are not run again and its archive is not changed."""
    units = first_record_readings(carried_record()["stamp_sha256"])
    L = ["# First transmission after the reference-code commit, restated (#155)", "",
         f"- **Corrects** [{CARRIED.stem}]({CARRIED.with_suffix('.md').name}). This report rechecks all {len(units)} "
         f"receipts, outputs and grades from the archive (SHA-256 `{CARRIED_SHA256}`). No simulation was repeated.",
         f"- **Supersedes** the [earlier restatement]({FIRST_RESTATEMENT.name}), which still placed the reference "
         "sample at enable and left the end of the MDI window unspecified.",
         f"- Git commit `{git['commit'][:12]}`{' (dirty)' if git.get('dirty') else ''}. That archive was collected from a dirty tree at "
         f"`{carried_record()['git']['commit'][:12]}`.",
         f"- The original fleet jobs were {', '.join(sorted({u['execution']['job_id'] for u in units.values()}))}.",
         "- Schematic evidence. No spec row scored.", "", "## What was wrong", "",
         "- **The 100BASE-TX samples followed the schedule.** Spec section 2.4 calls for 20 ns (2.5 UI) after the entering "
         "edge's 50 % crossing. The archive lacks those crossings. The first − lobe was read 24 ns after its scheduled edge "
         "and the first +, late + and late − lobes after 20 ns. Two local debug runs of the corrected deck measured line "
         "delays of 5.2 ns (`ct-first-100-w250_ss_125c_2.97v`) and 3.0 ns (`ct-first-100-w1000_ff_-40c_3.63v`). "
         "At those points the first + lobe was read 14.8 and 17.0 ns into its hold and the first − lobe 18.8 and 21.0 ns. "
         "Those runs are excluded from the fleet counts.",
         "- **Nothing bounds the difference.** The recorded plateau extrema hold only the largest magnitude. The tight "
         "margin at 250 ns is on the low side.",
         "- **One timing column was mislabelled.** \"First + lobe against its late value\" held the worse of both polarities. "
         "The table below separates them. The 100BASE-TX − figures also compare a sample 24 ns after its scheduled edge with one at 20 ns.",
         "- **10BASE-T samples also followed the schedule.** Manchester data were read 25 ns after the scheduled half-bit "
         "boundary and the NLP 50 ns after the scheduled pulse start. Line delay makes these earlier than the section 2.4 "
         "points by an unmeasured amount.", "",
         *archived_timing(units), "",
         "## Lobes as read", "",
         "| Transition | Mode | Wait (ns) | Units | First + lobe (V) | First − lobe (V) | Least + margin (mV) | Least − margin (mV) | "
         "First + against late +, worst | First − against late −, worst |", "|" + "---|" * 10]
    for kind in KINDS:
        for mode in MODES:
            for wait in WAITS_NS:
                ok = good(units, kind, mode, wait)
                col = {p: [u["measurements"][f"first_{p}"] for u in ok.values()] for p in "pn"}
                margin = {p: 1e3 * min(u["grade"]["lobes"][f"first_{p}"]["margin"] for u in ok.values()) for p in "pn"}
                drift = {p: 100 * max(abs(u["measurements"][f"first_{p}_error"]) for u in ok.values()) for p in "pn"}
                L.append(f"| {kind} | {MODES[mode]} | {wait:g} | {len(ok)} | {min(col['p']):.4f} to {max(col['p']):.4f} | "
                         f"{min(col['n']):.4f} to {max(col['n']):.4f} | {margin['p']:.1f} | {margin['n']:.1f} | {drift['p']:.3f} % | {drift['n']:.3f} % |")
    L += ["", "## What stands", "",
          "- Every measured MDI interval stayed within ±10 mV. Each first data lobe and NLP had the expected sign "
          "and fell inside its row 9 or row 14 window as read.",
          "- 500 ns is the shortest wait tested at which all 81 points of both transitions and modes pass these "
          "screens and the reference is within 1 % at the sample. This does not establish a permitted wait.", "",
          "## Left open on #155", "",
          "- Inhibition during the last 1 ns before enable, the reference error at enable and the 10BASE-T "
          "lobes at the section 2.4 points.",
          "- The 100BASE-TX lobes at the section 2.4 point, at all 81 points. At 250 ns the least − margin as read is under 1 mV, so that "
          "window result depends on a few ns of sample timing and supports no claim at the section 2.4 point. `commit_tx_check.py` now times each run's entering edge "
          "and samples 20 ns after it. This record contains no fleet results for that deck.",
          "- Every other limit the first record lists.", ""]
    return "\n".join(L)


def restate() -> int:
    git = report.git_provenance(c.REPO)
    text = restated(git)
    rid, bundle, path = c.reserve_record(git, "-commit-tx-restated")
    c.publish_record(bundle, path, text, {"record_id": rid, "git": git, "corrects": CARRIED.name, "corrects_sha256": CARRIED_SHA256,
                                         "supersedes": FIRST_RESTATEMENT.name})
    return 0


if __name__ == "__main__":
    command, args = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    if command == "stage" and not args:
        stage()
    elif command == "submit" and args in ([], ["--resume"]):
        sys.exit(submit(bool(args)))
    elif command == "local" and len(args) == 1:
        sys.exit(batch.run_local(BUILD / REQUEST, args[0], cwd=c.REPO, drop_pdk_match=True))
    elif command == "collect" and not args:
        sys.exit(collect())
    elif command == "restate" and not args:
        sys.exit(restate())
    elif command == "recheck" and len(args) == 1:
        recheck(Path(args[0]))
    else:
        sys.exit(__doc__)
