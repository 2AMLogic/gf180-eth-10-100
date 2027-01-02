"""The boost selects of every transient and terminal bench of the receive
front end are driven to the point's AVDD for a 1 and to ground for a 0
(issue #224), as the AC bench drives them. The selects are the gates of NMOS
switches, so a select held at 1 V is not the code it names.

The drive is read where the DUT takes it: each ``eth_rx_fe`` instance's ``b0``
and ``b1`` nets, by the netlist's port order, and the source on each net.
"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

SIM_DIR = Path(__file__).resolve().parents[1]
DUT = SIM_DIR.parent / "design" / "netlist" / "eth_rx_fe.spice"
IDEAL_DUT = SIM_DIR / "bias-gen" / "reference" / "eth_rx_fe_ideal.spice"
SUPPLIES = (2.97, 3.63)
CODES = {"00": (0, 0), "01": (0, 1), "10": (1, 0), "11": (1, 1)}
#: bench -> the DUT netlist it instantiates
TERMINAL = {"rx-fe-terminal": DUT, "bias-rx-term": DUT, "bias-rx-term-ideal": IDEAL_DUT}


def generator():
    spec = importlib.util.spec_from_file_location("gen_benches_rx_drive", SIM_DIR / "rx-front-end" / "gen_benches.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def bench(directory: Path) -> tuple[str, dict[str, str]]:
    """The fragment and the default parameters of one written bench."""
    doc = json.loads((directory / "tb.json").read_text())
    return (directory / doc["netlist"]).read_text(), doc["params"]


@pytest.fixture(scope="module")
def sequence_benches(tmp_path_factory) -> dict[str, tuple[str, dict[str, str]]]:
    """The two committed full decks' benches, and a replay as the campaign
    writes it (from any pin waveform: the drive does not depend on it)."""
    directory = tmp_path_factory.mktemp("replay") / "testbench"
    generator().write_replay(directory, [(0.0, 0.0), (1.0, 0.5), (2.0, -0.5)], 100, 1.0)
    return {**{name: bench(SIM_DIR / name / "testbench") for name in ("rx-fe-direct", "rx-fe-chan")}, "rx-fe-replay": bench(directory)}


def drives(text: str, dut: Path = DUT) -> dict[str, tuple[str, str]]:
    """``{instance: (b1 source value, b0 source value)}`` as written."""
    ports = re.search(r"^\.subckt eth_rx_fe (.*)$", dut.read_text(), re.M)[1].split()
    sources = {m[1]: m[2] for m in re.finditer(r"^V\S+ (\S+) 0 (\S+)$", text, re.M)}
    found = {}
    for line in re.findall(r"^Xd\S* .* eth_rx_fe$", text, re.M):
        name, *nets = line.split()[:-1]
        assert len(nets) == len(ports), name
        found[name] = tuple(sources[nets[ports.index(bit)]] for bit in ("b1", "b0"))
    return found


def volts(value: str, params: dict[str, str], vdd: float) -> float:
    """A source value with the harness's and the bench's parameters put in."""
    expression = value[1:-1] if value.startswith("{") else value
    return float(eval(expression, {"__builtins__": {}}, {"vdd_val": vdd, **{k: float(v) for k, v in params.items()}}))  # noqa: S307


@pytest.mark.parametrize("vdd", SUPPLIES)
@pytest.mark.parametrize("name", ("rx-fe-direct", "rx-fe-chan", "rx-fe-replay"))
def test_every_select_of_the_sequence_benches_is_at_a_rail(sequence_benches, name, vdd):
    text, params = sequence_benches[name]
    found = drives(text)
    assert set(found) == {"Xd00", "Xd01", "Xd10", "Xd11", "Xdx"}
    for code, bits in CODES.items():
        assert tuple(volts(v, params, vdd) for v in found[f"Xd{code}"]) == tuple(vdd * b for b in bits), code
        # The swapped-reference instance takes its code from two parameters.
        control = {**params, "sab_b1": str(bits[0]), "sab_b0": str(bits[1])}
        assert tuple(volts(v, control, vdd) for v in found["Xdx"]) == tuple(vdd * b for b in bits), f"control at {code}"


def test_the_control_instance_runs_the_code_it_is_compared_with(sequence_benches):
    defaults = {name: (params["sab_b1"], params["sab_b0"]) for name, (_, params) in sequence_benches.items()}
    assert defaults == {"rx-fe-direct": ("0", "0"), "rx-fe-chan": ("1", "1"), "rx-fe-replay": ("1", "1")}


@pytest.mark.parametrize("vdd", SUPPLIES)
@pytest.mark.parametrize("name", TERMINAL)
def test_every_terminal_code_is_at_the_rails(name, vdd):
    text, params = bench(SIM_DIR / name / "testbench")
    assert (params["code_b1"], params["code_b0"]) == ("1", "1")
    (drive,) = drives(text, TERMINAL[name]).values()
    for code, bits in CODES.items():
        chosen = {**params, "code_b1": str(bits[0]), "code_b0": str(bits[1])}
        assert tuple(volts(v, chosen, vdd) for v in drive) == tuple(vdd * b for b in bits), code


@pytest.mark.parametrize("vdd", SUPPLIES)
def test_the_ac_bench_drives_the_same_levels(vdd):
    found = drives(bench(SIM_DIR / "rx-fe-ac-grid" / "testbench")[0])
    assert {name: tuple(volts(v, {}, vdd) for v in pair) for name, pair in found.items()} == {
        f"Xd{code}": tuple(vdd * b for b in bits) for code, bits in CODES.items()}


@pytest.mark.simulator
@pytest.mark.parametrize("vdd", SUPPLIES)
def test_ngspice_resolves_the_written_sources_to_the_rails(sequence_benches, tmp_path, vdd):
    """The sources as written, alone in a deck: no PDK, one operating point."""
    if shutil.which("ngspice") is None:
        pytest.skip("ngspice is not on PATH")
    want, lines, params = {}, [], {}
    for name, (text, defaults) in (("replay", sequence_benches["rx-fe-replay"]),
                                   *((n, bench(SIM_DIR / n / "testbench")) for n in TERMINAL)):
        tag = name.replace("-", "_")
        found = drives(text, TERMINAL.get(name, DUT))
        params |= {k: defaults[k] for k in ("sab_b1", "sab_b0", "code_b1", "code_b0") if k in defaults}
        for instance, pair in found.items():
            bits = CODES.get(instance[2:], (1, 1)) if name == "replay" else (1, 1)
            for bit, value, level in zip(("b1", "b0"), pair, bits, strict=True):
                node = f"{tag}_{instance}_{bit}".lower()
                lines += [f"V{node} {node} 0 {value}", f"R{node} {node} 0 1k"]
                want[node] = vdd * level
    deck = tmp_path / "drive.spice"
    deck.write_text("\n".join(["* boost select drive", f".param vdd_val={vdd!r}", *(f".param {k}={v}" for k, v in params.items()), *lines,
                               ".control", "op", *(f"print v({node})" for node in want), "quit 0", ".endc", ".end"]) + "\n")
    done = subprocess.run(["ngspice", "-b", str(deck)], capture_output=True, text=True, check=False, timeout=60)
    got = {m[1]: float(m[2]) for m in re.finditer(r"^v\((\w+)\) = (\S+)$", done.stdout, re.M)}
    assert got == pytest.approx(want), done.stderr
