"""PR #152 review: the gate-drive probes and the edge attribution of issue #144."""

import importlib.util
import json
import re
from pathlib import Path

import pytest

SIM = Path(__file__).resolve().parents[1]


def load(name: str):
    spec = importlib.util.spec_from_file_location(f"txld_{name}", SIM / "tx-line-driver" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


campaign = load("campaign")
gen = load("gen_benches")


def selected(expr: str, code: int) -> str:
    """Evaluate the chain ``{code100} < N ? v(a) : (...)`` for ``code``."""
    for limit, node in re.findall(r"\{code100\} < (\d+) \? v\(([^()]*)\)", expr):
        if code < int(limit):
            return node
    return re.search(r"v\((xdut\.xb100[pn]5\.g)\)", expr)[1]


@pytest.mark.parametrize("pol", ["p", "n"])
def test_bank_probe_follows_a_set_bit_at_every_code(pol):
    expr = gen.active_bank_source(pol)
    assert selected(expr, 0) == f"xdut.vg{pol}100"
    for code in range(1, 64):
        assert selected(expr, code) == f"xdut.xb100{pol}{code.bit_length() - 1}.g"


@pytest.mark.parametrize("experiment", ["tx-driver-mlt3", "bias-tx-mlt3"])
def test_committed_mlt3_benches_probe_the_selected_bank(experiment):
    bench = SIM / experiment / "testbench"
    analyses = json.loads((bench / "tb.json").read_text())["analyses"]
    bank = [a for a in analyses if re.match(r"meas tran drv_(on|off)_[pn]_gb_", a)]
    assert len(bank) == 8 and all("v(drvgb" in a for a in bank)
    fragment = next(bench.glob("*.spice")).read_text()
    for pol in ("p", "n"):
        assert gen.active_bank_source(pol) in fragment


def edges_after(times):
    return [{"t": t * 1e-9, "duration": 4e-9} for t in times]


def test_every_edge_is_matched_even_when_late():
    on, off = campaign.switch_times(100.0)
    assert (len(on), len(off)) == (12, 11)
    ons, offs, unmatched = campaign.match_edges(edges_after([t + 5.3 for t in on] + [t + 1.0 for t in off]), 100.0)
    assert (len(ons), len(offs), unmatched) == (12, 11, [])


def test_missing_and_duplicate_edges_are_reported():
    on, off = campaign.switch_times(100.0)
    times = [t + 1.0 for t in on[1:] + off] + [off[0] + 2.0]
    ons, offs, unmatched = campaign.match_edges(edges_after(times), 100.0)
    assert (len(ons), len(offs)) == (11, 11)
    assert len(unmatched) == 2
    assert f"sink-on at {on[0]:g} ns" in unmatched


def test_every_fleet_edge_is_classified_in_stimulus_order():
    source = SIM / "tx-line-driver/records/20261228-084333-d2f2dca.json"
    units = json.loads(source.read_text())["units"]
    for bench in ("mlt3", "mlt3_real"):
        normal = campaign.sorted_units(units, bench)
        assert len(normal) == 45
        for uid, unit in normal:
            edges = unit["row12"]["edges"]
            assert len(edges) == 23, uid
            on, off, unmatched = campaign.match_edges(edges, campaign.STARTUP_NS[unit["bias"]])
            # The pattern leaves zero on its first transition, then alternates.
            assert (on, off, unmatched) == (edges[::2], edges[1::2], []), uid

    tables = [line for line in campaign.drive_lines(units) if line.startswith("|")]
    for columns in (13, 8):
        rows = [row for row in tables if row.count("|") == columns + 1]
        assert len(rows) == 92  # one header and one separator above 90 unit rows
        assert rows[0].startswith("| bench |")
        assert rows[1] == "|---" * columns + "|"
        assert all(row.startswith(("| mlt3 |", "| mlt3_real |")) for row in rows[2:])


@pytest.mark.parametrize("direction", ["on", "off"])
def test_code_zero_has_no_bank_lag_even_when_the_probe_copies_the_mode_gate(direction):
    times = {f"drv_{direction}_p_{node}_{level}": value for level in ("lo", "hi")
             for node, value in (("gp", 1e-9), ("g100", 2e-9), ("gb", 2e-9))}
    assert campaign.gate_path_cells(times, direction, 0) == ["1.00 / 1.00", "1.00 / 1.00", "n/a"]


@pytest.mark.parametrize("experiment,bench", [("tx-driver-trim", "trim"), ("bias-tx-trim", "trim_real")])
def test_a_bank_only_vgd_excursion_fails_row_26(experiment, bench, tmp_path):
    manifest = json.loads((SIM / experiment / "testbench" / "tb.json").read_text())
    values = {name: 0.0 for name in manifest["measure"]}
    for name, bounds in manifest["checks"].items():
        values[name] = bounds.get("min", bounds.get("max"))
    values["transient_end"] = 1.0
    inputs = {"measure": manifest["measure"], "checks": manifest["checks"], "stop_s": 33e-6}

    def grade(measurements):
        (tmp_path / campaign.SCALARS).write_text("".join(f"m_{k} = {v:.15g}\n" for k, v in measurements.items()))
        return campaign.grade_candidate({"bench": bench}, inputs, tmp_path)

    assert grade(values)["row26"] == {"passed": True, "failures": {}}
    # Only the per-code minimum over fixed and bank sinks passes the ceiling.
    graded = grade({**values, "vgd10_10n_c62": -6.003435})
    assert not graded["row26"]["passed"]
    assert list(graded["row26"]["failures"]) == ["vgd10_10n_c62"]
    assert list(graded["check_failures"]) == ["vgd10_10n_c62"]
    res = {**graded, "graded": True, "bench": bench, "point": {"corner": "ff", "temp_c": 125.0, "vdd": 3.63}}
    report = campaign.row26_lines({"unit": res})
    assert any(line.startswith("| unit | FAIL | vgd10_10n_c62 |") for line in report)
