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
