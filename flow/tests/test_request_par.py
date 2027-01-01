"""``flow/request-par.json`` -- the place-and-route request that routed
``eth_10_100_top`` (issue #208) -- is a valid ``klt.place_and_route.request/1``
document, and the requests that check its route name the same artifacts.

Hermetic: ``flow/validate_request.py`` (standard library only) accepts the
committed request and rejects a planted fault in every field it checks, the
request's top-level module is one the committed RTL defines, and its
netlist is the one ``flow/request-synth.json`` writes for that module
(issue #51: the request names the integrated top, not the smoke stub, and
every clock the top takes). The corner it names is ``flow/tests/
test_corners.py``'s business.

The downstream requests -- ``request-lvs.json`` (gate 2),
``request-drc.json`` and the four ``request-sta-postroute-*.json`` -- all
read the artifacts ``request-par.json``'s run writes under
``.klt/place-and-route/``, name the same top and the same standard-cell
library, and the ``ref_clk`` STA keeps ``rtl/constraints/rmii.sdc``'s pin
delays byte-identical to the pre-route ``request-sta-ref-clk.json``.

With ``klt`` installed: klt's own request loader (the code ``klt
place-and-route`` runs before any engine work) accepts the committed request
and rejects a planted-unknown-key copy -- the authoritative schema check,
skipped with the reason when ``klt`` is absent.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import validate_request as vr

FLOW = Path(__file__).resolve().parents[1]
REPO_ROOT = FLOW.parent
REQUEST = FLOW / "request-par.json"

KLT_LOADER = """
import sys
from klayout_tools.place_and_route import load_request, PlaceAndRouteError
try:
    load_request(sys.argv[1])
except PlaceAndRouteError as exc:
    print(exc)
    sys.exit(3)
print("valid")
"""


def klt_interpreter() -> str | None:
    """A Python that imports ``klayout_tools``: this one, or the one the
    ``klt`` script's shebang names."""
    try:
        import klayout_tools  # noqa: F401
    except ImportError:
        pass
    else:
        return sys.executable
    klt = shutil.which("klt")
    if klt is None:
        return None
    with open(klt, encoding="utf-8", errors="replace") as handle:
        first = handle.readline().strip()
    if first.startswith("#!") and "python" in first and first[2:].strip().startswith("/"):
        return first[2:].split()[0]
    return None


def committed() -> dict:
    return vr.load(REQUEST)


def test_the_committed_request_is_structurally_valid(capsys):
    assert vr.validate(committed(), str(REQUEST)) == []
    assert vr.main([str(REQUEST)]) == 0
    assert "ok:" in capsys.readouterr().out


def test_the_request_matches_the_committed_rtl_and_the_flow_readme():
    doc = committed()
    assert doc["schema"] == "klt.place_and_route.request/1"
    assert doc["engine"] == "openroad"
    assert doc["hdl_toplevel"] == "eth_10_100_top"
    assert Path(doc["netlist"]).name.startswith("eth_10_100_top_")
    rtl = (REPO_ROOT / "rtl" / "eth_10_100_top.v").read_text()
    assert re.search(rf"^module {doc['hdl_toplevel']} #?\(", rtl, re.M)
    assert doc["pdk"] == {"cell_library": "gf180mcu_fd_sc_mcu9t5v0", "corner": "ss_125C_3v00",
                          "sweep_corners": list(vr.CORNERS_3V3)}
    # Every clock the top takes, at its period, each asynchronous to the
    # others (rtl/eth_10_100_top.v's header); the MDC at its fastest.
    assert doc["constraints"]["clocks"] == [
        {"port": "ref_clk", "period_ns": 20.0}, {"port": "line_clk", "period_ns": 8.0},
        {"port": "ten_clk", "period_ns": 10.0}, {"port": "mdc", "period_ns": 50.0},
    ]
    assert doc["constraints"]["clock_groups"] == [["ref_clk"], ["line_clk"], ["ten_clk"], ["mdc"]]
    # ref_clk is the primary clock, so the RMII pin delays (rtl/constraints/
    # rmii.sdc's numbers, issue #46) are relative to it: the same map the
    # pre-route STA request applies, so repair and the record time one budget.
    pre_route = json.loads((FLOW / "request-sta-ref-clk.json").read_text())["constraints"]
    assert doc["constraints"]["input_delays"] == pre_route["input_delays"]
    assert doc["constraints"]["output_delays"] == pre_route["output_delays"]
    assert doc["target_stage"] == "route" and doc["seed"] == 1
    assert "post_route_spef" not in doc, "the record's parasitics come from request-openrcx.json, not the in-flow pass"
    # The clocks and the constrained pins are ports of the committed top.
    for clock in doc["constraints"]["clocks"]:
        assert re.search(rf"^\s*input\s+wire\s+{clock['port']}\s*,?\s*$", rtl, re.M), clock["port"]
    for port in [*doc["constraints"]["input_delays"], *doc["constraints"]["output_delays"]]:
        bus = port.split("[")[0]
        assert re.search(rf"^\s*(input|output)\s+wire\s+(\[\d+:\d+\]\s+)?{bus}\s*,?\s*$", rtl, re.M), port
    assert set(doc) <= vr.ALLOWED_KEYS and set(vr.REQUIRED_KEYS) <= set(doc)
    power = doc["power"]
    assert power["power_net"] == "VDD" and power["ground_net"] == "VSS"
    assert len(power["straps"]) == 3 and [strap["layer"] for strap in power["straps"]] == ["Metal1", "Metal4", "Metal5"]
    # The ORFS `-split_cuts {Metal3 0.128}` tuning is measured DRC-dirty on
    # this deck (klayout-tools #4301) and klt's own gf180mcu_9t_6M preset
    # omits it; the via-stack tuning kept here is that preset's.
    (connect,) = power["connects"]
    assert "split_cuts" not in connect
    assert connect["layers"] == ["Metal1", "Metal4"] and connect["max_columns"] == 5
    assert connect["ongrid"] == ["Metal2", "Metal3", "Metal4"]
    readme = (FLOW / "README.md").read_text()
    assert "`request-par.json` in this directory is the request that routed" in readme


def test_the_netlist_is_the_one_the_synthesis_request_writes():
    """The pair is wired through a stable ``outputs.dir``: the netlist the
    starter names is the synthesis request's toplevel netlist in that
    directory, and both name the same top."""
    starter, synthesis = committed(), json.loads((FLOW / "request-synth.json").read_text())
    assert synthesis["schema"] == "klt.synthesize.request/1"
    assert synthesis["hdl_toplevel"] == starter["hdl_toplevel"]
    directory = synthesis["outputs"]["dir"]
    assert directory.startswith(".klt/synthesize/") and ".." not in directory
    assert starter["netlist"] == f"{directory}/{starter['hdl_toplevel']}_synth.v"
    assert synthesis["pdk"]["cell_library"] == starter["pdk"]["cell_library"]
    assert synthesis["pdk"]["corner"] == "tt_025C_3v30"
    assert starter["pdk"]["corner"] == "ss_125C_3v00"
    assert all((FLOW / source).is_file() for source in synthesis["sources"]), "a synthesis source is missing"
    assert (FLOW / synthesis["sources"][0]).name == f"{starter['hdl_toplevel']}.v"


#: the artifacts `klt place-and-route` writes for a `"route"` run, relative to
#: `request-par.json`: the paths the checking requests read.
ROUTE_DIR = ".klt/place-and-route"


def route_artifact(stem: str) -> str:
    return f"{ROUTE_DIR}/{committed()['hdl_toplevel']}{stem}"


def test_the_lvs_request_compares_the_routed_gds_with_the_as_built_netlist():
    """Gate 2: `klt lvs` reads the run's `gds_path` with every standard cell
    a black box and its `verilog_path` as a gate-level reference -- the only
    reference form for which the power half of the compare runs -- and
    `options.power_connectivity` is on with every supply pin's net declared."""
    doc = vr.load(FLOW / "request-lvs.json")
    top = committed()["hdl_toplevel"]
    library = committed()["pdk"]["cell_library"]
    assert doc["schema"] == "klt.lvs.request/1" and doc["engine"] == "klayout"
    layout = doc["layout"]
    assert layout["file"] == route_artifact(".gds") and layout["top"] == top
    assert layout["deck"] == "gf180mcu" and layout["def_net_names"] is True
    assert layout["def_pins"] == route_artifact(".def")
    assert layout["abstract_cells"] == f"{library}__*"
    reference = doc["reference"]
    assert reference["netlist"] == route_artifact(".v") and reference["top"] == top
    assert reference["form"] == "gate-level-verilog" and reference["library"] == library
    assert reference["pdk"] == "gf180mcuD"
    power = committed()["power"]
    expected = doc["options"]["power_connectivity"]["expected_nets"]
    # The two Metal1 rails every abstracted cell carries: the well ties
    # (VNW/VPW) are the ERC spec's `ties[]` to check, not a black-box pin's.
    assert expected == {power["power_net"]: power["power_net"], power["ground_net"]: power["ground_net"]}


def test_the_drc_request_checks_the_same_gds_with_the_gf180mcu_deck():
    doc = vr.load(FLOW / "request-drc.json")
    assert doc["schema"] == "klt.drc.request/1"
    assert doc["file"] == route_artifact(".gds") == vr.load(FLOW / "request-lvs.json")["layout"]["file"]
    assert doc["deck"] == "gf180mcu" and doc["engine"] == "curated"
    assert doc["top"] == committed()["hdl_toplevel"] and doc["pdk"] == "gf180mcuD"


def test_the_openrcx_request_extracts_the_spef_the_sta_requests_read():
    """The routing parasitics: OpenROAD OpenRCX over the routed DEF, writing
    the `max` interconnect corner the four STA requests annotate with."""
    doc = vr.load(FLOW / "request-openrcx.json")
    assert doc["schema"] == "klt.extract.request/1" and doc["engine"] == "openrcx"
    assert doc["file"] == route_artifact(".def")
    assert set(doc["corners"]) == {"nom", "max", "min"}
    for name, corner in doc["corners"].items():
        assert corner["tech_lef"].endswith(f"__{name}.tlef")
        assert corner["rules"].endswith(f".{name}")
        assert set(corner) == {"tech_lef", "rules"}
        assert "gf180mcuD" in corner["tech_lef"] and f"rules.openrcx.gf180mcuD" in corner["rules"]
    assert all(f"{committed()['pdk']['cell_library']}" in lef for lef in doc["lefs"])
    stem = Path(committed()["hdl_toplevel"])
    for clock in ("ref-clk", "line-clk", "ten-clk", "mdc"):
        sta = vr.load(FLOW / f"request-sta-postroute-{clock}.json")
        assert sta["spef"] == f".klt/openrcx/{stem}.max.spef"
        assert sta["def"] == doc["file"]


def test_postroute_sta_reports_both_checks_on_every_constrained_rmii_port():
    constraints = vr.load(FLOW / "request-sta-postroute-ref-clk.json")["constraints"]
    ports = set(constraints["input_delays"]) | set(constraints["output_delays"])
    assert len(ports) == 7
    assert set(constraints["report_ports"]) == ports


@pytest.mark.parametrize("clock", ["ref-clk", "line-clk", "ten-clk", "mdc"])
def test_the_postroute_sta_requests_time_the_routed_def_with_its_spef(clock):
    """One request per clock, as the pre-route pair: the routed `def_path`
    (the as-built netlist) annotated with this run's `spef_path`, at the slow
    3.3 V corner, with propagated clocks; the periods are the P&R request's."""
    doc = vr.load(FLOW / f"request-sta-postroute-{clock}.json")
    assert doc["schema"] == "klt.sta.request/1"
    assert doc["def"] == route_artifact(".def") and "verilog" not in doc
    assert doc["spef"] == f".klt/openrcx/{Path(committed()['hdl_toplevel']).name}.max.spef"
    assert doc["hdl_toplevel"] == committed()["hdl_toplevel"]
    assert doc["pdk"] == {"cell_library": committed()["pdk"]["cell_library"], "corner": "ss_125C_3v00"}
    assert doc["geometry_source"] == "routed"
    constraints = doc["constraints"]
    port = clock.replace("-", "_")
    periods = {entry["port"]: entry["period_ns"] for entry in committed()["constraints"]["clocks"]}
    assert constraints["clock_port"] == port and constraints["clock_period_ns"] == periods[port]
    assert constraints["propagated_clock"] is True
    pre_route = vr.load(FLOW / f"request-sta-{clock}.json")["constraints"]
    for key in ("input_delays", "output_delays"):
        assert constraints.get(key) == pre_route.get(key), key


def planted(**changes):
    doc = committed()
    for key, value in changes.items():
        if value is vr:
            del doc[key]
        else:
            doc[key] = value
    return doc


@pytest.mark.parametrize(
    "changes, problem",
    [
        ({"schema": "klt.place_and_route.request/2"}, "request.schema must be 'klt.place_and_route.request/1'"),
        ({"seed": vr}, "request: required field 'seed' is missing"),
        ({"seed": -1}, "request.seed must be a non-negative integer, got -1"),
        ({"seed": True}, "request.seed must be a non-negative integer, got True"),
        ({"pdk": "gf180"}, "request.pdk must be an object, got str"),
        ({"hdl_toplevel": " "}, "request.hdl_toplevel must be a non-blank string, got ' '"),
        ({"hdl_toplevel": "other_top"}, "request.netlist '.klt/synthesize/eth_10_100_top/eth_10_100_top_synth.v' does not name the top-level module 'other_top'"),
        ({"pdk": {"cell_library": "gf180mcu_fd_sc_mcu9t5v0", "corner": "tt_025C_1v80"}},
         "request.pdk: gf180mcu_fd_sc_mcu9t5v0 has no 3.3 V timing model at corner 'tt_025C_1v80'; DR-0001 D10 names tt_025C_3v30 or ff_n40C_3v60"),
        ({"constraints": {"clock_port": " "}}, "request.constraints.clock_port must be a non-blank string, got ' '"),
        ({"constraints": {"clock_port": "clk", "clocks": [{"port": "clk", "period_ns": 20}]}}, "request.constraints: give clock_port or clocks, not both"),
        ({"constraints": {"clocks": []}}, "request.constraints.clocks must be a non-empty array, got []"),
        ({"constraints": {"clocks": [{"port": "clk", "period_ns": 0}]}}, "request.constraints.clocks[0].period_ns must be > 0 and <= inf, got 0"),
        ({"constraints": {"clocks": [{"port": "clk", "period_ns": 20}, {"port": "clk", "period_ns": 10}]}}, "request.constraints.clocks names a port twice"),
        ({"constraints": {"clocks": [{"port": "a", "period_ns": 20}], "clock_groups": [["a"], ["b"]]}}, "request.constraints.clock_groups names undeclared clock(s) 'b'"),
        ({"constraints": {"clocks": [{"port": "a", "period_ns": 20}], "clock_groups": [["a"]]}}, "request.constraints.clock_groups must be at least two non-empty arrays"),
        ({"floorplan": {"method": "utilization", "utilization_pct": 0}}, "request.floorplan.utilization_pct must be > 0 and <= 100, got 0"),
        ({"floorplan": {"method": "utilization", "utilization_pct": 101}}, "request.floorplan.utilization_pct must be > 0 and <= 100, got 101"),
        ({"constraints": {"clock_port": "clk", "clock_period_ns": 0}}, "request.constraints.clock_period_ns must be > 0 and <= inf, got 0"),
        ({"power": {"power_net": "VDD", "ground_net": "VSS", "straps": []}}, "request.power.straps must be a non-empty array, got []"),
        ({"power": {"power_net": "VDD", "ground_net": "VSS", "straps": [{"layer": "Metal1", "width_um": 0, "pitch_um": 5}]}}, "request.power.straps[0].width_um must be > 0 and <= inf, got 0"),
        ({"power": {"power_net": "VDD", "ground_net": "VSS", "straps": [{"layer": "Metal1", "width_um": 0.9}]}}, "request.power.straps[0].pitch_um must be a finite number, got None"),
        ({"utilization_pct": 35}, "request: unknown top-level field(s) 'utilization_pct'"),
        ({"target_stage": ""}, "request.target_stage must be a non-blank string, got ''"),
        ({"io": {"layer_h": "Metal3"}}, "request.io.layer_v must be a non-blank string, got None"),
    ],
)
def test_every_planted_fault_is_named(changes, problem):
    problems = vr.validate(planted(**changes), "request")
    assert any(found.startswith(problem) for found in problems), problems


def test_a_non_object_and_a_broken_file(tmp_path):
    assert vr.validate([1, 2], "request") == ["request: the request must be a JSON object, got list"]
    (tmp_path / "broken.json").write_text("{")
    with pytest.raises(ValueError, match="not valid JSON"):
        vr.load(tmp_path / "broken.json")
    with pytest.raises(ValueError, match="cannot be read"):
        vr.load(tmp_path / "absent.json")
    (tmp_path / "dup.json").write_text('{"schema": "a", "schema": "b"}')
    with pytest.raises(ValueError, match="duplicate JSON object key 'schema'"):
        vr.load(tmp_path / "dup.json")


def test_main_exit_codes(tmp_path, capsys):
    assert vr.main([]) == 2
    assert vr.main([str(tmp_path / "absent.json")]) == 1
    assert "cannot be read" in capsys.readouterr().err
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(planted(seed=vr)))
    assert vr.main([str(bad)]) == 1
    out = capsys.readouterr().out
    assert out.startswith("invalid: ") and "required field 'seed' is missing" in out


def test_klts_own_loader_accepts_the_request_and_rejects_a_planted_fault(tmp_path):
    python = klt_interpreter()
    if python is None:
        pytest.skip("klt (the klayout_tools Python package) is not importable")
    def klt_loads(path: Path) -> subprocess.CompletedProcess:
        return subprocess.run([python, "-c", KLT_LOADER, str(path)], capture_output=True, text=True, check=False, timeout=300)
    done = klt_loads(REQUEST)
    assert done.returncode == 0 and done.stdout.strip() == "valid", done.stderr[-1500:]
    faulty = tmp_path / "request-par.json"
    faulty.write_text(json.dumps(planted(utilization_pct=35)))
    done = klt_loads(faulty)
    assert done.returncode == 3, done.stderr[-1500:]
    assert "utilization_pct" in done.stdout and "unknown" in done.stdout.lower()
