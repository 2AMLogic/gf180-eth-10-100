"""Hermetic tests for the spec section 4 external models under
``sim/models/`` and their generators: each committed file is exactly what its
generator renders, every value and limit of the section 4.3 table, the
section 4.4 channel bullet and the section 4.1/4.2 network is a named
parameter with the spec's value, each file obeys the harness's fragment
rules, and the channel's own closed-form analysis holds it to the accuracy
its header states. No ngspice is needed; ``test_external_models_ngspice.py``
measures the same files in the simulator.
"""

from __future__ import annotations

import re

import pytest

import gen_channel_cat5 as chan
import gen_ref_network as net
import gen_thevenin_launch as launch
import gen_transformer as xfmr
from harness import testbench

MODELS = chan.DEFAULT_OUTPUT.parent
GENERATORS = (chan, xfmr, net, launch)
GENERATED = {
    chan: MODELS / "channel_cat5.spice",
    xfmr: MODELS / "transformer_ct.spice",
    net: MODELS / "ref_network.spice",
    launch: MODELS / "thevenin_launch.spice",
}

#: The section 4.3 table as spec/target-spec.md prints it: parameter, then
#: nominal, minimum and verification limit.
SPEC_TRANSFORMER = {
    "n": (1.00, 0.98, 1.02),
    "lm": (350e-6, 280e-6, 500e-6),
    "llk": (0.2e-6, 0.1e-6, 0.3e-6),
    "cw": (50e-12, 25e-12, 75e-12),
    "rw": (0.7, 0.4, 1.0),
}
#: The section 4.4 "Channel" bullet.
SPEC_CHANNEL = {
    "z0_nom": 100.0,
    "delay_per_100m": 530e-9,
    "c_per_m": 52e-12,
    "r_dc_per_m": 0.188,
    "att_sqrt_db": 1.84,
    "att_lin_db": 0.023,
    "len_m": 100.0,
    "len_stretch_m": 120.0,
}
#: Sections 4.1 and 4.2.
SPEC_NETWORK = {
    "r_term": 49.9,
    "r_term_tol": 0.01,
    "c_bypass": 0.1e-6,
    "line_load": 100.0,
    "line_load_tol": 0.01,
}
#: The section 4.4 launch convention and loaded launch amplitudes.
SPEC_LAUNCH = {
    "z_diff": 100.0,
    "cal_load": 100.0,
    "amp_100m_peak": 1.00,
    "amp_100m_min": 0.95,
    "amp_100m_max": 1.05,
    "amp_10m_peak": 2.50,
    "amp_10m_min": 2.20,
    "amp_10m_max": 2.80,
}

_SCALE = {"t": 1e12, "g": 1e9, "meg": 1e6, "k": 1e3, "m": 1e-3, "u": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15}


def spice_value(text: str) -> float:
    """A SPICE number: ``530n``, ``0.2u``, ``1.00``, ``1e+09``."""
    match = re.fullmatch(r"([-+]?[0-9.]+(?:[eE][-+]?[0-9]+)?)([a-z]*)", text.lower())
    assert match, text
    mantissa, suffix = match.groups()
    assert not suffix or suffix in _SCALE, text
    return float(mantissa) * (_SCALE[suffix] if suffix else 1.0)


def subckts(text: str) -> dict[str, dict[str, float]]:
    """``{subcircuit: {parameter: value}}`` from every ``.subckt`` line."""
    found = {}
    for line in text.splitlines():
        if line.startswith(".subckt "):
            fields = line.split()
            if "params:" in fields:
                found[fields[1]] = {
                    key: spice_value(value)
                    for key, value in (item.split("=", 1) for item in fields[fields.index("params:") + 1:])
                }
    return found


#: What ngspice-47 applies to each supported suffix, in either case (measured
#: with a suffixed current source into 1 ohm; a 1 f ohm resistor would sit
#: under ngspice's resistor floor). Written out by hand so the regression never
#: reads the implementation's own table back to itself.
NGSPICE_SCALE = (
    ("t", 1e12),
    ("g", 1e9),
    ("meg", 1e6),
    ("k", 1e3),
    ("m", 1e-3),
    ("u", 1e-6),
    ("n", 1e-9),
    ("p", 1e-12),
    ("f", 1e-15),
)


class TestSpiceValue:
    @pytest.mark.parametrize("case", (str.lower, str.upper), ids=("lower", "upper"))
    @pytest.mark.parametrize("suffix, factor", NGSPICE_SCALE)
    def test_each_supported_suffix_scales_as_ngspice_does(self, suffix, factor, case):
        assert spice_value("2.5" + case(suffix)) == pytest.approx(2.5 * factor, rel=1e-12, abs=0.0)

    def test_milli_is_not_mega(self):
        assert spice_value("49.9m") == pytest.approx(49.9e-3)
        assert spice_value("49.9M") == pytest.approx(49.9e-3)
        assert spice_value("49.9meg") == pytest.approx(49.9e6)
        assert spice_value("49.9MEG") == pytest.approx(49.9e6)

    @pytest.mark.parametrize("text", ("1kohm", "49.9ohm", "5mil", "1x"))
    def test_an_unsupported_suffix_is_rejected(self, text):
        with pytest.raises(AssertionError):
            spice_value(text)

    @pytest.mark.parametrize(
        "text, value",
        (
            ("530n", 530e-9),
            ("0.2u", 0.2e-6),
            ("1.00", 1.00),
            ("1e+09", 1e9),
            ("1meg", 1e6),
        ),
    )
    def test_a_plain_number_or_supported_suffix_parses_unchanged(self, text, value):
        assert spice_value(text) == value


class TestGenerators:
    @pytest.mark.parametrize("generator", GENERATORS, ids=lambda g: g.__name__)
    def test_the_committed_file_is_the_generators_output(self, generator):
        assert GENERATED[generator].is_file()
        assert GENERATED[generator].read_bytes() == generator.render().encode("utf-8")
        assert generator.main(["--check"]) == 0

    @pytest.mark.parametrize("generator", GENERATORS, ids=lambda g: g.__name__)
    @pytest.mark.parametrize("drift", ["added_comment", "crlf"])
    def test_check_reports_drift_and_a_write_repairs_it(self, generator, drift, tmp_path, monkeypatch):
        target = tmp_path / GENERATED[generator].name
        monkeypatch.setattr(generator, "DEFAULT_OUTPUT", target)
        assert generator.main(["--check"]) == 1
        assert generator.main([]) == 0
        expected = GENERATED[generator].read_bytes()
        assert target.read_bytes() == expected
        if drift == "crlf":
            target.write_bytes(expected.replace(b"\n", b"\r\n"))
        else:
            target.write_bytes(expected + b"* drifted\n")
        assert generator.main(["--check"]) == 1
        assert generator.main([]) == 0
        assert target.read_bytes() == expected
        assert generator.main(["--check"]) == 0

    @pytest.mark.parametrize("generator", GENERATORS, ids=lambda g: g.__name__)
    def test_the_header_says_what_the_file_is_and_what_it_leaves_out(self, generator):
        lines = GENERATED[generator].read_text().splitlines()
        name = GENERATED[generator].name
        assert lines[0].startswith(f"* {name} -- spec section 4")
        # a title may run over several lines; the provenance follows it and
        # everything before the first card is the header
        first_card = next(i for i, line in enumerate(lines) if line.startswith("."))
        assert f"* GENERATED by sim/models/{generator.__name__}.py; do not edit by hand." in lines[:first_card]
        assert all(line.startswith("*") for line in lines[:first_card])
        text = "\n".join(lines)
        assert "* What it leaves out" in text
        assert "* Usage (fragment" in text

    @pytest.mark.parametrize("generator", GENERATORS, ids=lambda g: g.__name__)
    def test_it_never_owns_what_the_harness_owns(self, generator):
        text = GENERATED[generator].read_text()
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("."):
                assert testbench.directive_kind(stripped.split()[0]) not in testbench.FORBIDDEN_DIRECTIVES, line
        assert testbench.reserved_fragment_param_assignments(text) == []


class TestSpecValues:
    def test_the_section_4_3_table_is_named_parameters(self):
        params = subckts(xfmr.render())["eth_xfmr_ct"]
        assert tuple(xfmr.SPEC_ROWS) == (
            ("n", 1.00, 0.98, 1.02, "", ("1.00", "0.98", "1.02")),
            ("lm", 350e-6, 280e-6, 500e-6, "H", ("350u", "280u", "500u")),
            ("llk", 0.2e-6, 0.1e-6, 0.3e-6, "H", ("0.2u", "0.1u", "0.3u")),
            ("cw", 50e-12, 25e-12, 75e-12, "F", ("50p", "25p", "75p")),
            ("rw", 0.7, 0.4, 1.0, "ohm", ("0.7", "0.4", "1.0")),
        )
        for name, (nominal, low, high) in SPEC_TRANSFORMER.items():
            assert (params[name], params[name + "_min"], params[name + "_max"]) == (nominal, low, high)
        # the same table, passed through, on every block that has a transformer
        for block in ("eth_tx_testload", "eth_ref_network"):
            passed = subckts(net.render())[block]
            for name, (nominal, low, high) in SPEC_TRANSFORMER.items():
                assert (passed[name], passed[name + "_min"], passed[name + "_max"]) == (nominal, low, high)

    def test_the_section_4_4_channel_bullet_is_named_parameters(self):
        params = subckts(chan.render())["eth_tp_cat5"]
        for name, value in SPEC_CHANNEL.items():
            assert params[name] == value, name
        assert (chan.Z0_NOM_OHM, chan.DELAY_PER_100M_S, chan.C_PER_M_F, chan.R_DC_PER_M_OHM) == (100.0, 530e-9, 52e-12, 0.188)
        assert (chan.ATT_SQRT_DB, chan.ATT_LIN_DB, chan.LEN_NOMINAL_M, chan.LEN_STRETCH_M) == (1.84, 0.023, 100.0, 120.0)
        assert chan.FIT_BAND_HZ == (1e6, 125e6)

    def test_the_section_4_1_and_4_2_values_are_named_parameters(self):
        blocks = subckts(net.render())
        termination = blocks["eth_ct_termination"]
        for name in ("r_term", "r_term_tol", "c_bypass"):
            assert termination[name] == SPEC_NETWORK[name], name
        load = blocks["eth_tx_testload"]
        for name, value in SPEC_NETWORK.items():
            assert load[name] == value, name
        network = blocks["eth_ref_network"]
        for name in ("r_term", "r_term_tol", "c_bypass"):
            assert network[name] == SPEC_NETWORK[name], name

    def test_the_launch_values_are_named_parameters(self):
        params = subckts(launch.render())["eth_mdi_thevenin"]
        assert params == SPEC_LAUNCH

    def test_the_transformer_topology_is_the_specified_one(self):
        lines = xfmr.render().splitlines()
        start = lines.index(next(line for line in lines if line.startswith(".subckt eth_xfmr_ct")))
        assert lines[start + 1:] == [
            "Rwp p  pa {rw/2}",
            "Rwm m  ma {rw/2}",
            "Rws s  sa {rw/2}",
            "Rwt t  ta {rw/2}",
            "Llp pa pax {llk/2}",
            "Llm ma max {llk/2}",
            "Vsp1 pax pa1 0",
            "Vsp2 ma1 max 0",
            "Ehalf1 pa1 ct core ma1 0.5",
            "Ehalf2 ct ma1 core ma1 0.5",
            "Vsec sa sa1 0",
            "Esec sa1 ta core ma1 {n}",
            "Lmag core ma1 {lm}",
            "Fmmf1 ma1 core Vsp1 0.5",
            "Fmmf2 ma1 core Vsp2 0.5",
            "Fmmf3 ma1 core Vsec {n}",
            "Cw1 pax sa {cw/2}",
            "Cw2 max ta {cw/2}",
            "Riso1 pax sa {r_iso}",
            "Riso2 max ta {r_iso}",
            ".ends eth_xfmr_ct",
        ]

    def test_the_network_and_launch_elements(self):
        lines = net.render().splitlines()
        blocks = {line.split()[1]: [] for line in lines if line.startswith(".subckt")}
        current = None
        for line in lines:
            if line.startswith(".subckt "):
                current = line.split()[1]
            elif line.startswith(".ends"):
                current = None
            elif current and not line.startswith("*"):
                blocks[current].append(line)
        assert blocks["eth_ct_termination"] == [
            "Rterm_p p ct {r_term*(1+r_p_tol)}",
            "Rterm_m m ct {r_term*(1+r_m_tol)}",
            "Cbyp ct 0 {c_bypass}",
        ]
        assert [line.split()[0] for line in blocks["eth_tx_testload"]] == ["Xterm", "Xfmr", "Rload"]
        assert blocks["eth_tx_testload"][2] == "Rload mdi_p mdi_m {line_load}"
        assert [line.split()[0] for line in blocks["eth_ref_network"]] == ["Xtx_term", "Xtx", "Xrx_term", "Xrx"]
        assert blocks["eth_ref_network"][1].startswith("Xtx txp txm avdd mdi_tx_p mdi_tx_m eth_xfmr_ct")
        assert blocks["eth_ref_network"][3].startswith("Xrx rxp rxm avdd mdi_rx_p mdi_rx_m eth_xfmr_ct")
        assert launch.render().splitlines()[-5:] == [
            ".subckt eth_mdi_thevenin p m in ret params: z_diff=100 cal_load=100 amp_100m_peak=1 "
            "amp_100m_min=0.95 amp_100m_max=1.05 amp_10m_peak=2.5 amp_10m_min=2.2 amp_10m_max=2.8",
            "Eoc pi mi in ret {(z_diff+cal_load)/cal_load}",
            "Rp pi p {z_diff/2}",
            "Rm mi m {z_diff/2}",
            ".ends eth_mdi_thevenin",
        ]


class TestChannel:
    def test_the_committed_netlist_is_the_committed_fit(self):
        lines = chan.DEFAULT_OUTPUT.read_text().splitlines()
        for index, (_, r, inductance) in enumerate(chan.FIT.branches):
            assert f".param rs{index}={r:.12g} ls{index}={inductance:.12g}" in lines
        assert f".param dx={{len_m/{chan.SECTIONS}}} lext={chan.FIT.l_ext:.12g}" in lines
        instances = re.findall(r"^Xs(\d+) (\S+) (\S+) eth_tp_cat5_seg$", "\n".join(lines), re.M)
        assert len(instances) == chan.SECTIONS == 1000
        assert [int(index) for index, _, _ in instances] == list(range(1, chan.SECTIONS + 1))
        chain = ["in"] + [b for _, _, b in instances]
        assert chain[:-1] == [a for _, a, _ in instances] and chain[-1] == "out"
        segment = lines[lines.index(".subckt eth_tp_cat5_seg in out"):lines.index(".ends eth_tp_cat5_seg")]
        count = len(chan.FIT.branches)
        assert segment[1] == "Rdc in x0 {r_dc_per_m*dx}"
        assert segment[2:2 + 2 * count] == [
            line
            for index in range(count)
            for line in (
                f"Rsk{index} x{index} {'x' + str(index + 1) if index < count - 1 else 'xb'} {{rs{index}*dx}}",
                f"Lsk{index} x{index} {'x' + str(index + 1) if index < count - 1 else 'xb'} {{ls{index}*dx}}",
            )
        ]
        assert segment[-2:] == ["Lext xb out {lext*dx}", "Cout out 0 {c_per_m*dx}"]

    def test_the_fit_is_passive_and_starts_at_the_dc_resistance(self):
        for corner, r, inductance in chan.FIT.branches:
            assert corner > 0 and r > 0 and inductance > 0
        assert chan.FIT.l_ext > 0
        corners = [corner for corner, _, _ in chan.FIT.branches]
        assert all(a < b for a, b in zip(corners, corners[1:], strict=False))
        frequencies = [10 ** k for k in range(0, 10)]
        resistance = [chan.r_series_per_m(f) for f in frequencies]
        assert resistance[0] == pytest.approx(chan.R_DC_PER_M_OHM, abs=1e-10)
        assert all(a <= b for a, b in zip(resistance, resistance[1:]))
        assert chan.r_series_per_m(125e6) * 100 == pytest.approx(525.0, rel=0.02)

    def test_delay_and_capacitance_fix_an_inductance_that_is_not_100_ohm(self):
        assert chan.L_FROM_DELAY_H_PER_M == pytest.approx(540.19e-9, rel=1e-4)
        assert chan.Z_FROM_DELAY_OHM == pytest.approx(101.92, rel=1e-4)
        assert "sqrt(L/C) at t_pd / C = 101.9 ohm" in chan.render()
        assert chan.FIT.l_ext < chan.L_FROM_DELAY_H_PER_M
        assert chan.l_internal_per_m(1e6) > chan.l_internal_per_m(125e6) > 0
        # the causal sqrt(f) loss: the delay falls with frequency across
        # most of the band (the lumped ladder adds a fraction of a percent
        # of its own dispersion at the band edge)
        delays = [chan.phase_delay_s(f, 100.0) for f in (1e6, 10e6, 31.25e6)]
        assert delays[0] > delays[1] > delays[2]

    def test_the_closed_form_ladder_is_the_explicit_chain(self):
        for f_hz in (1e6, 31.25e6, 125e6):
            for length in (100.0, 10.0):
                closed = chan.ladder_transfer(f_hz, length, sections=10)
                explicit = chan.chain_transfer(f_hz, length, 10)
                assert closed == pytest.approx(explicit, rel=1e-12)

    def test_the_header_states_the_accuracy_and_the_model_meets_it(self):
        accuracy = chan.accuracy()
        assert accuracy.il_worst_db <= chan.IL_TOLERANCE_DB
        low, high = accuracy.delay_worst_pct
        assert -chan.DELAY_TOLERANCE_PCT <= low <= 0 <= high <= chan.DELAY_TOLERANCE_PCT
        header = chan.render()
        assert f"worst deviation {accuracy.il_worst_db:.3f} dB (at {accuracy.il_worst_at[0]:g} MHz, {accuracy.il_worst_at[1]:g} m)" in header
        assert f"tolerance {chan.IL_TOLERANCE_DB:.2f} dB" in header
        assert f"{low:+.2f} % to {high:+.2f} %; tolerance +/-{chan.DELAY_TOLERANCE_PCT:.1f} %" in header
        assert f"{chan.STEP_DELAY_NS:.1f} ns; tolerance +/-{chan.STEP_DELAY_TOLERANCE_PCT:.1f} %" in header
        for f_mhz in chan.TEST_FREQS_MHZ:
            for length in (chan.LEN_NOMINAL_M, chan.LEN_STRETCH_M):
                assert abs(chan.il_deviation_db(f_mhz * 1e6, length)) <= chan.IL_TOLERANCE_DB
                assert abs(chan.delay_deviation_pct(f_mhz * 1e6, length)) <= chan.DELAY_TOLERANCE_PCT

    def test_the_attenuation_law_is_the_spec_fit(self):
        assert chan.alpha_db_per_100m(1e6) == pytest.approx(1.863)
        assert chan.alpha_db_per_100m(31.25e6) == pytest.approx(11.0, abs=0.01)
        assert chan.alpha_db_per_100m(125e6) == pytest.approx(23.445, abs=0.01)

    def test_the_fit_is_reproducible(self):
        derived = chan.derive()
        assert len(derived.branches) == len(chan.FIT.branches)
        for (ca, ra, la), (cb, rb, lb) in zip(derived.branches, chan.FIT.branches, strict=True):
            assert ca == pytest.approx(cb, rel=1e-9)
            assert ra == pytest.approx(rb, rel=1e-9, abs=1e-15)
            assert la == pytest.approx(lb, rel=1e-9, abs=1e-18)
        assert derived.l_ext == pytest.approx(chan.FIT.l_ext, rel=1e-9)
        assert chan.main(["--refit"]) == 0
