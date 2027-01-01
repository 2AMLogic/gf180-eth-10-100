"""The committed route records of ``eth_10_100_top`` (#208 and #213) carry what
``flow/README.md`` claims for it.

Hermetic (standard library only): every number the README states for the first
route is read back from the committed JSON reports under ``flow/records/`` --
the three power gates (``power.pdn`` and a tapcell master in the P&R response;
both ``status`` and ``power_connectivity.status`` a ``match`` in the LVS
report; one island per supply and zero ``missing_tie`` with both tie checks
run in the ERC report), zero unrouted nets, a clean DRC, and the same artifact
hashes tying the reports to one netlist, one DEF, one GDS and one SPEF. The
first route's slow-corner misses remain asserted alongside the repaired
route's closure checks.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest

FLOW = Path(__file__).resolve().parents[1]
RECORDS = FLOW / "records"
#: Keep both records. The first route and the repaired one use different RTL.
STEM = "20270101-143346-e68bc63"
REPAIRED = RECORDS / "20270101-193453-5e8d6c9"
#: the pre-route record of the same netlist, which the route record compares with.
PRE_ROUTE_STEM = "20261229-234402-917a63f"


def record(kind: str) -> Path:
    return RECORDS / f"{STEM}-{kind}.json"


def load(kind: str) -> dict:
    return json.loads(record(kind).read_text())


def repaired(kind: str) -> dict:
    return json.loads((REPAIRED / f"{kind}.json").read_text())


@pytest.fixture(params=[load, repaired], ids=["first", "repaired"])
def physical_report(request):
    return request.param


@pytest.fixture(scope="module")
def route() -> dict:
    return load("route")


def test_the_record_names_the_committed_requests():
    """The route consumed the netlist of the record's own synthesis, its clocks
    and seed are the committed route request's, and the README cites the record
    by name."""
    synthesis, route = load("synthesis"), load("route")
    assert synthesis["status"] == "ok" and synthesis["instance_count"] == 12162
    netlist_sha = synthesis["netlist_sha256"]
    assert route["provenance"]["input"] == {"content_hash": f"sha256:{netlist_sha}", "role": "netlist"}
    request = json.loads((FLOW / "request-par.json").read_text())
    assert route["seed"] == request["seed"] and route["hdl_toplevel"] == request["hdl_toplevel"]
    assert [c["port"] for c in route["clock_roots"]] == [c["port"] for c in request["constraints"]["clocks"]]
    readme = (FLOW / "README.md").read_text()
    assert f"records/{STEM}-route.md" in readme


def test_the_record_is_dated_after_the_synthesis_it_builds_on():
    """A stem is a UTC timestamp, so records sort in the order they were made:
    a route cannot predate another record's synthesis of the same netlist."""
    netlist_sha = load("synthesis")["netlist_sha256"]
    earlier = [
        path.name
        for path in RECORDS.glob("*-synthesis.json")
        if not path.name.startswith(STEM) and json.loads(path.read_text()).get("netlist_sha256") == netlist_sha
    ]
    assert earlier, "the pre-route synthesis record of this netlist"
    assert all(name < STEM for name in earlier), earlier


def test_gate_1_the_response_reports_a_pdn_and_names_the_tapcell(route):
    assert route["stage_reached"] == "route" and route["status"] in ("ok", "ok_partial")
    power = route["power"]
    assert power["pdn"] is True and power["global_connect"] is True
    assert power["tapcell_master"] == "gf180mcu_fd_sc_mcu9t5v0__filltie"
    assert power["endcap_master"] == "gf180mcu_fd_sc_mcu9t5v0__endcap"
    assert power["power_net"] == "VDD" and power["ground_net"] == "VSS"
    assert [s["layer"] for s in power["straps"]] == ["Metal1", "Metal4", "Metal5"]
    placed = power["placed"]
    assert placed["tapcells"] > 0 and placed["endcaps"] > 0 and placed["fillers"] > 0
    assert power["unconnected_supplies"]["count"] == 0 and power["crossed_supplies"]["count"] == 0


def test_the_route_is_complete_and_explicitly_so(route):
    completeness = route["congestion"]["completeness"]
    assert completeness["unrouted_net_count"] == 0, "the README's zero-unrouted claim"
    assert completeness["partially_routed_net_count"] == 0
    assert completeness["signal_net_count"] > 0
    assert completeness["pin_connectivity"]["status"] == "checked"
    assert completeness["pin_connectivity"]["open_nets"] == []
    assert route["route_drc_violation_count"] == 0
    assert route["antenna_violation_count"] == 0
    assert route["congestion"]["detailed_route"]["converged"] is True
    assert route["congestion"]["global_route"]["total_overflow"] == 0
    assert route["timing_coverage"]["unclocked_registers"] == 0


def test_the_four_clocks_reached_route_asynchronous(route):
    ports = {root["port"]: root for root in route["clock_roots"]}
    assert {p: ports[p]["period_ns"] for p in ports} == {"ref_clk": 20, "line_clk": 8, "ten_clk": 10, "mdc": 50}
    assert all(ports[p]["clocked_registers"] > 0 for p in ports)
    request = json.loads((FLOW / "request-par.json").read_text())
    assert request["constraints"]["clock_groups"] == [[p] for p in ("ref_clk", "line_clk", "ten_clk", "mdc")]
    assert route["clock_mode"] == "propagated"


def test_gate_2_lvs_matches_on_signal_and_power(physical_report):
    lvs = physical_report("lvs")
    assert lvs["status"] == "match" and lvs["error_count"] == 0
    power = lvs["power_connectivity"]
    assert power["status"] == "match", power["reason"]
    assert power["power_pins"] == ["VDD", "VSS"] and power["instance_count"] > 0
    assert power["expected_nets"] == {"VDD": "VDD", "VSS": "VSS"}
    assert power["unchecked_expected_pins"] == [] and power["finding_count"] == 0
    assert lvs["reference_conversion"]["form"] == "gate-level-verilog"
    assert lvs["reference_conversion"]["library"] == "gf180mcu_fd_sc_mcu9t5v0"
    assert lvs["reference_conversion"]["pdk"] == "gf180mcuD"
    assert all(m["severity"] == "warning" for m in lvs["mismatches"])


def test_gate_3_erc_reports_one_island_per_supply_and_no_missing_tie(physical_report):
    erc = physical_report("erc")
    assert erc["erc_status"] == "clean" and erc["erc_finding_count"] == 0
    assert not any(f["rule"] == "erc.missing_tie" for f in erc["erc_findings"])
    nets = {n["name"]: n for n in erc["nets"]}
    assert set(nets) == {"VDD", "VSS"}
    for name, net in nets.items():
        assert net["matched_islands"] == 1 and net["expected_islands"] == 1, name
    checked = erc["erc_coverage"]["checked"]
    for evidence in ('erc.missing_tie:["nwell_tap"]', 'erc.missing_tie:["substrate_tap"]',
                     'erc.net_connectivity:["VDD"]', 'erc.net_connectivity:["VSS"]'):
        assert evidence in checked, evidence
    assert erc["erc_coverage"]["missing_tie_checked"] is True
    assert erc["erc_coverage"]["nothing_checked"] is False


def test_the_committed_erc_spec_is_the_one_the_erc_report_read():
    spec = json.loads((FLOW / "erc-supply-spec.json").read_text())
    supplies = {n["name"]: n for n in spec["nets"] if n.get("kind") == "supply"}
    assert set(supplies) == {"VDD", "VSS"}
    layers = {entry["name"] for entry in spec["stackup"]}
    assert {"Metal1", "Metal4", "Metal5"} <= layers, "every strap layer is in the stackup"
    ties = {t["name"]: t["net"] for t in spec["ties"]}
    assert ties == {"nwell_tap": "VDD", "substrate_tap": "VSS"}
    assert erc_report()["spec"] == "erc-supply-spec.json"


def erc_report() -> dict:
    return load("erc")


def test_drc_is_clean_on_the_same_gds(physical_report):
    drc = physical_report("drc")
    assert drc["status"] == "clean" and drc["violation_count"] == 0
    assert len(drc["coverage"]["rules_checked"]) > 0 and drc["coverage"]["unchecked_rules"] == []
    assert drc["deck"] == "gf180mcu" and drc["top"] == "eth_10_100_top"


def test_every_report_is_tied_to_the_same_artifacts(route):
    """One netlist, one DEF, one GDS, one as-built netlist and one SPEF across
    the route, LVS, DRC, ERC and the four STA reports -- by each report's own
    hash of its input."""
    gds = load("lvs")["environment"]["layout_sha256"]
    as_built = load("lvs")["environment"]["reference_sha256"]
    assert load("drc")["provenance"]["input"]["content_hash"] == f"sha256:{gds}"
    assert load("erc")["provenance"]["input"]["content_hash"] == f"sha256:{gds}"
    spef = {load(f"sta-postroute-{c}")["spef_content_hash"] for c in ("ref-clk", "line-clk", "ten-clk", "mdc")}
    assert len(spef) == 1, "one SPEF for the four STA reports"
    def_sha = {load(f"sta-postroute-{c}")["provenance"]["input"]["content_hash"] for c in ("ref-clk", "line-clk", "ten-clk", "mdc")}
    assert len(def_sha) == 1, "one DEF for the four STA reports"
    manifest = json.loads(record("route-artifacts").read_text())
    by_digest = {entry["sha256"]: entry for entry in manifest["entries"]}
    for digest in (gds, as_built, def_sha.pop().removeprefix("sha256:"), spef.pop().removeprefix("sha256:")):
        assert digest in by_digest, digest
    for entry in manifest["entries"]:
        assert entry["name"].startswith(f"route-{STEM}/")
        assert entry["uri"].startswith("artifact:evidence/") and entry["size"] > 0


def test_the_openrcx_response_ties_the_spef_to_the_routed_def():
    """The extraction read the DEF the STA reports read, over every net they
    annotate. Its SPEF hashes are not the STA's: the response is a
    re-extraction, and the SPEF's ``*DATE`` line changes on every run."""
    rcx, sta = load("openrcx"), load("sta-postroute-ref-clk")
    assert rcx["engine"] == "openrcx"
    assert rcx["def"]["sha256"] == sta["provenance"]["input"]["content_hash"]
    assert rcx["engine_version"] == sta["engine_version"]
    assert rcx["corners"]["max"]["net_count"] == sta["spef_annotation"]["design_nets_total"]


@pytest.mark.parametrize("clock", ["ref-clk", "line-clk", "ten-clk", "mdc"])
def test_the_pre_route_comparison_is_what_the_two_reports_say(clock):
    """The record's pre -> post table and its worst-path table, for each clock,
    read back from the pre-route and post-route STA reports."""
    pre = json.loads((RECORDS / f"{PRE_ROUTE_STEM}-sta-{clock}.json").read_text())
    post = load(f"sta-postroute-{clock}")
    assert pre["provenance"]["input"]["content_hash"] == f"sha256:{load('synthesis')['netlist_sha256']}"
    assert pre["provenance"]["deck"]["content_hash"] == post["provenance"]["deck"]["content_hash"]

    def signed(value: float) -> str:
        return f"{value:+.3f}".replace("-", "\N{MINUS SIGN}")

    text = (RECORDS / f"{STEM}-route.md").read_text()
    name = clock.replace("-", "_")
    assert (
        f"| `{name}` | {signed(pre['worst_slack_ns'])} → {signed(post['worst_slack_ns'])}"
        f" | {pre['setup_violation_count']} → {post['setup_violation_count']}"
        f" | {signed(pre['worst_hold_slack_ns'])} → {signed(post['worst_hold_slack_ns'])}"
        f" | {pre['hold_violation_count']} → {post['hold_violation_count']} |"
    ) in text
    if clock == "mdc":
        return  # meets both ways; the record names no path for it
    (row,) = [line for line in text.splitlines() if line.startswith(f"| `{name}` |") and "/D`" in line]
    for cell, report in zip(row.split("|")[2:4], (pre, post)):
        path = report["worst_setup_path"]
        start, end = cell.split("→")
        assert f"`{path['startpoint']}`" in start, row
        assert f"{path['endpoint'].rsplit('/', 2)[-2]}/D`" in end, row


@pytest.mark.parametrize("clock, period", [("ref-clk", 20.0), ("line-clk", 8.0), ("ten-clk", 10.0), ("mdc", 50.0)])
def test_postroute_sta_is_the_routed_def_annotated_with_the_spef(clock, period):
    sta = load(f"sta-postroute-{clock}")
    assert sta["status"] == "ok" and sta["geometry_source"] == "routed"
    assert sta["clock_mode"] == "propagated" and sta["timing_status"] == "constrained"
    assert sta["provenance"]["deck"]["name"] == "gf180mcu_fd_sc_mcu9t5v0__ss_125C_3v00"
    (declared,) = sta["clock_targets"]["clocks"]
    assert declared["period_ns"] == period
    annotation = sta["spef_annotation"]
    assert annotation["annotation_complete"] is True
    assert annotation["design_nets_annotated"] == annotation["design_nets_total"] > 0
    assert sta["electrical_checks"]["parasitics_source"] == "spef"
    assert sta["clock_propagation"]["clock_sinks"] > 0
    assert sta["electrical_checks"]["max_transition"]["violation_count"] == 0
    assert sta["electrical_checks"]["max_capacitance"]["violation_count"] == 0


def test_the_postroute_ref_clk_sta_keeps_the_rmii_pin_delays():
    io = load("sta-postroute-ref-clk")["io_constraints"]
    pre_route = json.loads((FLOW / "request-sta-ref-clk.json").read_text())["constraints"]
    assert io["input_delays"] == pre_route["input_delays"]
    assert io["output_delays"] == pre_route["output_delays"]


def test_the_slow_corner_misses_are_recorded_as_misses():
    """What the README states: only ``mdc`` meets ``ss_125C_3v00`` post-route;
    ``ref_clk`` also misses hold. A record that closes a domain flips the
    corresponding assertion here on purpose."""
    sta = {c: load(f"sta-postroute-{c}") for c in ("ref-clk", "line-clk", "ten-clk", "mdc")}
    assert sta["mdc"]["worst_slack_ns"] > 0 and sta["mdc"]["setup_violation_count"] == 0
    assert sta["mdc"]["worst_hold_slack_ns"] > 0 and sta["mdc"]["hold_violation_count"] == 0
    for clock in ("ref-clk", "line-clk", "ten-clk"):
        assert sta[clock]["worst_slack_ns"] < 0 and sta[clock]["setup_violation_count"] > 0, clock
    for clock in ("line-clk", "ten-clk"):
        assert sta[clock]["worst_hold_slack_ns"] > 0 and sta[clock]["hold_violation_count"] == 0, clock
    assert sta["ref-clk"]["worst_hold_slack_ns"] < 0 and sta["ref-clk"]["hold_violation_count"] > 0
    # ... and the README's figures are these, to the precision it prints.
    readme = (FLOW / "README.md").read_text()
    assert f"**−9.20 ns / 50**" in readme and f"**−5.04 ns / 192**" in readme
    assert f"**−8.20 ns / 407**" in readme and f"−1.72 ns / 13" in readme
    assert f"**−9.20 ns / 50**" in readme and sta["ref-clk"]["setup_violation_count"] == 50
    assert sta["line-clk"]["setup_violation_count"] == 192 and sta["ten-clk"]["setup_violation_count"] == 407
    assert sta["ref-clk"]["hold_violation_count"] == 13
    assert re.search(rf"\*\*−{abs(sta['ref-clk']['worst_slack_ns']):.2f} ns", readme)


def test_the_nominal_corner_meets_in_flow(route):
    assert route["timing_status"] == "constrained"
    route_stage = route["stages"][-1]
    assert route_stage["name"] == "route"
    assert route_stage["worst_slack_ns"] > 0 and route_stage["setup_violation_count"] == 0
    assert route_stage["nominal_hold_slack_ns"] > 0 and route_stage["hold_violation_count"] == 0
    corners = {c["name"]: c for c in route["corners"]}
    assert set(corners) == {"tt_025C_3v30", "ff_n40C_3v60", "ff_125C_3v60", "ss_n40C_3v00", "ss_125C_3v00"}
    assert corners["ss_125C_3v00"]["setup_slack_ns"] < 0, "the in-flow sweep saw the slow-corner miss too"
    assert corners["tt_025C_3v30"]["setup_slack_ns"] > 0


def test_main_netlist_measurement_and_pre_repair_misses():
    baseline = repaired("baseline/synthesis")
    previous = load("synthesis")
    assert baseline["netlist_sha256"] != previous["netlist_sha256"]
    assert repaired("baseline/route")["provenance"]["input"]["content_hash"] == "sha256:" + baseline["netlist_sha256"]
    extraction = repaired("baseline/openrcx")
    counts = {"ref-clk": (19, 7), "line-clk": (62, 0), "ten-clk": (81, 0), "mdc": (0, 0)}
    for clock, expected in counts.items():
        sta = repaired(f"baseline/{clock}-slow")
        assert sta["provenance"]["input"]["content_hash"] == extraction["def"]["sha256"]
        assert sta["spef_content_hash"] == extraction["corners"]["max"]["spef"]["sha256"]
        assert (sta["setup_violation_count"], sta["hold_violation_count"]) == expected
    initial = repaired("initial-line-clk")
    assert initial["setup_violation_count"] == 20 and initial["worst_slack_ns"] < 0
    assert initial["spef_content_hash"] == repaired("initial-openrcx")["corners"]["max"]["spef"]["sha256"]


def test_repair_chain_reaches_the_layout_checked_by_all_three_gates():
    hashes = {}
    for line in (REPAIRED / "artifacts.sha256").read_text().splitlines():
        digest, path = line.split()
        hashes[path] = "sha256:" + digest
    netlist = hashes[".klt/synthesize/eth_10_100_top/eth_10_100_top_synth.v"]
    top = ".klt/place-and-route/eth_10_100_top"
    route = repaired("route")
    assert netlist == "sha256:" + repaired("synthesis")["netlist_sha256"]
    assert route["provenance"]["input"]["content_hash"] == netlist
    assert route["provenance"]["deck"]["name"].endswith("__ss_125C_3v00")
    assert route["applied"]["resizer_repair"] is True
    assert route["congestion"]["completeness"]["unrouted_net_count"] == 0
    layout = repaired("initial-openrcx")["def"]["sha256"]
    for step in (1, 2, 3):
        before = repaired(f"pre-eco-{step}-rc")
        report = repaired(f"eco-{step}")
        eco = report["eco"]
        assert report["status"] == "ok" and report["corner"] == "ss_125C_3v00"
        assert before["def"]["sha256"] == eco["input"]["content_hash"] == layout
        assert eco["input"]["spef_content_hash"] == before["corners"]["max"]["spef"]["sha256"]
        request = json.loads((FLOW / f"eco-{step}.json").read_text())
        assert hashes[request["def"]] == layout
        assert hashes[request["guides"]] == eco["input"]["guides_content_hash"]
        if step == 3:
            previous = repaired("pre-eco-3-power")["from_def"]
            drc = repaired("pre-eco-3-drc")
            assert previous["def_content_hash"] == layout
            assert previous["gds"]["content_hash"] == drc["provenance"]["input"]["content_hash"]
            assert [v["rule"] for v in drc["violations"]] == ["metal1.eol_overlap.contact.1"]
        edits = request["edits"]
        actual = eco["edits"]["resized_instances"]
        assert eco["edits"]["buffer_count"] == 0 and all(e["op"] == "resize" for e in edits)
        assert [(r["instance"], r["cell"]) for r in actual] == [(e["instance"], e["cell"]) for e in edits]
        assert all(r["from"].rsplit("_", 1)[0] == r["to"].rsplit("_", 1)[0] for r in actual)
        assert eco["routing"]["design_is_routed"] is True
        assert eco["routing"]["unrouted_net_count"] == eco["routing"]["route_drc_violation_count"] == 0
        assert eco["antenna_checks"]["after"]["antenna_violation_count"] == 0
        layout = report["def_content_hash"]

    final = repaired("power")
    assert layout == hashes[top + ".def"] == final["from_def"]["def_content_hash"]
    extraction = repaired("openrcx")
    assert layout == extraction["def"]["sha256"]
    for name, corner in extraction["corners"].items():
        assert hashes[f".klt/openrcx/eth_10_100_top.{name}.spef"] == corner["spef"]["sha256"]
    assert final["power"]["pdn"] is True and final["power"]["placed"]["status"] == "complete"
    assert final["power"]["tapcell_master"] == "gf180mcu_fd_sc_mcu9t5v0__filltie"
    gds = final["from_def"]["gds"]
    assert gds["matches_def"] is True and gds["pdn_missing_layers"] == []
    assert set(gds["verified_grid_nets"]) == {"VDD", "VSS"}
    spec = (FLOW / "erc-supply-spec.json").read_bytes()
    assert gds["erc_spec_content_hash"] == "sha256:" + hashlib.sha256(spec).hexdigest()
    assert gds["content_hash"] == hashes[top + ".gds"]
    assert "sha256:" + repaired("lvs")["environment"]["reference_sha256"] == hashes[top + ".v"]
    assert "erc.supply_short.substrate" in repaired("erc")["erc_coverage"]["checked"]
    assert gds["content_hash"] == "sha256:" + repaired("lvs")["environment"]["layout_sha256"]
    for check in ("drc", "erc"):
        assert repaired(check)["provenance"]["input"]["content_hash"] == gds["content_hash"]


@pytest.mark.parametrize("speed,corner,rc", [("slow", "ss_125C_3v00", "max"), ("fast", "ff_n40C_3v60", "min")])
def test_repaired_route_times_every_domain_with_extracted_wires(speed, corner, rc):
    extraction = repaired("openrcx")
    spef = extraction["corners"][rc]
    clocks = repaired("route")["clock_roots"]
    periods = {"ref_clk": 20, "line_clk": 8, "ten_clk": 10, "mdc": 50}
    assert {c["port"]: c["period_ns"] for c in clocks} == periods
    for clock in clocks:
        name = clock["port"].replace("_", "-")
        sta = repaired(f"{name}-{speed}")
        assert sta["status"] == "ok" and sta["geometry_source"] == "routed"
        assert sta["clock_mode"] == "propagated" and sta["timing_status"] == "constrained"
        assert sta["provenance"]["deck"]["name"].endswith("__" + corner)
        assert sta["provenance"]["input"]["content_hash"] == extraction["def"]["sha256"]
        assert sta["spef_content_hash"] == spef["spef"]["sha256"]
        assert sta["electrical_checks"]["parasitics_source"] == "spef"
        annotation = sta["spef_annotation"]
        assert annotation["annotation_complete"] is True
        assert annotation["design_nets_annotated"] == annotation["design_nets_total"] == spef["net_count"] > 0
        assert sta["clock_propagation"]["clock_sinks"] == clock["clocked_registers"] > 0
        assert sta["clock_targets"]["clocks"] == [{"port": clock["port"], "period_ns": clock["period_ns"]}]
        assert sta["worst_hold_slack_ns"] >= 0
        assert sta["total_negative_hold_slack_ns"] == sta["hold_violation_count"] == 0
        if speed == "slow":
            assert sta["worst_slack_ns"] >= 0
            assert sta["total_negative_slack_ns"] == sta["setup_violation_count"] == 0


def census(folder, clock):
    rows = (folder / f"{clock}-coverage.txt").read_text().splitlines()
    (counts,) = [row for row in rows if row.startswith("COVERAGE ")]
    untimed = sorted(row.split()[-1] for row in rows if row.startswith("UNTIMED "))
    return counts, untimed


def test_repair_keeps_clock_groups_and_endpoint_coverage():
    combined = repaired("all-slow")
    constraints = json.loads((FLOW / "request-par.json").read_text())["constraints"]
    assert combined["clock_targets"] == {k: constraints[k] for k in ("clocks", "clock_groups")}
    assert combined["constraint_completeness"]["unclocked_registers"]["count"] == 0
    assert combined["setup_violation_count"] == combined["hold_violation_count"] == 0
    assert combined["spef_content_hash"] == repaired("ref-clk-slow")["spef_content_hash"]
    pins = (REPAIRED / "all-coverage.txt").read_text().splitlines()
    assert len(pins) == combined["constraint_completeness"]["unconstrained_endpoints"]["count"] == 34

    for clock in ("ref-clk", "line-clk", "ten-clk", "mdc"):
        assert census(REPAIRED, clock) == census(REPAIRED / "baseline", clock)


def test_repaired_route_covers_all_seven_rising_edge_rmii_pins():
    constraints = json.loads((FLOW / "request-par.json").read_text())["constraints"]
    sta = repaired("ref-clk-slow")
    ports = sta["port_paths"]
    assert set(ports) == set(constraints["input_delays"]) | set(constraints["output_delays"])
    for kind in ("input_delays", "output_delays"):
        assert sta["io_constraints"][kind] == repaired("route")[kind] == constraints[kind]
    rows = (REPAIRED / "ref-clk-coverage.txt").read_text().splitlines()
    for delay, check in (("max", "setup"), ("min", "hold")):
        inputs = [row.split() for row in rows if row.startswith(f"INPUT {delay} ")]
        assert {row[2]: int(row[3]) for row in inputs} == {"txd[0]": 3, "txd[1]": 3, "tx_en": 8}
        for _, _, name, _, slack in inputs:
            assert float(slack) == pytest.approx(ports[name][check]["slack_ns"], abs=1e-5)
    for name, port in ports.items():
        for check in ("setup", "hold"):
            path = port[check]
            assert path["status"] == "ok" and path["slack_ns"] >= 0
            assert path["launch_clock"] == "ref_clk" and path["launch_clock_edge"] == "rise"
            assert path["startpoint" if port["direction"] == "input" else "endpoint"] == name
