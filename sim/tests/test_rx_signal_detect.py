"""The 100BASE-TX signal detector of issue #67: the committed sheet is what its
generator writes, the netlist keeps 6 V devices on the pins, and the campaign's
grader reads hit streams correctly. No simulator or PDK needed."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

SIM_DIR = Path(__file__).resolve().parents[1]
DESIGN = SIM_DIR.parent / "design"
sys.path.insert(0, str(DESIGN))
sys.path.insert(0, str(SIM_DIR / "rx-signal-detect"))
import campaign  # noqa: E402
import collect  # noqa: E402
import linear  # noqa: E402

NETLIST = (DESIGN / "netlist" / "eth_sig_det.spice").read_text()


def test_the_committed_sheet_is_what_the_generator_writes(tmp_path):
    spec = importlib.util.spec_from_file_location("gen_sd", DESIGN / "gen_signal_detect.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.HERE = tmp_path
    module.main()
    for name in ("eth_sig_det.sch", "sd_slicer.sch", "sd_slicer.sym"):
        assert (tmp_path / name).read_text() == (DESIGN / name).read_text(), name


def test_no_subcircuit_name_is_reused_with_another_body():
    """A deck may include the detector beside the front end: ngspice keeps one
    definition per name, so a shared name has to mean the same circuit."""
    def bodies(text):
        return {m[1]: [line for line in m[0].splitlines() if not line.startswith("*")]
                for m in re.finditer(r"^\.subckt (\S+) .*?^\.ends", text, re.M | re.S)}

    fe = bodies((DESIGN / "netlist" / "eth_rx_fe.spice").read_text())
    sd = bodies(NETLIST)
    assert "sd_slicer" in sd
    for name in fe.keys() & sd.keys():
        assert sd[name] == fe[name], name


def test_every_device_on_a_pin_is_thick_oxide():
    top = NETLIST.split(".subckt eth_sig_det ", 1)[1].split(".ends", 1)[0]
    on_pins = [line.split() for line in top.splitlines()
               if re.match(r"X\S", line) and {"rxp", "rxn"} & set(line.split()[1:5])]
    assert sorted(words[0] for words in on_pins) == ["XMFN", "XMFP"]
    assert all("nfet_06v0" in words for words in on_pins)


def test_hits_are_decoded_from_the_instance_bit_code(tmp_path):
    path = tmp_path / "code.txt"
    # instance 0 dp low 10..20 ns, instance 1 dn low 15..30 ns
    path.write_text("0 0\n1e-8 1\n1.5e-8 9\n2e-8 8\n3e-8 0\n4e-8 0\n")
    spans, end = collect.hits(path, 2)
    assert end == 40.0
    assert [[[(round(a), round(b)) for a, b in pol] for pol in inst] for inst in spans] == [
        [[(10, 20)], []], [[], [(15, 30)]]]


def test_the_three_sigma_bounds_bracket_the_mean():
    s = collect.stats([0.16, 0.17, 0.18])
    assert s["lo3"] < s["mean"] < s["hi3"]
    assert abs((s["hi3"] - s["lo3"]) - 6 * s["sd"]) < 1e-12


def test_the_matrix_is_m45_and_the_control_sits_below_the_negative_level():
    pts = campaign.points()
    assert len(pts) == 45
    assert pts[0] == ("tt_m40c_2p97v", "tt", -40.0, 2.97) and pts[-1] == ("sf_125c_3p63v", "sf", 125.0, 3.63)
    assert campaign.VTH_SABOTAGE < campaign.VPEAK_NEG < campaign.VTH_OFF < campaign.VTH_ON
    assert 2 * campaign.VPEAK_NEG == 0.18 and 2 * campaign.VPEAK_HALF == 0.50


def test_the_frequency_route_returns_the_launch_through_a_flat_delay():
    """H = a 3-sample delay: the response is the launch, shifted."""
    import cmath

    h = [cmath.exp(-2j * cmath.pi * k * 3 / linear.N) for k in range(linear.N // 2 + 1)]
    h[-1] = complex(h[-1].real)
    out = linear.respond(h, [(0.0, 0.0), (100.0, 0.0), (110.0, 1.0), (200.0, 1.0), (210.0, 0.0)], 300.0)
    assert abs(out[108] - 0.5) < 1e-6 and abs(out[163] - 1.0) < 1e-6 and abs(out[260]) < 1e-6


def _unit(directory, uid, deck_sha, inputs, outputs):
    """A passing unit as ``klt sim`` leaves it: outputs, stdout and unit.json."""
    directory.mkdir(parents=True, exist_ok=True)
    for name, text in outputs.items():
        (directory / name).write_text(text)
    (directory / "stdout.bin").write_bytes(b"\nDONE\n")
    (directory / "unit.json").write_text(json.dumps({
        "key": {"deck_sha256": deck_sha, "inputs": inputs},
        "result": {"id": uid, "status": "pass", "exit_code": 0,
                   "stdout_sha256": hashlib.sha256(b"\nDONE\n").hexdigest()},
        "output_sha256": {name: campaign.sha(directory / name) for name in outputs},
    }))


def _line_unit(build, uid, where, stop_ns, peak=2.0):
    deck, models, _ = campaign.line_decks()[uid]
    # A ramp to the peak and back, sampled every 1 ns as the line run is.
    ramp = "".join(f"{(1000 + k) * 1e-9:.9e} {peak * (20 - abs(20 - k)) / 20:.6e}\n" for k in range(41))
    pin = f"0 0\n{ramp}{stop_ns * 1e-9} 0\n"
    directory = build / where / "line" / uid
    _unit(directory, uid, hashlib.sha256(deck.encode()).hexdigest(),
          {name: campaign.sha(campaign.SIM / "models" / name) for name in models}, {"pin.txt": pin})
    return directory


def _fft_result(build):
    """What ``linear.run`` leaves behind."""
    directory = build / "linear"
    directory.mkdir()
    (directory / "pin.txt").write_text("0 0\n5e-7 0.1\n2.6e-5 0\n")
    (directory / "manifest.json").write_text(json.dumps({
        "inputs": campaign.linear_inputs(), "pin_sha256": campaign.sha(directory / "pin.txt"),
        "pulse_check": ["12.00", "2.8000", "34", "2.0000"], "pulse_reference_sha256": {}}))


def _detector_unit(build, where, uid, stop_ns):
    stage = build / "stage" / "dut"
    inputs = {name: campaign.sha(stage / name) for name in (campaign.DUT.name, campaign.MODELS[1])}
    directory = build / where / "dut" / uid
    _unit(directory, uid, campaign.sha(stage / f"{uid}.spice"), inputs,
          {"code.txt": f"0 0\n{stop_ns * 1e-9:.9e} 0\n"})
    return directory


def _idle_stop(build):
    return float(re.search(r"^tran \S+ (\S+)n\b", (build / "stage" / "dut" / "idle_tt.spice").read_text(), re.M)[1])


@pytest.fixture
def build(tmp_path, monkeypatch):
    monkeypatch.setattr(campaign, "BUILD", tmp_path)
    monkeypatch.setattr(campaign, "points", lambda: [("tt", "tt", 27.0, 3.30)])
    return tmp_path


def test_staging_uses_complete_line_inputs_and_freezes_their_sources(build):
    """A partial fleet IDLE file must not shadow the checked FFT waveform.
    A later line result must not rewrite the provenance of already staged DUT decks."""
    _line_unit(build, "pulse_direct", "fleet", 20_000)
    _line_unit(build, "pulse_100m", "local", 8_000)
    # The engine can print DONE after a truncated transient.
    _line_unit(build, "idle100", "fleet", 1_100)
    _fft_result(build)

    campaign.stage("dut")
    manifest = json.loads((build / "stage" / "dut" / "line-inputs.json").read_text())
    assert manifest["idle100"]["source"] == "linear"
    assert manifest["idle100"]["arrival_ns"] == 500
    assert manifest["pulse_direct"]["source"] == "fleet"
    assert manifest["pulse_100m"]["source"] == "local"

    # A previous result may survive restaging. It counts only while the deck
    # and its detector netlist match the ones being attributed in the record.
    done = _detector_unit(build, "local", "idle_tt", _idle_stop(build))
    assert collect.unit_dir("dut", "idle_tt") == done

    _line_unit(build, "idle100", "fleet", 26_000)
    assert campaign.load_pin("idle100")[-1][0] == 26_000
    text = collect.line_description(manifest)
    assert "FFT" in text and "12.00 mV" in text and "34 mV" in text
    assert "0.25 ns" not in text and "capacity" not in text
    campaign.stage("dut")
    updated = json.loads((build / "stage" / "dut" / "line-inputs.json").read_text())
    assert updated["idle100"]["source"] == "fleet"
    assert "FFT" not in collect.line_description(updated)
    assert collect.unit_dir("dut", "idle_tt") is None


@pytest.mark.parametrize("stale", ["deck", "model"])
def test_a_line_result_of_another_request_is_not_selected(build, stale):
    """An intact, complete fleet waveform from an earlier launch or model loses
    to the local one that matches the current line request."""
    fleet = _line_unit(build, "pulse_direct", "fleet", 20_000, peak=2.0)
    _line_unit(build, "pulse_direct", "local", 20_000, peak=1.0)
    assert campaign.line_input("pulse_direct")[1]["source"] == "fleet"
    record = json.loads((fleet / "unit.json").read_text())
    if stale == "deck":
        record["key"]["deck_sha256"] = "0" * 64
    else:
        record["key"]["inputs"][campaign.MODELS[0]] = "0" * 64
    (fleet / "unit.json").write_text(json.dumps(record))
    points, info = campaign.line_input("pulse_direct")
    assert info["source"] == "local" and max(v for _, v in points) == 1


@pytest.mark.parametrize("stale", ["inputs", "waveform"])
def test_the_fft_waveform_is_bound_to_what_made_it(build, stale):
    _fft_result(build)
    assert campaign.line_input("idle100")[1]["source"] == "linear"
    if stale == "waveform":
        (build / "linear" / "pin.txt").write_text("0 0\n5e-7 0.2\n2.6e-5 0\n")
    else:
        path = build / "linear" / "manifest.json"
        made = json.loads(path.read_text())
        made["inputs"]["pulse_100m.spice"] = "0" * 64
        path.write_text(json.dumps(made))
    with pytest.raises(FileNotFoundError):
        campaign.line_input("idle100")


@pytest.mark.parametrize("fault", ["truncated", "missing", "ended early", "no hash"])
def test_a_bad_detector_trace_falls_through_to_a_valid_copy(build, fault):
    _line_unit(build, "pulse_direct", "local", 20_000)
    _line_unit(build, "pulse_100m", "local", 8_000)
    _line_unit(build, "idle100", "local", 26_000)
    campaign.stage("dut")
    stop = _idle_stop(build)
    fleet = _detector_unit(build, "fleet", "idle_tt", stop / 2 if fault == "ended early" else stop)
    if fault == "truncated":
        (fleet / "code.txt").write_text("0 0\n")
    elif fault == "missing":
        (fleet / "code.txt").unlink()
    elif fault == "no hash":
        record = json.loads((fleet / "unit.json").read_text())
        del record["output_sha256"]
        (fleet / "unit.json").write_text(json.dumps(record))
    assert collect.unit_dir("dut", "idle_tt") is None
    local = _detector_unit(build, "local", "idle_tt", stop)
    assert collect.unit_dir("dut", "idle_tt") == local


def test_a_deck_without_a_manifest_is_timed_from_its_own_pwl(build):
    _line_unit(build, "pulse_direct", "local", 20_000)
    _line_unit(build, "pulse_100m", "local", 8_000)
    _line_unit(build, "idle100", "local", 26_000)
    campaign.stage("dut")
    deck = build / "stage" / "dut" / "idle_tt.spice"
    arrival = campaign.line_input("idle100")[1]["arrival_ns"]
    assert collect.staged_arrival(deck) == arrival
    # A later line result does not move the origin of the staged run.
    _line_unit(build, "idle100", "fleet", 26_000, peak=-2.0)
    assert collect.staged_arrival(deck) == arrival


def test_the_fft_run_writes_what_staging_accepts(build, monkeypatch):
    """``linear.run`` without ngspice: its manifest has to satisfy the reader."""
    _line_unit(build, "pulse_direct", "local", 20_000)
    _line_unit(build, "pulse_100m", "local", 8_000)

    def transfer(deck, work):
        (work / "h.txt").write_text("")
        return []

    monkeypatch.setattr(linear, "transfer", transfer)
    monkeypatch.setattr(linear, "difference", lambda h, uid, stop: (0.012, 2.8))
    monkeypatch.setattr(linear, "respond", lambda h, pwl, stop: [0.0] * 500 + [0.1] * int(stop - 499))
    linear.run()
    info = campaign.line_input("idle100")[1]
    assert info["source"] == "linear" and info["arrival_ns"] == pytest.approx(500)
    assert info["pulse_check"] == ["12.00", "2.8000", "12", "2.8000"]
    assert set(info["pulse_reference_sha256"]) == {"pulse_direct", "pulse_100m"}


def test_every_dut_side_deck_pins_ngspice_to_one_thread(build, monkeypatch):
    """The fleet worker runs several decks side by side; unpinned, each takes a
    thread per vCPU and a shard of minute-long units runs past the job bound."""
    monkeypatch.setattr(campaign, "points", lambda: [("tt", "tt", 27.0, 3.30), ("tt63", "tt", 27.0, 3.63)])
    campaign.stage("mc")
    campaign.stage("pins")
    _line_unit(build, "pulse_direct", "fleet", 20_000)
    _line_unit(build, "pulse_100m", "local", 8_000)
    _line_unit(build, "idle100", "fleet", 26_000)
    campaign.stage("dut")
    decks = sorted(p for p in (build / "stage").glob("*/*.spice") if p.name not in (campaign.DUT.name, *campaign.MODELS))
    assert len(decks) == 4 + 5 + 4
    for deck in decks:
        lines = deck.read_text().splitlines()
        assert lines.count(".control") == 1 and lines[lines.index(".control") + 1] == "set num_threads=1", deck
    # The known exception: the `line` decks are hashed into `line_inputs`, so
    # pinning them would orphan their completed run. Pin them when they re-run.
    line = campaign.line_decks()
    assert set(line) == {"idle100", "pulse_direct", "pulse_100m"}
    assert all("num_threads" not in deck for deck, _, _ in line.values())


def test_the_provenance_names_the_backends_that_were_graded():
    empty = {"engine": [], "pdk": [], "worker_klt": [], "client_klt": [], "instances": []}
    local = {"engine": ["47"], "klt": ["0.10.13"], "pdk": ["unknown"]}
    s = {"fleet": empty, "local": local, "graded": {"fleet": [], "local": ["dc_tt"]}, "replay": "Icarus 13.0"}
    assert collect.provenance_lines(s) == [
        "- Graded dispatch host units (1: dc_tt): ngspice 47; klt 0.10.13; PDK unknown.",
        "- The replay into the RTL ran under Icarus 13.0."]


@pytest.mark.parametrize("probe, expected", [
    (FileNotFoundError("iverilog"), "unknown"),
    (subprocess.CalledProcessError(1, "iverilog"), "unknown"),
    ("", "unknown"),
    ("Icarus 13.0\nmore\n", "Icarus 13.0")])
def test_the_replay_tool_is_unknown_when_iverilog_cannot_say(monkeypatch, probe, expected):
    def run(cmd, **kwargs):
        if isinstance(probe, Exception):
            raise probe
        return subprocess.CompletedProcess(cmd, 0, stdout=probe)

    monkeypatch.setattr(collect.subprocess, "run", run)
    assert collect.replay_tool() == expected


@pytest.mark.parametrize("captured", [True, False])
def test_a_stale_fleet_copy_does_not_reach_the_attribution(build, monkeypatch, tmp_path, captured):
    """A retry leaves a fleet copy of another deck beside the valid host one:
    only the graded copy may name the backend, engine, klt, PDK and thread pin."""
    monkeypatch.setattr(collect, "GRADED", {})
    monkeypatch.setattr(campaign, "PDK_ROOT", tmp_path / "collecting-host")
    stage = build / "stage" / "mc"
    stage.mkdir(parents=True)
    (stage / "dc_tt.spice").write_text(".control\necho DONE\n.endc\n")
    deck = campaign.sha(stage / "dc_tt.spice")
    inputs = {campaign.DUT.name: campaign.sha(campaign.DUT)}
    (stage / campaign.DUT.name).write_bytes(campaign.DUT.read_bytes())
    for where, deck_sha, engine in (("fleet", "0" * 64, "46"), ("local", deck, "47")):
        directory = build / where / "mc" / "dc_tt"
        _unit(directory, "dc_tt", deck_sha, inputs, {})
        record = json.loads((directory / "unit.json").read_text())
        record["result"]["engine_version"] = engine
        (directory / "unit.json").write_text(json.dumps(record))
    if captured:
        (stage / "local-dc_tt-report.json").write_text(json.dumps({"environment": {"klt_version": "9.9"}}))
        (stage / "local-dc_tt-pdk.txt").write_text("gf180mcuD, run-time stamp\n")

    assert collect.unit_dir("mc", "dc_tt") == build / "local" / "mc" / "dc_tt"
    env = collect.sources()
    assert env["graded"] == {"fleet": [], "local": ["dc_tt"]}
    assert env["fleet"]["engine"] == [] and env["local"]["engine"] == ["47"]
    assert env["local"]["klt"] == (["9.9"] if captured else ["unknown"])
    assert env["local"]["pdk"] == (["gf180mcuD, run-time stamp"] if captured else ["unknown"])
    assert collect.thread_description().startswith("- 0 of 1 graded DUT-side")
