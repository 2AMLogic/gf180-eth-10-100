"""The bias generator (issue #65): the committed netlist says what the design
intends, the benches are what their generator writes, and the campaign's own
arithmetic (decks, equilibrium count) is right. Hermetic: no PDK, no ngspice."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

SIM = Path(__file__).resolve().parents[1]
REPO = SIM.parent
NETLIST = REPO / "design/netlist/bias_gen.spice"

sys.path.insert(0, str(SIM))
sys.path.insert(0, str(REPO / "design"))
from harness import testbench  # noqa: E402


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gen_benches = load("bias_gen_benches", SIM / "bias-gen" / "gen_benches.py")
campaign = load("bias_campaign", SIM / "bias-gen" / "campaign.py")


def instances() -> dict[str, list[str]]:
    text = NETLIST.read_text().replace("\n+", " ")
    return {w[0]: w[1:] for w in (line.split() for line in text.splitlines()) if w and w[0][0] in "XV"}


def test_the_reference_sees_only_a_mos_gate():
    touching = {name: words for name, words in instances().items() if "vref" in words}
    assert list(touching) == ["XMNb"]
    assert touching["XMNb"][1] == "vref" and touching["XMNb"][4] == "nfet_03v3", "gate terminal only"


def test_the_current_is_set_by_an_on_chip_poly_resistor():
    r = instances()["XRREF"]
    assert set(r[:2]) == {"vfb", "vss"} and "ppolyf_u" in r


def test_the_outputs_are_unit_ratios_of_the_master():
    top = instances()
    units = {name: int(next(w for w in words if w.startswith("m="))[2:]) for name, words in top.items()
             if name.startswith(("XMPm", "XMPc"))}
    assert units["XMPm"] == units["XMPc"] == 1
    for name, ratio, port in (("100", 48, "iref100"), ("10", 120, "iref10"), ("rx", 1, "irx")):
        assert units[f"XMPm{name}"] == units[f"XMPc{name}"] == ratio
        assert top[f"XMPc{name}"][0] == port
        assert top[f"XMPm{name}"][1] == "pbias"


def test_the_netlist_is_the_generated_sheet(monkeypatch):
    gen = load("gen_bias_gen", REPO / "design" / "gen_bias_gen.py")
    assert (REPO / "design" / "bias_gen.sch").read_text() == gen.top_sheet()
    sheet = {f"X{n}" for n in re.findall(r"\{name=(\w+)\n", gen.top_sheet()) if n != "VPRB"}
    assert sheet == {n for n in instances() if n.startswith("X")}


def test_the_committed_benches_are_what_the_generator_writes(tmp_path):
    gen_benches.generate_all(tmp_path)
    written = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("testbench/*"))
    assert len(written) == 22
    for rel in written:
        committed = (SIM / rel).read_text()
        fresh = (tmp_path / rel).read_text()
        if rel.name == "tb.json":
            fresh = fresh.replace(str(tmp_path), str(SIM))
        assert fresh == committed, f"{rel} was edited by hand; re-run sim/bias-gen/gen_benches.py"


@pytest.mark.parametrize("bench", [*campaign.BIAS_BENCHES, "bias-tx-trim", "bias-rx-ac"])
def test_each_bench_loads_over_m81_with_the_real_generator(bench):
    tb = testbench.load(SIM / bench / "testbench")
    assert tb.corners == ("m81",) and "wnflag=1" in tb.options
    names = {p.name for p in tb.subckts}
    assert {"bias_gen.spice", "bandgap_top.inc.spice"} <= names


def test_the_grid_is_m81_and_every_unit_is_planned_once():
    plan = campaign.plan(None)
    assert len(campaign.points()) == 81
    assert len({uid for _, uid, *_ in plan}) == len(plan) == 81 * 4 + 81 * 2 + 10


def test_equilibria_counts_every_sign_change(tmp_path):
    f = tmp_path / "eq.txt"
    f.write_text(" 0.0 1.0\n 1.0 1.0\n 2.0 -1.0\n")
    assert campaign.equilibria(f) == [1.5]
    f.write_text(" 0.0 -1.0\n 1.0 1.0\n 2.0 -1.0\n")
    assert campaign.equilibria(f) == [0.5, 1.5]


def test_only_request_cuts_a_group_to_the_named_experiments(tmp_path):
    (tmp_path / "units.json").write_text(json.dumps({"bias-gen-op_tt": {"group": "bias", "experiment": "bias-gen-op"},
                                                     "bias-gen-dead_tt": {"group": "bias", "experiment": "bias-gen-dead"},
                                                     "bias-tx-trim_tt": {"group": "trim", "experiment": "bias-tx-trim"}}))
    (tmp_path / "bias.request.json").write_text(json.dumps({"backend": "batch", "options": {"max_workers": 8},
                                                            "decks": [{"id": "bias-gen-op_tt"}, {"id": "bias-gen-dead_tt"}]}))
    cut = json.loads(campaign.only_request("bias", ("bias-gen-op",), tmp_path).read_text())
    assert [d["id"] for d in cut["decks"]] == ["bias-gen-op_tt"] and cut["options"] == {"max_workers": 8}
    assert len(json.loads((tmp_path / "bias.request.json").read_text())["decks"]) == 2, "the staged request stays whole"
    for bad in (("bias-gen-op", "bias-gen-nope"), ("bias-gen-dead", "bias-tx-trim"), ("bias-tx-trim",)):
        with pytest.raises(SystemExit, match=f"no bias unit of {bad[-1]}"):
            campaign.only_request("bias", bad, tmp_path)
    for empty in ((), ("",), ("", ""), ("bias-gen-op", "")):
        with pytest.raises(SystemExit, match="none empty"):
            campaign.only_request("bias", empty, tmp_path)


@pytest.mark.parametrize("only", ["", ",", "bias-gen-dead,bias-tx-trim", "bias-gen-op,"])
def test_a_bad_selection_is_refused_before_anything_is_launched(tmp_path, monkeypatch, only):
    fake_stage(tmp_path, monkeypatch)
    monkeypatch.setattr(campaign.batch.subprocess, "run", lambda *a, **k: pytest.fail("submitted"))
    monkeypatch.setattr(sys, "argv", ["campaign.py", "submit", "bias", "--only", only])
    with pytest.raises(SystemExit):
        campaign.main()


def fake_stage(tmp_path, monkeypatch):
    """Two staged units of the bias group in a scratch checkout."""
    monkeypatch.setattr(campaign, "BUILD", tmp_path)
    monkeypatch.setattr(campaign, "REPO", tmp_path)
    (tmp_path / "stage").mkdir()
    (tmp_path / "dut.spice").write_text("* dut\n")
    (tmp_path / "stage" / "dut.spice").write_text("* dut\n")
    units, decks = {}, []
    for exp in ("bias-gen-op", "bias-gen-dead"):
        uid = f"{exp}_tt"
        deck = tmp_path / "stage" / f"{uid}.spice"
        deck.write_text(f"* {uid}\n")
        units[uid] = {"group": "bias", "experiment": exp, "point": {"corner": "tt"}, "params": {},
                      "deck_sha256": campaign.file_sha256(deck), "inputs": {"dut.spice": campaign.file_sha256(tmp_path / "dut.spice")},
                      "includes": {"dut.spice": campaign.file_sha256(tmp_path / "dut.spice")}}
        decks.append({"id": uid, "deck": f"stage/{uid}.spice"})
    (tmp_path / "units.json").write_text(json.dumps(units))
    (tmp_path / "bias.request.json").write_text(json.dumps({"decks": decks}))


def fake_fleet(cmd, **_):
    """What ``klt sim`` leaves for the decks of the request it is given."""
    request = Path(cmd[2])
    out, report = Path(cmd[cmd.index("-o") + 1]), Path(cmd[cmd.index("--report-out") + 1])
    units = []
    for deck in json.loads(request.read_text())["decks"]:
        tree = out / deck["id"]
        tree.mkdir(parents=True, exist_ok=True)
        (tree / "scalars.txt").write_text("m_i100_m100 = 2.4e-03\n")
        digest = campaign.file_sha256(request.parent / deck["deck"])
        unit = {"id": deck["id"], "status": "pass", "exit_code": 0, "deck_sha256": digest}  # no stream digest, as klt may report
        (tree / "unit.json").write_text(json.dumps({"key": {"deck": f"{deck['id']}.spice", "deck_sha256": digest,
                                                            "includes": {"dut.spice": campaign.file_sha256(request.parent / "stage" / "dut.spice")}},
                                                    "output_sha256": {"scalars.txt": campaign.file_sha256(tree / "scalars.txt")},
                                                    "result": unit}))
        units.append(unit)
    report.write_text(json.dumps({"units": units}))
    return campaign.batch.subprocess.CompletedProcess(cmd, 0, "")


def measured() -> list[str]:
    return [uid for uid, u in campaign.load_units().items() if u["measurements"]]


def test_a_second_selection_does_not_collect_the_first_ones_outputs(tmp_path, monkeypatch):
    fake_stage(tmp_path, monkeypatch)
    monkeypatch.setattr(campaign.batch.subprocess, "run", fake_fleet)
    campaign.submit("bias", False, ("bias-gen-op",))
    assert measured() == ["bias-gen-op_tt"]
    with pytest.raises(SystemExit, match="refusing --resume"):
        campaign.submit("bias", True, ("bias-gen-dead",))
    campaign.submit("bias", False, ("bias-gen-dead",))
    assert measured() == ["bias-gen-dead_tt"]


def test_overlapping_launches_keep_their_own_outputs(tmp_path, monkeypatch):
    """The first launch starts first and finishes last: the latest one is still what is read."""
    fake_stage(tmp_path, monkeypatch)

    def overlapped(cmd, **kw):
        monkeypatch.setattr(campaign.batch.subprocess, "run", fake_fleet)
        campaign.submit("bias", False, ("bias-gen-dead",))
        return fake_fleet(cmd, **kw)

    monkeypatch.setattr(campaign.batch.subprocess, "run", overlapped)
    campaign.submit("bias", False, ("bias-gen-op",))
    assert measured() == ["bias-gen-dead_tt"]


def test_a_report_naming_an_unselected_unit_is_not_read(tmp_path, monkeypatch):
    fake_stage(tmp_path, monkeypatch)
    monkeypatch.setattr(campaign.batch.subprocess, "run", fake_fleet)
    campaign.submit("bias", False, ("bias-gen-op",))
    path = run_dir(tmp_path) / "report.json"
    report = json.loads(path.read_text())
    report["units"].append({"id": "bias-gen-dead_tt"})
    path.write_text(json.dumps(report))
    assert measured() == []


def test_a_resume_reads_and_writes_the_launch_it_resumes(tmp_path, monkeypatch):
    fake_stage(tmp_path, monkeypatch)
    monkeypatch.setattr(campaign.batch.subprocess, "run", fake_fleet)
    campaign.submit("bias", False, ("bias-gen-op",))
    first = run_dir(tmp_path)
    campaign.submit("bias", True, ("bias-gen-op",))
    assert run_dir(tmp_path) == first and measured() == ["bias-gen-op_tt"]


@pytest.mark.parametrize("code", (0, 4))
def test_submit_passes_its_job_flags_appends_the_transcript_and_names_the_run(tmp_path, monkeypatch, capsys, code):
    """A refused launch leaves no report; the line and the exit code still come back."""
    fake_stage(tmp_path, monkeypatch)
    commands = []

    def run(cmd, **kwargs):
        commands.append(cmd)
        kwargs["stderr"].write(f"launch {len(commands)}\n")
        return campaign.batch.subprocess.CompletedProcess(cmd, code, "out")

    monkeypatch.setattr(campaign.batch.subprocess, "run", run)
    assert campaign.submit("bias", False, ("bias-gen-op",)) == code
    folder = run_dir(tmp_path)
    assert capsys.readouterr().out == f"klt sim bias (bias-gen-op) exit {code}; {folder}\n"
    assert campaign.submit("bias", True, ("bias-gen-op",)) == code
    flags = ["--backend", "batch", "--wait-for-capacity", "600", "--max-units-per-job", "54", "--max-concurrent-jobs", "6"]
    assert commands[0][3:11] == commands[1][3:11] == flags
    assert "--resume" not in commands[0] and "--resume" in commands[1]
    assert (folder / "transcript.log").read_text() == "launch 1\nlaunch 2\n"
    assert (folder / "stdout.json").read_text() == "out"


def test_a_netlist_swapped_in_the_stage_is_not_accepted_under_the_checkouts_hash(tmp_path, monkeypatch):
    fake_stage(tmp_path, monkeypatch)
    (tmp_path / "stage" / "dut.spice").write_text("* a different dut\n")
    monkeypatch.setattr(campaign.batch.subprocess, "run", fake_fleet)
    campaign.submit("bias", False, ("bias-gen-op",))
    assert measured() == []


def run_dir(tmp_path) -> Path:
    return tmp_path / json.loads((tmp_path / "launch-bias.json").read_text())["run"]


@pytest.mark.parametrize("change", ["stage/bias-gen-op_tt.spice", "stage/dut.spice", "dut.spice",
                                    "RUN/out/bias-gen-op_tt/scalars.txt", "RUN/out/bias-gen-op_tt/unit.json"])
def test_a_unit_that_no_longer_matches_what_was_submitted_is_not_read(tmp_path, monkeypatch, change):
    fake_stage(tmp_path, monkeypatch)
    monkeypatch.setattr(campaign.batch.subprocess, "run", fake_fleet)
    campaign.submit("bias", False, ("bias-gen-op",))
    assert measured() == ["bias-gen-op_tt"]
    (tmp_path / change.replace("RUN", run_dir(tmp_path).name)).write_text("m_i100_m100 = 9.0e-03\n")
    assert measured() == []


def test_the_request_does_not_ask_for_a_fleet_runner_option_the_image_predates():
    """Each deck pins its own num_threads; ``threads_per_worker`` is refused before launch."""
    models = {"pdk": "gf180mcuD", "pdk_expect": {"stamp_sha256": "abc"}}
    request = campaign.group_request("bias", [{"id": "u"}], models)
    assert request["decks"] == [{"id": "u"}] and request["options"] == {"timeout_s": 380, "max_workers": 8, "require_pdk_match": True}
    assert request["models"] == models
    assert "threads_per_worker" not in request["options"]


def test_the_resistor_seen_by_the_loop_is_the_output_ratio_over_its_current():
    assert campaign.output_ratio("iref100") == 48 and campaign.output_ratio("iref10") == 120
    m = {"i100_m100": 2.4e-3, "vfb_m100": 1.2, "i10_m10": 0.0}
    assert campaign.rref_ohm(m, "100") == pytest.approx(24e3)
    assert campaign.rref_ohm(m, "10") is None, "an output that is off shows no resistor"
    assert campaign.rref_ohm({"i10_m10": 6e-3, "vfb_m10": 1.2}, "10") == pytest.approx(24e3)


def test_the_sheet_resistance_is_read_from_the_named_library_section(tmp_path, monkeypatch):
    lib = tmp_path / "sm.ngspice"
    lib.write_text(".lib res_typical\n.param rsh_ppolyf_u=350\n.endl res_typical\n"
                   ".lib res_ss\n.param rsh_ppolyf_u=420\n.endl res_ss\n.lib res_ff\n.param rsh_ppolyf_u=280\n.endl res_ff\n")

    class FakePdk:
        model_lib = lib

    monkeypatch.setattr(campaign.pdk_mod, "find_pdk", lambda *_: FakePdk())
    assert [campaign.sheet_resistance(s) for s in ("res_ff", "res_typical", "res_ss")] == [280.0, 350.0, 420.0]
    assert campaign.sheet_resistance("mimcap_ff") is None


def op_unit(corner, i100, vfb=1.2, vref=1.2, temp=27.0, vdd=3.3):
    m = {"i100_m100": i100, "vfb_m100": vfb, "vref_m100": vref, "dcg_m100": 67.0,
         "i10_m10": 2.5 * i100, "vfb_m10": vfb, "vref_m10": vref, "dcg_m10": 67.0, "irx_m100": i100 / 48}
    return {"group": "bias", "experiment": "bias-gen-op", "point": {"corner": corner, "corner_id": f"{corner}_x", "temp_c": temp, "vdd": vdd},
            "measurements": m, "status": "pass"}


def test_partial_and_failed_points_are_marked_and_attribute_nothing(monkeypatch):
    monkeypatch.setattr(campaign, "library_matches", lambda _: False)
    cold = op_unit("ss", 1.986e-3, temp=-40.0, vdd=2.97)
    text = "\n".join(campaign.resistor_lines([cold]))
    assert "| ss | n/a | n/a |" in text, "no value is labelled 27 C / 3.30 V that was not measured there"
    assert "No attribution of the row 10 misses is drawn" in text and "not a ladder sizing" not in text
    assert "`rsh_ppolyf_u` n/a / n/a / n/a" in text and "matches the worker stamp" in text
    only100 = {**cold, "measurements": {k: v for k, v in cold["measurements"].items() if k.endswith("_m100")}}
    assert "iref10 not compared" in "\n".join(campaign.resistor_lines([only100]))
    dead = op_unit("ss", 0.0)
    assert "no ratio" in "\n".join(campaign.resistor_lines([dead]))
    units = {f"u{n}": {**u, "params": {}} for n, u in enumerate((only100, dead))}
    git = {"commit": "0" * 40, "dirty": False, "branch": "b"}
    assert "Output currents" in campaign.record_text("id", units, [], {}, git, None)


def test_the_worker_stamp_is_read_from_one_job_or_from_every_shard():
    env = lambda stamp: {"worker_environment": {"pdk": {"stamp_sha256": stamp}}}
    report = lambda remote: {"environment": {"remote": remote}}
    split = lambda *stamps: report({"shards": [{"remote": env(s)} for s in stamps]})
    assert campaign.worker_pdk(report(env("a"))) == campaign.worker_pdk(split("a", "a")) == {"stamp_sha256": "a"}
    assert campaign.worker_pdk(split("a", "b")) is campaign.worker_pdk(split("a", None)) is campaign.worker_pdk({}) is None


def test_the_library_is_quoted_only_when_it_matches_the_workers_stamp(monkeypatch):
    monkeypatch.setattr(campaign.pdk_mod, "find_pdk", lambda *_: None)
    monkeypatch.setattr(campaign.batch, "request_models", lambda _: {"pdk_expect": {"stamp_sha256": "host"}})
    assert campaign.library_matches([{"status": "pass", "pdk_stamp": "host"}, {"status": "local"}])
    assert not campaign.library_matches([{"status": "pass", "pdk_stamp": "other"}])
    assert not campaign.library_matches([{"status": "pass", "pdk_stamp": None}])


CURRENTS = {"tt": 2.4e-3, "fs": 2.42e-3, "sf": 2.4e-3, "ff": 3.0e-3, "ss": 2.0e-3, "res_ff": 3.0e-3, "res_ss": 2.0e-3}


def full_grid(vfb=lambda i: 1.2) -> list[dict]:
    return [op_unit(c, i, vfb=vfb(i), vref=vfb(i), temp=t, vdd=v) for c, i in CURRENTS.items()
            for t in (-40.0, 27.0, 125.0) for v in (2.97, 3.3, 3.63)]


def test_the_row_10_diagnosis_needs_the_resistor_to_carry_the_spread_in_both_modes():
    full = full_grid()
    assert "not a ladder sizing" in campaign.attribution(full)
    reference = campaign.attribution(full_grid(vfb=lambda i: i * 24e3 / 48))  # RREF 24 kohm everywhere
    assert "reference voltage moves" in reference and "not a ladder sizing" not in reference
    no_ff_ss = [u for u in full if u["point"]["corner"] not in ("ff", "ss")]
    only100 = [{**u, "measurements": {k: v for k, v in u["measurements"].items() if k.endswith("_m100")}} for u in full]
    for partial in (no_ff_ss, only100, full[:-1]):
        assert "not all complete" in campaign.attribution(partial)


@pytest.mark.parametrize("with_op, said", [(True, "1 of 1 graded points"), (False, "0 of 0 graded points")])
def test_a_dead_start_without_an_operating_point_is_ungraded(monkeypatch, with_op, said):
    monkeypatch.setattr(campaign, "library_matches", lambda _: False)
    op = {**op_unit("tt", 2.4e-3), "params": {}}
    dead = {**op, "experiment": "bias-gen-dead", "measurements": {"f100": 2.4e-3}}
    units = {"d": dead, **({"o": op} if with_op else {})}
    text = campaign.record_text("id", units, [], {}, {"commit": "0" * 40, "dirty": False, "branch": "b"}, None)
    assert said in text and "Not: " not in text
    assert ("no operating-point reference): 1 of 1" in text) is not with_op


def test_the_record_attributes_the_current_spread_to_the_resistor_sections(monkeypatch):
    monkeypatch.setattr(campaign, "library_matches", lambda _: True)
    monkeypatch.setattr(campaign, "sheet_resistance", lambda s: {"res_ff": 280.0, "res_typical": 350.0, "res_ss": 420.0}.get(s))

    class FakePdk:
        model_lib = Path("sm141064.ngspice")

    monkeypatch.setattr(campaign.pdk_mod, "find_pdk", lambda *_: FakePdk())
    units = [op_unit("tt", 2.4e-3), op_unit("fs", 2.4e-3 * 1.01), op_unit("ff", 3.0e-3), op_unit("ss", 2.0e-3),
             op_unit("res_ff", 3.0e-3), op_unit("res_ss", 2.0e-3)]
    text = "\n".join(campaign.resistor_lines(units))
    assert "| tt | 2.4 | 6 | 24 / 24 | 24 / 24 | 0 | 67 |" in text
    assert "| ff | 3 | 7.5 | 19.2 / 19.2 | 19.2 / 19.2 |" in text
    assert "MOS alone (tt, fs, sf): 2 points, 1.01x; resistor alone (res_ff, tt, res_ss): 3 points, 1.5x; both (ff, tt, ss): 3 points, 1.5x" in text
    assert "RREF at 27 C / 3.30 V reads 19.2 / 24 / 28.8 kohm at ff / tt / ss and 19.2 / 28.8 kohm at res_ff / res_ss" in text
    assert "`i100` spans 2 mA (res_ss_x) to 3 mA (res_ff_x) over 6 points: 1.5x." in text
    assert "`rsh_ppolyf_u` 280 / 350 / 420 ohm/sq" in text
    assert campaign.resistor_lines([{"measurements": {}, "point": {"corner": "tt"}}]) == []


def test_real_tx_readiness_shifts_stimuli_and_samples_but_not_code_period():
    tb = testbench.load(SIM / "bias-tx-trim" / "testbench")
    fragment = tb.netlist.read_text()
    assert "Ven en 0 PWL(0 0 5200n 0 5201n" in fragment
    assert "Vmode mode10 0 PWL(0 0 18100n 0 18101n" in fragment
    assert "time-5200n)/200n" in fragment and "time-20200n)/200n" in fragment
    assert "meas tran c100_63_pos FIND v(mdi) AT=17950n" in tb.analyses
    assert "meas tran c10_63_pos FIND v(mdi) AT=32950n" in tb.analyses
    assert "meas tran ready100_min MIN i(vi100) FROM=4700n TO=5199n" in tb.analyses
    assert "meas tran ready10_min MIN i(vi10) FROM=19700n TO=20199n" in tb.analyses
    assert tb.checks["ready10_min_error"]["max"] == 0.01
    manchester = testbench.load(SIM / "bias-tx-10baset" / "testbench")
    assert any("meas tran pdp_iref FIND v(iref10)" in x for x in manchester.analyses)
    assert not any("xmnsr100.m0[id]" in x for x in manchester.analyses)
