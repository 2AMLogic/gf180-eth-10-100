"""Deck edits and table helpers of the row 10 follow-up scripts (issue #155). No simulator."""

import json
import os
import subprocess
import sys
from importlib import import_module
from pathlib import Path

import pytest

SIM = Path(__file__).resolve().parents[1]
# Each CLI imports its sibling as "campaign". Scope that alias to loading
# these scripts so RX and TX tests can load their own campaigns in any order.
campaign = import_module("bias-gen.campaign")
with pytest.MonkeyPatch.context() as imports:
    imports.setitem(sys.modules, "campaign", campaign)
    eq_check = import_module("bias-gen.eq_check")
    recommit10_check = import_module("bias-gen.recommit10_check")
    row10_report = import_module("bias-gen.row10_report")


def bench(experiment: str, name: str) -> str:
    return (SIM / experiment / "testbench" / name).read_text()


def test_held_fragment_replaces_only_the_bandgap():
    text = bench("bias-gen-eq", eq_check.FRAGMENT)
    held = eq_check.held_fragment(text)
    assert "Vref vref 0 {vref_val}" in held and "bandgap_top\n" not in held
    assert held.replace("Vref vref 0 {vref_val}", eq_check.BANDGAP_LINE) == text
    with pytest.raises(SystemExit):
        eq_check.held_fragment(held)


def trace_rows():
    # One contiguous crossing at 0.5025 V, and opposite signs on either
    # side of five off-nominal samples between 1.000 and 1.030 V.
    return [f"{i / 200} {1 if 100 < i < 204 else -1} {i / 200} {0 if 200 < i < 206 else 1.2}"
            for i in range(401)]


def test_equilibrium_crossings_preserve_excluded_brackets():
    result = eq_check.sweep_evidence("\n".join(trace_rows()), 1.2)
    assert result["equilibria_v"] == pytest.approx([0.5025, 1.0175])
    assert result["equilibria_vref_nominal_v"] == pytest.approx([0.5025])
    assert result["vref_gap_brackets"] == [{"from_v": 1.0, "to_v": 1.03, "excluded_samples": 5}]


@pytest.mark.parametrize("row", ["0.5 nan 0.5 1.2", "0.5 1 0.5 inf", "0.51 1 0.5 1.2", "0.5 1 0.51 1.2", "0.5 1"])
def test_equilibrium_requires_finite_paired_vectors_on_the_full_grid(row):
    rows = trace_rows()
    rows[100] = row
    with pytest.raises(ValueError, match="finite wrdata vectors"):
        eq_check.sweep_evidence("\n".join(rows), 1.2)


def test_two_samples_cannot_establish_an_equilibrium():
    with pytest.raises(ValueError, match="401 sweep samples"):
        eq_check.sweep_evidence("0 -1 0 1.2\n2 1 2 1.2", 1.2)


def test_recommit_fragment_steps_every_bit_from_0_to_31_in_10baset():
    out = recommit10_check.fragment(bench("bias-gen-startup", recommit10_check.FRAGMENT))
    sources = [line for line in out.splitlines() if line.startswith("Vrt")]
    assert len(sources) == 5
    assert all(line.endswith("600.000001u 0 700u 0 700.000001u {vdd_val})") for line in sources)
    # mode10 stays high through the shortened transient
    assert "400.01u {vdd_val} 800u {vdd_val}" in out


def test_ranges_and_parked_bank_selection():
    assert row10_report.ranges([1, 2, 3, 7]) == "1-3, 7"
    m = {f"vgd10_{tag}_c0": -6.5 if tag == "100p" else -1.0 for tag in ("100p", "100n", "10p", "10n")}
    assert row10_report.vgd(m, "10", 0)["100p"] == -6.5


@pytest.mark.parametrize("check", [eq_check, recommit10_check])
@pytest.mark.parametrize(("field", "value"), [("id", "another-point"), ("deck_sha256", "another-deck"), ("timed_out", True)])
def test_followup_readers_require_the_receipt_of_the_completed_staged_unit(tmp_path, monkeypatch, check, field, value):
    monkeypatch.setattr(check, "BUILD", tmp_path)
    point = campaign.typ_point()
    uid = f"check_{point.corner_id}"
    stage = tmp_path / "stage"
    stage.mkdir()
    deck = stage / f"{uid}.spice"
    deck.write_text("\n".join([f".temp {point.temp_c!r}", f".param temp_c={point.temp_c!r}", f".param vdd_val={point.vdd!r}",
                               *(f'.lib "models" {section}' for section in point.corner.sections)]))
    digest = campaign.file_sha256(deck)
    meta = {"deck_sha256": digest, "point": point.as_dict(), "includes": {}, "vref_v": 1.2}
    tree = tmp_path / "out" / uid
    tree.mkdir(parents=True)
    scalars = {name: 1 for name in recommit10_check.SCALAR_NAMES + recommit10_check.EXTREMA}
    (tree / "scalars.txt").write_text("".join(f"m_{k} = {v}\n" for k, v in scalars.items()))
    (tree / "eq.txt").write_text("\n".join(trace_rows()))
    entry = {"id": uid, "deck_sha256": digest, "status": "pass", "exit_code": 0}
    receipt = {"result": entry.copy(), "key": {"deck_sha256": digest, "deck": deck.name, "includes": {}},
               "output_sha256": {p.name: campaign.file_sha256(p) for p in tree.iterdir()}}
    found = {"units": [entry], "environment": {"remote": {"worker_environment": {"pdk": {"stamp_sha256": "stamp"}}}}}
    (tree / "unit.json").write_text(json.dumps(receipt))
    assert check.read_unit(uid, meta, found, "stamp")
    receipt["result"][field] = value
    (tree / "unit.json").write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match="staged deck|timed out"):
        check.read_unit(uid, meta, found, "stamp")


RECORD = campaign.RECORDS / "20270101-033940-702f662.json"


@pytest.fixture(scope="module")
def archived_units():
    return json.loads(RECORD.read_text())["units"]


def test_archived_table_renders_without_a_host_pdk(tmp_path, archived_units):
    out = tmp_path / "points.md"
    subprocess.run([sys.executable, row10_report.__file__, RECORD, out], check=True,
                   env={**os.environ, "GF180_PDK_PATH": str(tmp_path / "absent")})
    table = out.read_text()
    assert "real 162 of 162 pass" in table and "ideal 162 of 162 pass" in table
    for point in campaign.points():
        pid = point.corner_id
        startup = archived_units[f"bias-gen-startup_{pid}"]
        code = archived_units[f"bias-tx-trim_{pid}"]["params"]["rtrim"]
        m = startup["measurements"]
        assert f"| {pid} | {code} | {1e3 * m['f100']:.4g} | {1e3 * m['f10']:.4g} |" in table


@pytest.mark.parametrize("change", [{"params": {"rtrim": 0}}, {"pdk_stamp": "different"}, {"reference_inputs": {}},
                                    {"point": campaign.points()[0].as_dict()}])
def test_an_unmatched_startup_never_supplies_current(archived_units, change):
    point = campaign.typ_point()
    name = f"bias-gen-startup_{point.corner_id}"
    units = {**archived_units, name: {**archived_units[name], **change}}
    values, issue = row10_report.held_reference(point.as_dict(), units, campaign.verified_references(units))
    assert values == ["18", "n/a", "n/a"] and issue


@pytest.mark.parametrize("damage", ["missing", "nan", "short", "unfinished"])
def test_partial_sweeps_keep_observed_negative_excursions(archived_units, monkeypatch, damage):
    point = campaign.typ_point()
    monkeypatch.setattr(campaign, "points", lambda: [point])
    units = {k: dict(v) for k, v in archived_units.items() if v["point"] == point.as_dict()}
    trim = units[f"tx-driver-trim_{point.corner_id}"]
    m = trim["measurements"] = dict(trim["measurements"])
    # Include an unrelated positive minimum and equality at the negative limit.
    m.update(vgd10_100n_c63=-6.19, vgd10_100n_c62=6.5, vgd10_100n_c61=-6.0)
    if damage == "missing":
        del m["vgd100_10n_c0"]
    elif damage == "nan":
        m["vgd100_10n_c0"] = float("nan")
    elif damage == "short":
        m["transient_end"] *= 0.5
    else:
        trim["unfinished"] = "transient stopped"
    table = row10_report.text({"record_id": "test", "units": units})
    assert "1 of 2 sweeps are verified" in table
    assert "| ideal | tt_27c_3.30v | incomplete or unverified | none | 63 | -6.1900 |" in table


def test_absent_archived_stamp_is_reported(archived_units, monkeypatch):
    point = campaign.typ_point()
    monkeypatch.setattr(campaign, "points", lambda: [point])
    units = {k: {key: value for key, value in v.items() if key != "expected_stamp"}
             for k, v in archived_units.items() if v["point"] == point.as_dict()}
    table = row10_report.text({"record_id": "legacy", "units": units})
    assert "missing archived expected PDK stamp" in table and "real 0 of 0 pass" in table
    assert "0 of 2 sweeps are verified" in table
