"""The 100BASE-TX signal detector of issue #67: the committed sheet is what its
generator writes, the netlist keeps 6 V devices on the pins, and the campaign's
grader reads hit streams correctly. No simulator or PDK needed."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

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
    assert len(campaign.points()) == 45
    assert campaign.VTH_SABOTAGE < campaign.VPEAK_NEG < campaign.VTH_OFF < campaign.VTH_ON
    assert 2 * campaign.VPEAK_NEG == 0.18 and 2 * campaign.VPEAK_HALF == 0.50


def test_the_frequency_route_returns_the_launch_through_a_flat_delay():
    """H = a 3-sample delay: the response is the launch, shifted."""
    import cmath

    h = [cmath.exp(-2j * cmath.pi * k * 3 / linear.N) for k in range(linear.N // 2 + 1)]
    h[-1] = complex(h[-1].real)
    out = linear.respond(h, [(0.0, 0.0), (100.0, 0.0), (110.0, 1.0), (200.0, 1.0), (210.0, 0.0)], 300.0)
    assert abs(out[108] - 0.5) < 1e-6 and abs(out[163] - 1.0) < 1e-6 and abs(out[260]) < 1e-6


def test_staging_uses_complete_line_inputs_and_freezes_their_sources(tmp_path, monkeypatch):
    """A partial fleet IDLE file must not shadow the checked FFT waveform.
    A later line result must not rewrite the provenance of already staged DUT decks."""
    import hashlib
    import json

    monkeypatch.setattr(campaign, "BUILD", tmp_path)
    monkeypatch.setattr(campaign, "points", lambda: [("tt", "tt", 27.0, 3.30)])

    def transient(uid, where, stop):
        unit = tmp_path / where / "line" / uid
        unit.mkdir(parents=True, exist_ok=True)
        pin = unit / "pin.txt"
        pin.write_text(f"0 0\n1e-6 0\n1.01e-6 1\n1.02e-6 2\n1.03e-6 1\n1.04e-6 0\n{stop * 1e-9} 0\n")
        (unit / "stdout.bin").write_bytes(b"\nDONE\n")
        (unit / "unit.json").write_text(json.dumps({
            "result": {"id": uid, "status": "pass", "exit_code": 0},
            "output_sha256": {"pin.txt": hashlib.sha256(pin.read_bytes()).hexdigest()},
        }))
        return pin

    transient("pulse_direct", "fleet", 20_000)
    transient("pulse_100m", "local", 8_000)
    # The engine can print DONE after a truncated transient.
    transient("idle100", "fleet", 1_100)
    fft_dir = tmp_path / "linear"
    fft_dir.mkdir()
    (fft_dir / "pin.txt").write_text("0 0\n5e-7 0.1\n2.6e-5 0\n")
    (fft_dir / "check.txt").write_text("12.00 2.8000 34 2.0000\n")

    campaign.stage("dut")
    manifest = json.loads((tmp_path / "stage" / "dut" / "line-inputs.json").read_text())
    assert manifest["idle100"]["source"] == "linear"
    assert manifest["idle100"]["arrival_ns"] == 500
    assert manifest["pulse_direct"]["source"] == "fleet"
    assert manifest["pulse_100m"]["source"] == "local"

    # A previous result may survive restaging. It counts only while the deck
    # and its detector netlist match the ones being attributed in the record.
    stage = tmp_path / "stage" / "dut"
    done = tmp_path / "local" / "dut" / "idle_tt"
    done.mkdir(parents=True)
    (done / "stdout.bin").write_bytes(b"\nDONE\n")
    (done / "unit.json").write_text(json.dumps({
        "key": {"deck_sha256": collect.sha(stage / "idle_tt.spice"),
                "inputs": {campaign.DUT.name: collect.sha(campaign.DUT)}},
        "result": {"id": "idle_tt", "status": "pass", "exit_code": 0},
    }))
    assert collect.unit_dir("dut", "idle_tt") == done

    transient("idle100", "fleet", 26_000)
    assert campaign.load_pin("idle100")[-1][0] == 26_000
    text = collect.line_description(manifest)
    assert "FFT" in text and "12.00 mV" in text and "34 mV" in text
    assert "0.25 ns" not in text and "capacity" not in text
    campaign.stage("dut")
    updated = json.loads((tmp_path / "stage" / "dut" / "line-inputs.json").read_text())
    assert updated["idle100"]["source"] == "fleet"
    assert "FFT" not in collect.line_description(updated)
    assert collect.unit_dir("dut", "idle_tt") is None
