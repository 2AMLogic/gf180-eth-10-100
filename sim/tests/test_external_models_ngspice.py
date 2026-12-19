"""Simulator-backed acceptance of the spec section 4 external models under
``sim/models/``: the channel's insertion loss and delay against the
attenuation law and 530 ns, the loaded transformer's corner against the
23 kHz estimate, the reference network's termination, bypass and line-side
load, and the Thevenin launch's loaded and open-circuit amplitudes.

Every assertion is against the value the model's own header states, so the
committed netlist is held to its documentation, and each tolerance comes
from the generator module that wrote it.

These tests need ``ngspice`` on ``PATH`` and skip, with the reason, without
it; they use no PDK device, so unlike ``test_smoke_tx_channel.py`` they do
not need the ``gf180mcuD`` kit. Deselect them with ``-m "not simulator"``.
"""

from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
from pathlib import Path

import pytest

import gen_channel_cat5
import gen_ref_network
import gen_thevenin_launch
import gen_transformer
from harness import corners, pdk, runner, testbench
from measure.tx_waveform import load_wrdata

CHANNEL = gen_channel_cat5.DEFAULT_OUTPUT
TRANSFORMER = gen_transformer.DEFAULT_OUTPUT
NETWORK = gen_ref_network.DEFAULT_OUTPUT
LAUNCH = gen_thevenin_launch.DEFAULT_OUTPUT

pytestmark = pytest.mark.simulator

_MEASURE = re.compile(r"^\s*(m_\w+)\s*=\s*([-+]?[0-9.]+(?:[eE][-+]?[0-9]+)?)\s*$", re.M)
_FAILURE = re.compile(r"^\s*(?:Error|ERROR|Fatal|.*singular matrix|.*aborted)", re.M)


def require_ngspice() -> str:
    """The pinned simulator, or a skip naming what is missing or too old."""
    if shutil.which(runner.NGSPICE) is None:
        pytest.skip(f"{runner.NGSPICE} is not on PATH")
    version = runner.ngspice_version()
    match = re.search(r"ngspice-(\d+)", version)
    if match is None:  # pragma: no cover - an unparseable banner
        pytest.skip(f"cannot read the ngspice major version from {version!r}")
    major = int(match.group(1))
    if major < 46:
        pytest.skip(f"ngspice major version {major} is below the harness's floor of 46")
    return version


def run_deck(tmp_path: Path, text: str, timeout_s: int = 900) -> tuple[dict[str, float], list[tuple[str, float]], str]:
    """Run one self-contained deck in batch mode. Returns ``(last value per
    measurement name, every measurement in file order, the raw log)`` and
    fails the test on a non-zero exit or a fatal diagnostic."""
    deck = tmp_path / "deck.cir"
    deck.write_text(text)
    proc = subprocess.run(
        [runner.NGSPICE, "-b", "-o", "deck.log", deck.name],
        capture_output=True, text=True, timeout=timeout_s, cwd=tmp_path, check=False,
    )
    log = (tmp_path / "deck.log").read_text(errors="replace") if (tmp_path / "deck.log").is_file() else ""
    output = proc.stdout + "\n" + proc.stderr + "\n" + log
    failure = _FAILURE.search(output)
    assert proc.returncode in runner.ACCEPTED_EXIT_CODES and failure is None, output[-3000:]
    # ``m_foo = ...`` prints are returned as ``foo``, as the harness names them
    found = [(name[2:], float(value)) for name, value in _MEASURE.findall(log)]
    return dict(found), found, log


def include(*models: Path) -> str:
    return "\n".join(f'.include "{model}"' for model in models)


def crossing(times, values, target: float, start: float = 0.0, falling: bool = False) -> float | None:
    """The argument at the first rising crossing of ``target`` after
    ``start`` (falling when ``falling``), by linear interpolation."""
    previous = None
    for t, v in zip(times, values, strict=True):
        if t < start:
            continue
        if previous is not None:
            t0, v0 = previous
            if (v <= target < v0) if falling else (v >= target > v0):
                return t0 + (target - v0) * (t - t0) / (v - v0)
        previous = (t, v)
    return None


def first_order_gain(f_hz: float, r_source: float, r_load: float, lm: float, tap: float = 1.0) -> float:
    """``|V(load) / V(source, open circuit)|`` of the first-order section 4.3
    model: ``r_source`` and ``r_load`` as seen at the ideal winding (the
    external resistances plus their winding resistances), ``lm`` across the
    winding, leakage and interwinding capacitance left out. ``tap`` is the
    fraction of the load voltage the measurement taps."""
    w = 2 * math.pi * f_hz
    return tap * r_load / abs(complex(r_source + r_load, r_source * r_load / (w * lm)))


# ---------------------------------------------------------------------------
# the link, through the harness
# ---------------------------------------------------------------------------

def test_the_whole_link_runs_through_the_harness(tmp_path):
    """A testbench manifest names all four model files: the harness resolves,
    hashes, freezes and composes them with its own parameters and control
    block, and the composed deck runs. The launch drives the channel, the
    channel drives the RX pair, and the RX pins see the launched amplitude
    less the channel's loss and the RX pair's divider. No PDK device is
    involved, so the point uses a corner with no model section."""
    require_ngspice()
    directory = tmp_path / "link" / "testbench"
    directory.mkdir(parents=True)
    (directory / "link.spice").write_text(
        "Vsrc src 0 ac 1\n"
        "Xsrc mdi 0 src 0 eth_mdi_thevenin\n"
        "Xch mdi out eth_tp_cat5 len_m={chan_len_m}\n"
        "Xnet txp txm rxp rxm avdd mdi_tx_p mdi_tx_m out 0 eth_ref_network\n"
        "Vavdd avdd 0 0\n"
    )
    manifest = {
        "name": "link",
        "description": "spec section 4 external models end to end: launch, channel, RX pair",
        "claim": "None -- a model check, not a spec claim",
        "netlist": "link.spice",
        "subckts": [str(path) for path in (TRANSFORMER, NETWORK, CHANNEL, LAUNCH)],
        "netlist_provenance": "schematic",
        "nominal_supply_v": 3.3,
        "supply_tolerance": 0.0,
        "temperatures_c": [27],
        "params": {"chan_len_m": 100},
        "analyses": ["ac lin 1 1e6 1e6"],
        "options": ["klu"],
        "measure": {"rx": "mag(v(rxp)-v(rxm))"},
        "checks": {"rx": {"min": 0.3, "max": 0.5, "description": "launched 1 V less the channel and the RX pair"}},
    }
    (directory / testbench.MANIFEST_NAME).write_text(json.dumps(manifest, indent=2) + "\n")
    bench = testbench.load(directory)
    assert [path.name for path in bench.subckts] == [path.name for path in (TRANSFORMER, NETWORK, CHANNEL, LAUNCH)]
    assert bench.captured_subckts() == tuple(path.read_bytes() for path in (TRANSFORMER, NETWORK, CHANNEL, LAUNCH))
    kit = pdk.Pdk(name="none", path=tmp_path, variant="none", source="test", model_lib_rel="models.lib")
    point = corners.PvtPoint(corners.Corner(name="ideal", sections=(), description="no devices"), 27.0, 3.3)
    result = runner.run_point(bench, kit, point, tmp_path / "work", num_threads=1)
    assert result.status == "ok", result.message
    # first order: the RX pair's line-side impedance terminates the channel,
    # the core voltage divides across the winding and the back termination
    rw = gen_transformer.WINDING_RESISTANCE[1]
    back = 2 * gen_ref_network.R_TERM_OHM
    w = 2 * math.pi * 1e6
    core = 1j * w * gen_transformer.MAGNETIZING[1] * (rw + back) / (1j * w * gen_transformer.MAGNETIZING[1] + rw + back)
    z_in = rw + core
    delivered = 2 * abs(gen_channel_cat5.ladder_transfer(1e6, 100.0, z_load=z_in))
    expected = delivered * abs(core / z_in) * back / (back + rw)
    assert result.measurements["rx"] == pytest.approx(expected, rel=0.03)


# ---------------------------------------------------------------------------
# channel
# ---------------------------------------------------------------------------

SWEEP_FREQS = " ".join(f"{f * 1e6:.10g} {f * 1.001e6:.10g}" for f in gen_channel_cat5.TEST_FREQS_MHZ)


def channel_sweep_deck(length_m: float) -> str:
    """The channel launched by the Thevenin source, probed at each test
    frequency and 0.1 % above it: one single-point AC analysis per frequency.
    The launch programs the loaded MDI amplitude, so ``v(in)`` is the
    reference a 100 ohm through-connection would deliver and the insertion
    loss is ``-20 log10(|v(out) / v(in)|)``."""
    return f"""* channel_cat5 acceptance, {length_m} m
{include(CHANNEL, LAUNCH)}
Vsrc src 0 ac 1
Xsrc in 0 src 0 eth_mdi_thevenin
Xch in out eth_tp_cat5 len_m={length_m}
Rload out 0 100
.options klu
.control
set num_threads=1
foreach f {SWEEP_FREQS}
  ac lin 1 $f $f
  let h = v(out)/v(src)
  let m_il = -db(mag(h))
  let m_phase = ph(h)
  print m_il
  print m_phase
end
quit
.endc
.end
"""


@pytest.fixture(scope="module")
def swept(tmp_path_factory):
    """``swept(length)``: the ``il`` / ``phase`` measurements of one AC sweep
    of the committed channel at that length, run once per length and shared
    by the two tests that read them."""
    runs: dict[float, list[tuple[str, float]]] = {}

    def run(length_m: float) -> list[tuple[str, float]]:
        if length_m not in runs:
            _, runs[length_m], _ = run_deck(
                tmp_path_factory.mktemp(f"channel{int(length_m)}m"), channel_sweep_deck(length_m))
        return runs[length_m]

    return run


class TestChannel:

    @pytest.mark.parametrize("length_m", [100.0, 120.0])
    def test_insertion_loss_follows_the_attenuation_law(self, swept, length_m):
        """Nine frequencies spanning 1-125 MHz, launched through the Thevenin
        source, against ``alpha(f) * length / 100 m``."""
        require_ngspice()
        found = swept(length_m)
        # every second frequency is the 0.1 % companion of a test frequency
        losses = [value for name, value in found if name == "il"][::2]
        assert len(losses) == len(gen_channel_cat5.TEST_FREQS_MHZ)
        worst = 0.0
        for f_mhz, measured in zip(gen_channel_cat5.TEST_FREQS_MHZ, losses, strict=True):
            spec = gen_channel_cat5.alpha_db_per_100m(f_mhz * 1e6) * length_m / 100.0
            deviation = measured - spec
            assert abs(deviation) <= gen_channel_cat5.IL_TOLERANCE_DB, (f_mhz, length_m, deviation)
            # the netlist agrees with the generator's closed-form ladder
            assert deviation == pytest.approx(gen_channel_cat5.il_deviation_db(f_mhz * 1e6, length_m), abs=2e-3)
            worst = max(worst, abs(deviation))
        stated = gen_channel_cat5.accuracy()
        assert worst <= stated.il_worst_db + 0.01

    @pytest.mark.parametrize("length_m", [100.0, 120.0])
    def test_group_delay_stays_near_530_ns(self, swept, length_m):
        """``-d(arg H)/d(omega)`` from points 0.1 % apart in frequency."""
        require_ngspice()
        phases = [value for name, value in swept(length_m) if name == "phase"]
        assert len(phases) == 2 * len(gen_channel_cat5.TEST_FREQS_MHZ)
        nominal = gen_channel_cat5.DELAY_PER_100M_S * length_m / 100.0
        worst = 0.0
        for k, f_mhz in enumerate(gen_channel_cat5.TEST_FREQS_MHZ):
            dphi = (phases[2 * k + 1] - phases[2 * k] + math.pi) % (2 * math.pi) - math.pi
            delay = -dphi / (2 * math.pi * f_mhz * 1e3)
            deviation_pct = (delay / nominal - 1.0) * 100.0
            assert abs(deviation_pct) <= gen_channel_cat5.DELAY_TOLERANCE_PCT, (f_mhz, length_m, deviation_pct)
            worst = max(worst, abs(deviation_pct))
        assert worst <= max(abs(limit) for limit in gen_channel_cat5.accuracy().delay_worst_pct) + 0.1

    def test_transient_step_delay(self, tmp_path):
        """The 50 % crossing of the far end for a 1 ns step at 100 m, within
        the tolerance the header states around 530 ns."""
        require_ngspice()
        text = f"""* channel_cat5 step delay
{include(CHANNEL, LAUNCH)}
Vsrc src 0 PULSE(0 1 20n 1n 1n 400n 800n)
Xsrc in 0 src 0 eth_mdi_thevenin
Xch in out eth_tp_cat5 len_m=100
Rload out 0 100
.options klu method=gear
.save v(out) v(src)
.tran 100p 900n
.control
set num_threads=1
run
wrdata step.dat v(src) v(out)
quit
.endc
.end
"""
        run_deck(tmp_path, text)
        t_src, v_src = load_wrdata(tmp_path / "step.dat", column=1)
        t_out, v_out = load_wrdata(tmp_path / "step.dat", column=2)
        source_half = crossing(t_src, v_src, 0.5, 0.0)
        # the launch programs a 1 V loaded amplitude at the MDI, so the far
        # end's 50 % point is 0.5 V
        far_half = crossing(t_out, v_out, 0.5, 4e-7)
        assert source_half is not None and far_half is not None
        delay = far_half - source_half
        nominal = gen_channel_cat5.DELAY_PER_100M_S
        assert abs(delay / nominal - 1.0) * 100.0 <= gen_channel_cat5.STEP_DELAY_TOLERANCE_PCT, delay
        assert delay * 1e9 == pytest.approx(gen_channel_cat5.STEP_DELAY_NS, abs=2.0)

    def test_dc_resistance_and_capacitance_are_the_datasheet_extensions(self, tmp_path):
        """Below the fitted band the model extends with r_dc_per_m and
        c_per_m: the DC loop resistance with the far end shorted, and the
        input capacitance at 1 kHz with the far end open."""
        require_ngspice()
        length = gen_channel_cat5.LEN_STRETCH_M
        resistance = f"""* channel_cat5 DC loop resistance
{include(CHANNEL)}
Idc 0 in 1
Vshort out 0 0
Xch in out eth_tp_cat5 len_m={length}
.control
set num_threads=1
op
let m_rdc = v(in)/1
print m_rdc
quit
.endc
.end
"""
        capacitance = f"""* channel_cat5 open-end capacitance
{include(CHANNEL)}
Vac in 0 ac 1
Xch in out eth_tp_cat5 len_m={length}
.control
set num_threads=1
ac lin 1 1e3 1e3
let m_c = abs(im(i(Vac)))/(2*pi*1e3)
print m_c
quit
.endc
.end
"""
        measured, _, _ = run_deck(tmp_path, resistance)
        assert measured["rdc"] == pytest.approx(gen_channel_cat5.R_DC_PER_M_OHM * length, rel=1e-6)
        measured, _, _ = run_deck(tmp_path, capacitance)
        assert measured["c"] == pytest.approx(gen_channel_cat5.C_PER_M_F * length, rel=0.01)


# ---------------------------------------------------------------------------
# transformer
# ---------------------------------------------------------------------------

XFMR = "eth_xfmr_ct"


class TestTransformer:
    def test_rx_gain_is_symmetric_when_secondary_pins_are_swapped(self, tmp_path):
        require_ngspice()

        def rx_amplitude(secondary: str) -> float:
            text = f"""* Single-ended RX drive with the primary center tap at AC ground
{include(TRANSFORMER)}
Vsrc src 0 ac 1
Rsrc src line 100
Xrx p m 0 {secondary} {XFMR}
Rp p 0 49.9
Rm m 0 49.9
.control
ac lin 1 100meg 100meg
let m_rx = mag(v(p)-v(m))
print m_rx
quit
.endc
.end
"""
            measured, _, _ = run_deck(tmp_path, text)
            return measured["rx"]

        forward = rx_amplitude("line 0")
        reverse = rx_amplitude("0 line")
        assert forward > 0.1
        assert reverse == pytest.approx(forward, rel=1e-5)

    def test_open_circuit_inductances_and_turns_ratio(self, tmp_path):
        """Full primary ``lm + llk``, half winding ``lm/4 + llk/2``, and the
        secondary-to-primary voltage ratio with the secondary open."""
        require_ngspice()
        text = f"""* transformer_ct open circuit
{include(TRANSFORMER)}
Iac 0 p ac 1m
Vg m 0 0
X1 p m ct s t {XFMR}
.control
set num_threads=1
foreach f 1e4 1e5 1e7
  ac lin 1 $f $f
  let m_lpm = im(v(p)-v(m))/(2*pi*$f*1e-3)
  let m_ratio = mag(v(s)-v(t))/mag(v(p)-v(m))
  print m_lpm
  print m_ratio
end
quit
.endc
.end
"""
        _, found, _ = run_deck(tmp_path, text)
        lm, llk = gen_transformer.MAGNETIZING[1], gen_transformer.LEAKAGE[1]
        for name, value in found:
            if name == "lpm":
                assert value == pytest.approx(lm + llk, rel=2e-3)
            else:
                assert value == pytest.approx(gen_transformer.TURNS_RATIO[1], abs=2e-3)

        half = f"""* transformer_ct half winding
{include(TRANSFORMER)}
Iac 0 p ac 1m
Vg ct 0 0
X1 p m ct s t {XFMR}
.control
set num_threads=1
ac lin 1 1e5 1e5
let m_half = im(v(p)-v(ct))/(2*pi*1e5*1e-3)
print m_half
quit
.endc
.end
"""
        measurements, _, _ = run_deck(tmp_path, half)
        assert measurements["half"] == pytest.approx(lm / 4 + llk / 2, rel=2e-3)

    def test_winding_resistance_and_interwinding_capacitance(self, tmp_path):
        """``rw`` per winding at DC, and ``cw`` between the windings with
        each winding shorted to itself."""
        require_ngspice()
        text = f"""* transformer_ct resistance and capacitance
{include(TRANSFORMER)}
Idc 0 p 1
Idc2 0 s 1
Vg1 m 0 0
Vg3 t 0 0
X1 p m ct s t {XFMR}
X2 dp dp dp ds ds {XFMR}
Vac dp 0 ac 1
Vg2 ds 0 0
.control
set num_threads=1
op
let m_rp = v(p)/1
let m_rs = v(s)/1
print m_rp
print m_rs
ac lin 1 1e6 1e6
let m_c = abs(im(i(Vac)))/(2*pi*1e6)
print m_c
quit
.endc
.end
"""
        measurements, _, _ = run_deck(tmp_path, text)
        assert measurements["rp"] == pytest.approx(gen_transformer.WINDING_RESISTANCE[1], rel=1e-6)
        assert measurements["rs"] == pytest.approx(gen_transformer.WINDING_RESISTANCE[1], rel=1e-6)
        assert measurements["c"] == pytest.approx(gen_transformer.INTERWINDING[1], rel=0.01)

    @pytest.mark.parametrize("driven", ["primary", "secondary"])
    def test_loaded_corner_is_near_the_first_order_23_khz(self, tmp_path, driven):
        """The section 4.3 first-order estimate: an idealized matched 100 ohm
        source across one winding (in series, center tap open) and a 100 ohm
        load across the other, so lm sees 50 ohm and the pole sits near
        ``50 / (2 pi lm)`` = 22.7 kHz. Driven from the secondary it is the
        same model seen from the RX pair's line side."""
        require_ngspice()
        drive = "Vsp sp 0 ac 1\nVsm sm 0 0\nRsp sp {a} 50\nRsm sm {b} 50"
        if driven == "primary":
            drive = drive.format(a="wp", b="wm")
            load, output = "Rload ws wt 100", "mag(v(ws)-v(wt))"
        else:
            drive = drive.format(a="ws", b="wt")
            load, output = "Rload wp wm 100", "mag(v(wp)-v(wm))"
        text = f"""* transformer_ct loaded, driven from the {driven}
{include(TRANSFORMER)}
{drive}
X1 wp wm ct ws wt {XFMR}
{load}
.control
set num_threads=1
ac dec 200 100 10meg
wrdata loaded.dat {output}
quit
.endc
.end
"""
        run_deck(tmp_path, text)
        freqs, gains = load_wrdata(tmp_path / "loaded.dat")
        lm, rw = gen_transformer.MAGNETIZING[1], gen_transformer.WINDING_RESISTANCE[1]
        resistance = 100.0 + 2 * rw
        midband = first_order_gain(1e6, resistance, resistance, lm, tap=100.0 / resistance)
        assert midband - 0.01 < max(gains) <= 0.5
        corner = crossing(freqs, gains, midband / math.sqrt(2), 0.0)
        assert corner is not None
        estimate = 50.0 / (2 * math.pi * lm)
        assert corner == pytest.approx(estimate, rel=0.02), (corner, estimate)
        assert corner == pytest.approx(23e3, rel=0.05)
        # a first-order response: a decade above the corner it has recovered
        assert abs(gains[-1] - midband) < 0.01


# ---------------------------------------------------------------------------
# reference network and TX test load
# ---------------------------------------------------------------------------

class TestReferenceNetwork:
    @pytest.mark.parametrize("p_tol", [-0.01, 0.01])
    @pytest.mark.parametrize("m_tol", [-0.01, 0.01])
    def test_public_fixtures_apply_termination_corners(self, tmp_path, p_tol, m_tol):
        require_ngspice()
        offsets = f"r_p_tol={p_tol} r_m_tol={m_tol}"
        text = f"""* Section 4.2 back-termination endpoints
{include(NETWORK, TRANSFORMER)}
Xload lp lm 0 ls lt eth_tx_testload {offsets}
Xnet tp tm rp rm 0 ts tt rs rt eth_ref_network {offsets}
.control
op
let m_load_p = @r.xload.xterm.rterm_p[resistance]
let m_load_m = @r.xload.xterm.rterm_m[resistance]
let m_tx_p = @r.xnet.xtx_term.rterm_p[resistance]
let m_tx_m = @r.xnet.xtx_term.rterm_m[resistance]
let m_rx_p = @r.xnet.xrx_term.rterm_p[resistance]
let m_rx_m = @r.xnet.xrx_term.rterm_m[resistance]
print m_load_p m_load_m m_tx_p m_tx_m m_rx_p m_rx_m
quit
.endc
.end
"""
        measured, _, _ = run_deck(tmp_path, text)
        for pair in ("load", "tx", "rx"):
            assert measured[f"{pair}_p"] == pytest.approx(gen_ref_network.R_TERM_OHM * (1 + p_tol))
            assert measured[f"{pair}_m"] == pytest.approx(gen_ref_network.R_TERM_OHM * (1 + m_tol))

    def test_termination_resistors_and_bypass(self, tmp_path):
        """49.9 ohm from each pin to the center tap; 0.1 uF from the tap to
        the return, open at DC."""
        require_ngspice()
        head = f"""* eth_ct_termination
{include(NETWORK, TRANSFORMER)}
"""
        resistance = head + """Idc 0 p 1m
Idc2 0 m 1m
Vg ct 0 0
Xterm p m ct eth_ct_termination
.control
""" + "{}".format("set num_threads=1\nop\nlet m_rp = v(p)/1m\nlet m_rm = v(m)/1m\nprint m_rp\nprint m_rm\nquit") + """
.endc
.end
"""
        leak = head + """Vdc ct 0 1
Xterm p m ct eth_ct_termination
.control
set num_threads=1
op
let m_idc = abs(i(Vdc))
print m_idc
quit
.endc
.end
"""
        bypass = head + """Vac ct 0 ac 1
Xterm p m ct eth_ct_termination
.control
set num_threads=1
ac lin 1 1e5 1e5
let m_c = abs(im(i(Vac)))/(2*pi*1e5)
print m_c
quit
.endc
.end
"""
        measured, _, _ = run_deck(tmp_path, resistance)
        assert measured["rp"] == pytest.approx(gen_ref_network.R_TERM_OHM, rel=1e-6)
        assert measured["rm"] == pytest.approx(gen_ref_network.R_TERM_OHM, rel=1e-6)
        # the two back-terminations endpoint independently
        corner = resistance.replace(
            "eth_ct_termination\n", "eth_ct_termination r_p_tol=0.01 r_m_tol=-0.01\n")
        measured, _, _ = run_deck(tmp_path, corner)
        assert measured["rp"] == pytest.approx(gen_ref_network.R_TERM_OHM * 1.01, rel=1e-6)
        assert measured["rm"] == pytest.approx(gen_ref_network.R_TERM_OHM * 0.99, rel=1e-6)
        measured, _, _ = run_deck(tmp_path, leak)
        assert measured["idc"] < 1e-15
        measured, _, _ = run_deck(tmp_path, bypass)
        assert measured["c"] == pytest.approx(gen_ref_network.C_BYPASS_F, rel=0.005)

    def test_tx_testload_line_side_load_and_transfer(self, tmp_path):
        """A differential 100 ohm drive at the TX pins reaches the MDI through
        the transformer and both back terminations, with the separate 100 ohm
        line-side load loading it as the first-order model says, and without
        it the back termination alone loads the winding."""
        require_ngspice()
        rw = gen_transformer.WINDING_RESISTANCE[1]
        lm = gen_transformer.MAGNETIZING[1]
        back = 2 * gen_ref_network.R_TERM_OHM
        w = 2 * math.pi * 1e6

        def mdi_voltage(line_side: complex) -> float:
            """First-order |V(mdi)| per volt of differential open circuit: the
            back termination across the pins, the winding resistance in
            series with lm, and ``line_side`` (the secondary load and its
            winding resistance) reflected across the ideal core."""
            core = (1j * w * lm) * line_side / (1j * w * lm + line_side)
            pins = rw + core
            seen = back * pins / (back + pins)
            return abs(seen / (100.0 + seen)) * abs(core / pins)

        def deck(load: str) -> str:
            return f"""* eth_tx_testload, line_load={load}
{include(NETWORK, TRANSFORMER)}
Vsp sp 0 ac 0.5
Vsm sm 0 ac -0.5
Rsp sp txp 50
Rsm sm txm 50
Vavdd avdd 0 0
Xload txp txm avdd mdi_p mdi_m eth_tx_testload line_load={load}
Vg mdi_m 0 0
.control
set num_threads=1
ac lin 1 1e6 1e6
let m_mdi = mag(v(mdi_p))
let m_i = mag(@r.xload.rload[i])
print m_mdi
print m_i
quit
.endc
.end
"""

        loaded, _, _ = run_deck(tmp_path, deck("100"))
        # the separate load is a 100 ohm resistor across the MDI
        # (six printed digits put a 3e-5 floor on the ratio)
        assert loaded["mdi"] / loaded["i"] == pytest.approx(gen_ref_network.LINE_LOAD_OHM, rel=1e-4)
        assert loaded["mdi"] == pytest.approx(mdi_voltage(complex(rw + 100.0)), rel=0.03)
        open_circuit, _, _ = run_deck(tmp_path, deck("1e12"))
        assert open_circuit["mdi"] == pytest.approx(mdi_voltage(complex(1e12)), rel=0.03)
        assert open_circuit["mdi"] == pytest.approx(
            first_order_gain(1e6, 100.0 + 2 * rw, back + 2 * rw, lm), rel=0.02)

    def test_ref_network_rx_pair_corner_and_isolation(self, tmp_path):
        """A 100 ohm Thevenin source at the RX MDI, the RX pair's center tap
        bypassed: lm sees the 100 ohm source in parallel with the 99.8 ohm
        back termination, so the loaded corner sits near the same first-order
        estimate as the bare transformer, and nothing appears at the TX MDI."""
        require_ngspice()
        text = f"""* eth_ref_network
{include(NETWORK, TRANSFORMER)}
Vsrc src 0 ac 1
Rsrc src mdi_rx_p 100
Xnet txp txm rxp rxm avdd mdi_tx_p mdi_tx_m mdi_rx_p mdi_rx_m eth_ref_network
Vavdd avdd 0 0
Vg mdi_rx_m 0 0
.control
set num_threads=1
ac dec 200 100 10meg
wrdata loaded.dat mag(v(rxp)-v(rxm)) mag(v(mdi_tx_p)-v(mdi_tx_m))
quit
.endc
.end
"""
        run_deck(tmp_path, text)
        rw = gen_transformer.WINDING_RESISTANCE[1]
        lm = gen_transformer.MAGNETIZING[1]
        back = 2 * gen_ref_network.R_TERM_OHM
        freqs, gains = load_wrdata(tmp_path / "loaded.dat")
        _, tx = load_wrdata(tmp_path / "loaded.dat", column=2)
        r_source, r_load = 100.0 + rw, back + rw
        midband = first_order_gain(1e6, r_source, r_load, lm, tap=back / r_load)
        assert max(gains) == pytest.approx(midband, rel=0.01)
        corner = crossing(freqs, gains, midband / math.sqrt(2), 0.0)
        estimate = (r_source * r_load / (r_source + r_load)) / (2 * math.pi * lm)
        assert corner == pytest.approx(estimate, rel=0.02), (corner, estimate)
        assert corner == pytest.approx(23e3, rel=0.05)
        assert max(tx) < 1e-12


# ---------------------------------------------------------------------------
# Thevenin launch
# ---------------------------------------------------------------------------

class TestTheveninLaunch:
    @pytest.mark.parametrize(
        ("load_ohm", "expected"),
        [(100.0, 1.0), (200.0, 4.0 / 3.0), (1e12, 2.0)],
    )
    def test_delivers_the_programmed_amplitude_and_twice_it_open_circuit(self, tmp_path, load_ohm, expected):
        """Into 100 ohm the programmed loaded amplitude; open circuit twice
        it; in between, the divider a 100 ohm source impedance gives."""
        require_ngspice()
        text = f"""* eth_mdi_thevenin into {load_ohm} ohm
{include(LAUNCH)}
Vin in 0 ac 1
Xsrc p 0 in 0 eth_mdi_thevenin
Rload p 0 {load_ohm}
.control
set num_threads=1
ac lin 1 1e6 1e6
let m_loaded = mag(v(p))
let m_open = mag(v(p))*({load_ohm}+100)/{load_ohm}
print m_loaded
print m_open
quit
.endc
.end
"""
        measurements, _, _ = run_deck(tmp_path, text)
        assert measurements["loaded"] == pytest.approx(expected, rel=1e-6)
        assert measurements["open"] == pytest.approx(2.0, rel=1e-6)

    def test_a_corner_sweep_of_the_source_impedance(self, tmp_path):
        """The source impedance is a parameter, not a constant: 98 ohm into
        100 ohm still delivers the programmed amplitude."""
        require_ngspice()
        text = f"""* eth_mdi_thevenin, z_diff corner
{include(LAUNCH)}
Vin in 0 ac 1
Xsrc p 0 in 0 eth_mdi_thevenin z_diff=98
Rload p 0 100
.control
set num_threads=1
ac lin 1 1e6 1e6
let m_loaded = mag(v(p))
print m_loaded
quit
.endc
.end
"""
        measurements, _, _ = run_deck(tmp_path, text)
        assert measurements["loaded"] == pytest.approx(1.0, rel=1e-6)
