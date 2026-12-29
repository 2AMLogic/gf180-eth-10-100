"""Tests for the digital harness runner (``verification/run_cocotb.py``).

Hermetic: the committed request loads, malformed requests are refused, the
verdict is read from ``results.xml`` (a passing run, a planted failure, an
all-skipped and an empty regression), and a missing prerequisite is a skip,
never a pass or a crash.

Simulator-backed (``-m simulator``, skipped with the reason otherwise): the
committed PCS loopback request, the committed 100BASE-TX line-coding
request, the committed Clause 22 management request, the committed
10BASE-T line-side request, the committed Clause 28 auto-negotiation
request and the committed RMII request run clean through cocotb + Icarus, a planted
failing testbench is reported as a failure, a planted fault in each
line-coding stage (scrambler tap, NRZI polarity, MLT-3 state) fails the
line bench, a planted fault in the management slave (wrong turnaround
drive, LSB-first read data, an ignored PHY address, a 31-bit preamble)
fails the management bench on the tests that bite, a planted fault in the
10BASE-T block (inverted Manchester polarity on the payload or at the
start of a frame, a decoder that inverts its bits, a hunt that takes the
first transition for a cell boundary, a missing link pulse, a disabled
jabber timer) fails the 10BASE-T bench on the tests that bite, a planted
fault in the auto-negotiation block (an
acknowledge after two words, a wrong priority order, data pulses in swapped
positions) fails the auto-negotiation bench on the tests that bite, a planted
fault in the RMII path (rxd bits swapped on the 100 Mb/s receive path, a
receive buffer cut below what row 21 needs at either speed, a 10 Mb/s
transmit bit offered twice) fails the RMII bench on the tests that bite, the
slave refuses to elaborate without its PHY address and identifier, and --
where ``klt`` is installed -- every request passes through ``klt
functional-verification``.
"""

from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

import run_cocotb as rc

VERIFICATION = Path(__file__).resolve().parents[1]
REPO_ROOT = VERIFICATION.parent
REQUEST = VERIFICATION / "request-pcs-loopback.json"
LINE_REQUEST = VERIFICATION / "request-pcs-line.json"
LINE_RTL = REPO_ROOT / "rtl" / "eth_100basetx_line.v"
LINE_TX_WIRE_ORDER = "test_tx_uses_clause_24_wire_order"
LINE_TESTCASES = [
    "test_scrambled_idle_matches_the_golden_model_bit_for_bit",
    "test_framed_traffic_matches_the_golden_model_bit_for_bit",
    LINE_TX_WIRE_ORDER,
    "test_loopback_recovers_frames_after_descrambler_lock",
    "test_external_rx_acquires_from_independent_scrambler_phases",
    "test_external_rx_decodes_clause_24_wire_order",
    "test_external_rx_reacquires_after_locking_on_payload",
    "test_external_rx_recovers_after_a_lost_symbol",
    "test_external_rx_flags_a_corrupt_code_group",
    "test_reset_clears_every_register_and_restarts_the_chain",
]
#: These tests compare all three transmit stages. The literal TX wire test
#: reads only the scrambled bit, and the external RX tests exercise RX alone.
LINE_ALL_TX_STAGES = [
    name for name in LINE_TESTCASES if name != LINE_TX_WIRE_ORDER and not name.startswith("test_external_rx")
]
MDIO_REQUEST = VERIFICATION / "request-mdio.json"
MDIO_RTL = REPO_ROOT / "rtl" / "eth_mdio.v"
MDIO_WRAPPER = VERIFICATION / "mdio_tb.v"
MDIO_READS = "test_read_and_write_frames_match_the_golden_model_bit_for_bit"
MDIO_TESTCASES = [
    MDIO_READS,
    "test_literal_wire_vectors",
    "test_a_frame_for_another_phy_is_ignored",
    "test_malformed_frames_are_ignored_and_the_next_frame_decodes",
    "test_reset_self_clears_and_read_only_bits_ignore_writes",
    "test_status_latches_follow_the_clause_22_rules",
    "test_the_clk_domain_copy_follows_writes_and_reset_releases_the_line",
    "test_the_line_is_released_while_idle_and_a_long_preamble_is_accepted",
]
MDIO_OTHER_PHY = "test_a_frame_for_another_phy_is_ignored"
MDIO_MALFORMED = "test_malformed_frames_are_ignored_and_the_next_frame_decodes"
#: (fault, text to replace, planted fault, tests that fail, a comparison message in the log)
MDIO_PLANTED_FAULTS = [
    ("wrong turnaround drive: the PHY drives 1",
     "      mdio_out <= 1'b0;                // the second turnaround bit",
     "      mdio_out <= 1'b1;                // the second turnaround bit",
     MDIO_TESTCASES, "the model drives 0"),
    ("read data LSB first",
     "        mdio_out <= tx_shift[15];",
     "        mdio_out <= tx_shift[0];",
     MDIO_TESTCASES, "the model drives"),
    ("PHY address compare ignored",
     "      hit = (phyad == PHY_ADDR);",
     "      hit = 1'b1;",
     [MDIO_OTHER_PHY], "the model's register 0 is 0x1000"),
    ("31-bit preamble accepted",
     "          end else if (ones == 6'd32) begin",
     "          end else if (ones >= 6'd31) begin",
     [MDIO_MALFORMED], "the model drives"),
]
#: (parameter overrides at the instantiation, the parameter Icarus reports missing)
MDIO_IDENTITY = [("", "PHY_ADDR"), (".PHY_ID(32'h1)", "PHY_ADDR"), (".PHY_ADDR(5'd1)", "PHY_ID")]
TENBASET_REQUEST = VERIFICATION / "request-10baset.json"
TENBASET_RTL = REPO_ROOT / "rtl" / "eth_10baset.v"
TENBASET_WRAPPER = VERIFICATION / "eth_10baset_tb.v"
TENBASET_BENCH = VERIFICATION / "test_10baset.py"
TENBASET_ORDER = "test_the_line_uses_the_ieee_802_3_manchester_order"
TENBASET_FRAMES = "test_frames_match_the_golden_model_on_every_cycle"
TENBASET_PULSES = "test_idle_sends_link_pulses_on_schedule_and_none_in_a_frame"
TENBASET_JABBER = "test_a_long_transmission_is_cut_off_and_released_by_the_jabber_timers"
TENBASET_DECODES = "test_the_decoder_recovers_frames_at_every_phase_and_rate_offset"
TENBASET_VIOLATIONS = "test_the_decoder_flags_code_violations_and_recovers"
TENBASET_LINK = "test_link_integrity_follows_link_pulses_and_frames"
TENBASET_TESTCASES = [
    TENBASET_ORDER,
    TENBASET_FRAMES,
    TENBASET_PULSES,
    TENBASET_JABBER,
    TENBASET_DECODES,
    TENBASET_VIOLATIONS,
    TENBASET_LINK,
    "test_reset_clears_every_output",
]
TENBASET_RESET = TENBASET_TESTCASES[-1]
#: (fault, text to replace, planted fault, tests that fail, a message in the log)
TENBASET_PLANTED_FAULTS = [
    ("inverted Manchester polarity on the payload",
     "                tx_cell_bit <= tx_bit;",
     "                tx_cell_bit <= ~tx_bit;",
     [TENBASET_ORDER, TENBASET_FRAMES, TENBASET_PULSES, TENBASET_JABBER], "the model's schedule"),
    ("a frame started from idle opens high: its first half bit is not the complement of the preamble's 1",
     "              tx_level    <= 1'b0;   // a 1 is low then high: the line stays at the idle level for its first half",
     "              tx_level    <= 1'b1;   // a 1 is low then high: the line stays at the idle level for its first half",
     [TENBASET_ORDER, TENBASET_FRAMES, TENBASET_PULSES, TENBASET_JABBER], "IEEE 802.3 order"),
    ("a frame started at the end of the start-of-idle opens high",
     "                tx_level    <= 1'b0;\n                tx_en       <= 1'b1;",
     "                tx_level    <= 1'b1;\n                tx_en       <= 1'b1;",
     [TENBASET_ORDER, TENBASET_FRAMES], "IEEE 802.3 order"),
    ("the hunt takes the first transition for a cell boundary",
     "          rx_ph    <= 1;\n          rx_mid   <= 1'b1;",
     "          rx_ph    <= HALF_BIT_CYCLES + 1;\n          rx_mid   <= 1'b0;",
     [TENBASET_ORDER, TENBASET_DECODES, TENBASET_VIOLATIONS, TENBASET_LINK, TENBASET_RESET], "IEEE 802.3 order"),
    ("every other link pulse missing",
     "            end else if (tx_running && (tx_state == TX_IDLE) && (idle_cells == NLP_PERIOD_CELLS - 1)) begin",
     "            end else if (tx_running && (tx_state == TX_IDLE) && (idle_cells == 2 * NLP_PERIOD_CELLS - 1)) begin",
     [TENBASET_PULSES, TENBASET_JABBER, TENBASET_RESET], "the model's schedule"),
    ("jabber timer disabled",
     "  wire tx_cutoff   = tx_in_frame && (jab_cnt == JABBER_CUTOFF_CYCLES - 1);",
     "  wire tx_cutoff   = 1'b0;",
     [TENBASET_JABBER], "jabber: cycle"),
    ("decoder inverts the bits",
     "              rx_bit  <= rx_cell_bit;",
     "              rx_bit  <= rx_first;",
     [TENBASET_ORDER, TENBASET_DECODES, TENBASET_VIOLATIONS], "recovered"),
]
AUTONEG_REQUEST = VERIFICATION / "request-autoneg.json"
AUTONEG_RTL = REPO_ROOT / "rtl" / "eth_autoneg.v"
AUTONEG_WRAPPER = VERIFICATION / "autoneg_tb.v"
AUTONEG_BURSTS = "test_transmitted_bursts_match_the_model_pulse_for_pulse"
AUTONEG_DEFAULTS = "test_the_default_timers_are_section_6_4"
AUTONEG_WINDOWS = "test_the_receiver_takes_the_window_ends_and_rejects_the_first_time_outside"
AUTONEG_ACKNOWLEDGE = "test_acknowledge_follows_three_identical_code_words"
AUTONEG_PAIRS = "test_back_to_back_pairs_resolve_to_the_highest_common_mode"
AUTONEG_PARALLEL = "test_parallel_detection_selects_half_duplex_and_two_ready_links_fault"
AUTONEG_FAST_PULSES = "test_fast_link_pulses_are_not_taken_for_a_partner_without_negotiation"
AUTONEG_MANAGEMENT = "test_the_management_registers_report_the_result_and_restart_negotiation"
AUTONEG_RESTART = "test_restart_reset_and_disable_clear_every_result"
AUTONEG_TESTCASES = [
    AUTONEG_BURSTS,
    AUTONEG_DEFAULTS,
    AUTONEG_WINDOWS,
    AUTONEG_ACKNOWLEDGE,
    AUTONEG_PAIRS,
    AUTONEG_PARALLEL,
    AUTONEG_FAST_PULSES,
    AUTONEG_MANAGEMENT,
    AUTONEG_RESTART,
]
#: (fault, text to replace, planted fault, tests that fail, a message in the log).
#: The count of three is checked wherever the bench plays the partner: in
#: the acknowledge test, after a burst ends a parallel detection wait, and
#: after a restart. The priority order shows only where 100BASE-TX half
#: duplex and 10BASE-T full duplex are both common. Reversed data positions
#: fail every test that reads the block's own bursts or joins two
#: instances; the receiver alone and parallel detection do neither. A ready
#: link acted on in the middle of a burst shows only where a ready level
#: rises during one.
AUTONEG_PLANTED_FAULTS = [
    ("acknowledge after two words",
     "  assign ability_match     = (same_cnt == 2'd3);",
     "  assign ability_match     = (same_cnt >= 2'd2);",
     [AUTONEG_ACKNOWLEDGE, AUTONEG_PARALLEL, AUTONEG_RESTART], "acknowledged after two words"),
    ("10BASE-T full duplex above 100BASE-TX half duplex",
     "c[8] ? 3'b111 : c[7] ? 3'b110 : c[6] ? 3'b101 : c[5] ? 3'b100 : 3'b000;",
     "c[8] ? 3'b111 : c[6] ? 3'b101 : c[7] ? 3'b110 : c[5] ? 3'b100 : 3'b000;",
     [AUTONEG_PAIRS], "u_a enables (10, True), the model resolves (100, False)"),
    ("data pulses in swapped positions: D15 first",
     "  wire tx_data_bit = tx_word[tx_pos[4:1]];",
     "  wire tx_data_bit = tx_word[~tx_pos[4:1]];",
     [AUTONEG_BURSTS, AUTONEG_DEFAULTS, AUTONEG_ACKNOWLEDGE, AUTONEG_PAIRS, AUTONEG_FAST_PULSES, AUTONEG_MANAGEMENT,
      AUTONEG_RESTART],
     "the model's schedule"),
    ("a ready link acted on in the middle of a burst",
     "          end else if (rx_quiet && (ready_100 || ready_10)) begin",
     "          end else if (rx_idle && (ready_100 || ready_10)) begin",
     [AUTONEG_FAST_PULSES], "a ready level during a burst was taken for a partner without negotiation"),
]
#: (stage, text to replace, planted fault, first differing interval, wire bit changes)
LINE_PLANTED_FAULTS = [
    ("scrambler tap r8 -> r7",
     "wire tx_scr_out = tx_lfsr[10] ^ tx_lfsr[8];",
     "wire tx_scr_out = tx_lfsr[10] ^ tx_lfsr[7];", 8, True),
    ("NRZI toggles on 0",
     "wire tx_nrzi_next   = tx_nrzi_level ^ tx_scr;",
     "wire tx_nrzi_next   = tx_nrzi_level ^ ~tx_scr;", 0, False),
    ("MLT-3 steps +1 -> -1",
     "      2'd1:    tx_mlt3_next = 2'd2;",
     "      2'd1:    tx_mlt3_next = 2'd3;", 1, False),
]


def write_request(tmp_path: Path, **overrides) -> Path:
    """A request in its own directory, beside copies of the testbench module
    and its golden model (a request resolves them against its own directory)."""
    directory = tmp_path / f"request-{len(list(tmp_path.iterdir()))}"
    directory.mkdir()
    for name in ("test_pcs_loopback.py", "pcs_code_groups.py"):
        shutil.copy(VERIFICATION / name, directory / name)
    doc = json.loads(REQUEST.read_text())
    doc["sources"] = [str(REPO_ROOT / "rtl" / "eth_10_100_pcs.v")]
    doc["testbench"] = {"module": "test_pcs_loopback", "testcase": None}
    doc.update(overrides)
    path = directory / "request.json"
    path.write_text(json.dumps(doc))
    return path


def write_substituted_request(tmp_path: Path, request: Path, dut: Path, rtl: Path, *modules: str) -> Path:
    """The committed ``request`` in its own directory with its DUT ``dut``
    replaced by ``rtl``, beside copies of the testbench module and its
    models ``modules`` (a request resolves them against its own directory).
    Every other source keeps, in order, the absolute path the runner
    resolves it to, so a wrapper or a dependency the committed request
    names is carried along."""
    original = rc.load_request(request)
    dut = dut.resolve()
    assert original.sources.count(dut) == 1, f"{dut} is not exactly one source of {request}"
    directory = tmp_path / f"{request.stem.removeprefix('request-')}-{len(list(tmp_path.iterdir()))}"
    directory.mkdir()
    for name in modules:
        shutil.copy(VERIFICATION / name, directory / name)
    doc = json.loads(request.read_text())
    doc["sources"] = [str(rtl) if source == dut else str(source) for source in original.sources]
    path = directory / "request.json"
    path.write_text(json.dumps(doc))
    return path


def bench_definitions() -> dict:
    """The 10BASE-T bench's top-level functions and classes, by name."""
    return {
        node.name: node for node in ast.parse(TENBASET_BENCH.read_text()).body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    }


def bench_reaches(name: str) -> set[str]:
    """``name`` and every top-level definition of the 10BASE-T bench that it
    uses, directly or through those."""
    definitions = bench_definitions()
    reached, pending = set(), [name]
    while pending:
        current = pending.pop()
        if current not in reached:
            reached.add(current)
            used = {node.id for node in ast.walk(definitions[current]) if isinstance(node, ast.Name)}
            pending += [name for name in used if name in definitions]
    return reached


def line_report(tmp_path: Path, request: Path, capfd) -> tuple[int, object, str]:
    """Run ``request`` through the runner in its own scratch directory and
    return its exit code, the parsed report and everything it printed."""
    work = tmp_path / f"run-{len(list(tmp_path.iterdir()))}"
    code = rc.main(["--request", str(request), "--build-dir", str(work), "--test-dir", str(work)])
    out = "".join(capfd.readouterr())
    return code, rc.parse_results(work / "results.xml"), out


def results_xml(*cases: tuple[str, str]) -> str:
    body = "".join(
        f'<testcase classname="tb" name="{name}">'
        + {"passed": "", "failed": "<failure message=\"x\">x</failure>",
           "error": "<error>x</error>", "skipped": "<skipped/>"}[status]
        + "</testcase>"
        for name, status in cases
    )
    return f'<testsuites><testsuite name="cocotb" tests="{len(cases)}">{body}</testsuite></testsuites>'


class TestRequest:
    def test_the_committed_request_loads_and_points_at_real_files(self):
        request = rc.load_request(REQUEST)
        assert rc.load_request() == request
        assert request.path == REQUEST.resolve()
        assert request.sources == (REPO_ROOT / "rtl" / "eth_10_100_pcs.v",)
        assert request.hdl_toplevel == "eth_10_100_pcs"
        assert request.test_module == "test_pcs_loopback"
        assert request.testcase is None
        assert request.timescale == ("1ns", "1ps")
        assert request.random_seed == 20261216
        assert (request.base_dir / "test_pcs_loopback.py").is_file()
        text = REQUEST.read_text()
        assert '"schema": "klt.functional_verification.request/1"' in text
        assert '"schema"' in text and text.count('"schema"') == 1
        rtl = (REPO_ROOT / "rtl" / "eth_10_100_pcs.v").read_text()
        assert f"module {request.hdl_toplevel} (" in rtl
        assert request.iverilog_version == "13.0"

    def test_the_committed_line_request_loads_and_points_at_real_files(self):
        request = rc.load_request(LINE_REQUEST)
        assert request.path == LINE_REQUEST.resolve()
        assert request.sources == (LINE_RTL.resolve(),)
        assert request.hdl_toplevel == "eth_100basetx_line"
        assert request.test_module == "test_pcs_line"
        assert request.testcase is None
        assert request.timescale == ("1ns", "1ps")
        assert request.iverilog_version == "13.0"
        assert (request.base_dir / "test_pcs_line.py").is_file()
        assert (request.base_dir / "pcs_line_model.py").is_file()
        rtl = LINE_RTL.read_text()
        assert re.search(rf"^module {request.hdl_toplevel} #?\(", rtl, re.M)
        # The default request stays the smoke stub's; the line bench is a
        # separate request so the two simulations stay reproducible apart.
        assert rc.DEFAULT_REQUEST == REQUEST

    def test_the_committed_mdio_request_loads_and_points_at_real_files(self):
        request = rc.load_request(MDIO_REQUEST)
        assert request.path == MDIO_REQUEST.resolve()
        assert request.sources == (MDIO_RTL.resolve(), MDIO_WRAPPER.resolve())
        assert request.hdl_toplevel == "mdio_tb"
        assert request.test_module == "test_mdio"
        assert request.testcase is None
        assert request.timescale == ("1ns", "1ps")
        assert request.random_seed == 20261220
        assert request.iverilog_version == "13.0"
        assert (request.base_dir / "test_mdio.py").is_file()
        assert (request.base_dir / "mdio_model.py").is_file()
        assert (request.base_dir / "mdio_tb.v").is_file()
        rtl = MDIO_RTL.read_text()
        wrapper = MDIO_WRAPPER.read_text()
        assert "module eth_mdio #" in rtl and "module mdio_tb (" in wrapper
        # The wrapper is what gives the slave its identity; the slave itself
        # has no default for either parameter.
        assert ".PHY_ADDR (PHY_ADDR)" in wrapper and ".PHY_ID   (PHY_ID)" in wrapper
        assert re.search(r"parameter\s+\[4:0\]\s+PHY_ADDR\s*,", rtl), "the address has a default"
        assert re.search(r"parameter\s+\[31:0\]\s+PHY_ID\s*[,)]", rtl), "the identifier has a default"
        bench = (request.base_dir / "test_mdio.py").read_text()
        assert f"PHY_ADDR = 0b{0b00011:05b}" in bench and "PHY_ID = 0x0BADC0DE" in bench
        assert "localparam [4:0]  PHY_ADDR = 5'b00011;" in wrapper
        assert "localparam [31:0] PHY_ID   = 32'h0BADC0DE;" in wrapper

    def test_the_committed_10baset_request_loads_and_points_at_real_files(self):
        request = rc.load_request(TENBASET_REQUEST)
        assert request.path == TENBASET_REQUEST.resolve()
        assert request.sources == (TENBASET_RTL.resolve(), TENBASET_WRAPPER.resolve())
        assert request.hdl_toplevel == "eth_10baset_tb"
        assert request.test_module == "test_10baset"
        assert request.testcase is None
        assert request.timescale == ("1ns", "1ps")
        assert request.random_seed == 20261222
        assert request.iverilog_version == "13.0"
        assert (request.base_dir / "test_10baset.py").is_file()
        assert (request.base_dir / "eth_10baset_model.py").is_file()
        assert "module eth_10baset #" in TENBASET_RTL.read_text()
        wrapper = TENBASET_WRAPPER.read_text()
        assert "module eth_10baset_tb (" in wrapper and ".JABBER_CUTOFF_NS  (JABBER_CUTOFF_NS)" in wrapper
        # The wrapper shortens the timers the bench walks; the defaults stay the spec's.
        assert "localparam integer JABBER_CUTOFF_NS  = 20_000;" in wrapper
        assert "parameter integer JABBER_CUTOFF_NS  = 85_000_000," in TENBASET_RTL.read_text()
        # Every planted fault still has its one place in the RTL.
        rtl = TENBASET_RTL.read_text()
        assert all(rtl.count(needle) == 1 for _, needle, _, _, _ in TENBASET_PLANTED_FAULTS)
        # The order test is in the bench, by the name the regression lists.
        assert f"async def {TENBASET_ORDER}(" in TENBASET_BENCH.read_text()

    def test_the_committed_autoneg_request_loads_and_points_at_real_files(self):
        request = rc.load_request(AUTONEG_REQUEST)
        assert request.path == AUTONEG_REQUEST.resolve()
        assert request.sources == (AUTONEG_RTL.resolve(), MDIO_RTL.resolve(), AUTONEG_WRAPPER.resolve())
        assert request.hdl_toplevel == "autoneg_tb"
        assert request.test_module == "test_autoneg"
        assert request.testcase is None
        assert request.timescale == ("1ns", "1ps")
        assert request.random_seed == 20261223
        assert request.iverilog_version == "13.0"
        for name in ("test_autoneg.py", "autoneg_model.py", "mdio_model.py"):
            assert (request.base_dir / name).is_file()
        assert "module eth_autoneg #" in AUTONEG_RTL.read_text()
        wrapper = AUTONEG_WRAPPER.read_text()
        assert "module autoneg_tb (" in wrapper
        # The wrapper generates the 50 MHz clock under the request's 1 ns
        # timescale, and joins the block to the management slave.
        assert "always #10 clk = ~clk;" in wrapper and ") u_mdio (" in wrapper
        bench = (request.base_dir / "test_autoneg.py").read_text()
        assert "CLK_NS = 20" in bench and f"PHY_ADDR = 0b{0b00011:05b}" in bench
        assert "localparam [4:0]  PHY_ADDR = 5'b00011;" in wrapper
        # Every planted fault still has its one place in the RTL.
        rtl = AUTONEG_RTL.read_text()
        assert all(rtl.count(needle) == 1 for _, needle, _, _, _ in AUTONEG_PLANTED_FAULTS)

    def test_testcase_forms_and_seed(self, tmp_path):
        for testcase in ("one", ["one", "two"]):
            path = write_request(tmp_path, testbench={"module": "test_pcs_loopback", "testcase": testcase})
            wanted = (testcase,) if isinstance(testcase, str) else tuple(testcase)
            assert rc.load_request(path).testcase == wanted
        path = write_request(tmp_path, options={"random_seed": None, "timescale": ["10ns", "1ps"]})
        request = rc.load_request(path)
        assert request.random_seed is None and request.timescale == ("10ns", "1ps")

    @pytest.mark.parametrize(
        "overrides",
        [
            {"schema": "klt.functional_verification.request/2"},
            {"engine": "verilator"},
            {"sources": []},
            {"sources": "eth.v"},
            {"sources": ["   "]},
            {"sources": [3]},
            {"sources": ["../rtl/absent.v"]},
            {"hdl_toplevel": " "},
            {"testbench": "test_pcs_loopback"},
            {"testbench": {"module": "no_such_module"}},
            {"testbench": {"module": "test_pcs_loopback", "testcase": ""}},
            {"testbench": {"module": "test_pcs_loopback", "testcase": [1]}},
            {"options": {"timescale": ["1ns"]}},
            {"options": {"timescale": ["1ns", ""]}},
            {"options": {"random_seed": True}},
            {"options": {"random_seed": "1"}},
            {"options": []},
            {"requires_tools": {}},
            {"requires_tools": ["iverilog"]},
            {"requires_tools": [{"name": "iverilog", "version": 13}]},
        ],
    )
    def test_malformed_requests_are_refused_naming_the_field(self, tmp_path, overrides):
        path = write_request(tmp_path, **overrides)
        with pytest.raises(rc.RequestError) as info:
            rc.load_request(path)
        assert str(info.value).startswith(str(path))

    def test_unreadable_invalid_and_duplicate_key_requests(self, tmp_path):
        with pytest.raises(rc.RequestError, match="cannot be read"):
            rc.load_request(tmp_path / "absent.json")
        (tmp_path / "broken.json").write_text("{")
        with pytest.raises(rc.RequestError, match="not valid JSON"):
            rc.load_request(tmp_path / "broken.json")
        (tmp_path / "array.json").write_text("[]")
        with pytest.raises(rc.RequestError, match="JSON object"):
            rc.load_request(tmp_path / "array.json")
        path = write_request(tmp_path)
        text = path.read_text().replace('"engine"', '"engine": "icarus", "engine"', 1)
        path.write_text(text)
        with pytest.raises(rc.RequestError, match="duplicate JSON object key 'engine'"):
            rc.load_request(path)


class Test10basetBenchSources:
    """What the 10BASE-T bench claims about its IEEE 802.3 order test, read
    from the bench's text."""

    def test_the_order_test_builds_its_line_and_its_hopes_without_the_golden_model(self):
        """The order test is the bench's witness of the Manchester order the
        golden model had reversed with the RTL (issue #45), so it, the
        functions that build its line and the ones that read the DUT back
        may not so much as name the model: its stimulus and its expectations
        are written from the order alone."""
        reached = bench_reaches(TENBASET_ORDER)
        assert {"ieee_cells", "wire_bits", "line_changes", "run_line", "Bench"} <= reached, reached
        for name in reached:
            used = {node.id for node in ast.walk(bench_definitions()[name]) if isinstance(node, ast.Name)}
            assert "model" not in used, f"{name} names the golden model"

    def test_the_rest_of_the_bench_does_compare_against_the_golden_model(self):
        """The model-comparison tests still reach the model, so the bench
        keeps checking the RTL against something written independently of
        its structure."""
        for name in TENBASET_TESTCASES:
            if name != TENBASET_ORDER:
                used = {node.id for node in ast.walk(bench_definitions()[name]) if isinstance(node, ast.Name)}
                assert "model" in used, name


class TestVerdict:
    def test_results_xml_statuses(self, tmp_path):
        path = tmp_path / "results.xml"
        path.write_text(results_xml(("t_pass", "passed"), ("t_fail", "failed"), ("t_err", "error"), ("t_skip", "skipped")))
        report = rc.parse_results(path)
        assert report.tests == (
            ("tb::t_pass", "passed"), ("tb::t_fail", "failed"), ("tb::t_err", "failed"), ("tb::t_skip", "skipped"),
        )
        assert (report.passed, report.failed, report.skipped) == (1, 2, 1)
        assert report.exit_code == 1
        assert report.describe().splitlines() == [
            " passed  tb::t_pass", " failed  tb::t_fail", " failed  tb::t_err", "skipped  tb::t_skip",
            "1 passed, 2 failed, 1 skipped",
        ]

    def test_only_a_run_with_a_passing_test_and_no_failure_passes(self, tmp_path):
        path = tmp_path / "results.xml"
        path.write_text(results_xml(("a", "passed"), ("b", "passed"), ("c", "skipped")))
        assert rc.parse_results(path).exit_code == 0
        path.write_text(results_xml(("a", "skipped"), ("b", "skipped")))
        assert rc.parse_results(path).exit_code == 1
        path.write_text(results_xml())
        assert rc.parse_results(path).exit_code == 1
        assert rc.parse_results(path).tests == ()

    def test_a_missing_results_xml_is_an_error(self, tmp_path):
        with pytest.raises(rc.RequestError, match="cannot be read"):
            rc.parse_results(tmp_path / "absent.xml")
        (tmp_path / "bad.xml").write_text("<testsuite>")
        with pytest.raises(rc.RequestError, match="cannot be read"):
            rc.parse_results(tmp_path / "bad.xml")


class TestSkip:
    @pytest.mark.parametrize("flags", [["--check"], []], ids=["check", "run"])
    def test_version_mismatch_skips_before_simulation(self, tmp_path, monkeypatch, capsys, flags):
        path = write_request(tmp_path, requires_tools=[{"name": "iverilog", "version": "99.0"}])
        monkeypatch.setattr(rc.shutil, "which", lambda tool: f"/usr/bin/{tool}")
        monkeypatch.setattr(rc.importlib.util, "find_spec", lambda name: object())

        def version_probe(args, **kwargs):
            assert args == ["/usr/bin/iverilog", "-V"]
            return subprocess.CompletedProcess(args, 0, "", "Icarus Verilog version 13.0 (stable)\n")

        monkeypatch.setattr(subprocess, "run", version_probe)
        monkeypatch.setattr(rc, "run", lambda *args: pytest.fail("simulation started on a mismatched tool"))
        assert rc.main(["--request", str(path), *flags]) == rc.SKIP_EXIT
        out, err = capsys.readouterr()
        diagnostic = out if flags else err
        assert all(word in diagnostic for word in ("SKIP", "iverilog", "99.0", "13.0"))

    def test_a_missing_prerequisite_is_a_skip_with_the_reason(self, monkeypatch, capsys):
        monkeypatch.setattr(rc.shutil, "which", lambda tool: None)
        monkeypatch.setattr(rc.importlib.util, "find_spec", lambda name: None)
        assert rc.missing_prerequisites() == [
            "iverilog is not on PATH", "vvp is not on PATH",
            "the cocotb Python package is not importable (pip install cocotb)",
            "the cocotb_tools Python package is not importable (pip install cocotb)",
        ]
        assert rc.main(["--request", str(REQUEST)]) == rc.SKIP_EXIT
        err = capsys.readouterr().err
        assert err.startswith("SKIP: iverilog is not on PATH; vvp is not on PATH")
        assert rc.main(["--request", str(REQUEST), "--check"]) == rc.SKIP_EXIT
        out = capsys.readouterr().out
        assert out.endswith("SKIP: prerequisites missing\n")

    def test_present_prerequisites_report_nothing_missing(self, monkeypatch):
        monkeypatch.setattr(rc.shutil, "which", lambda tool: f"/usr/bin/{tool}")
        monkeypatch.setattr(rc.importlib.util, "find_spec", lambda name: object())
        monkeypatch.setattr(subprocess, "run", lambda args, **kwargs: subprocess.CompletedProcess(
            args, 0, "Icarus Verilog version 13.0 (stable)\n", ""))
        assert rc.missing_prerequisites() == []
        assert rc.main(["--check"]) == 0

    def test_a_bad_request_is_an_error_even_when_prerequisites_are_missing(self, tmp_path, capsys):
        assert rc.main(["--request", str(tmp_path / "absent.json")]) == 1
        assert "cannot be read" in capsys.readouterr().err


class TestSimulatorRun:
    pytestmark = pytest.mark.simulator

    def require(self):
        missing = rc.missing_prerequisites(rc.load_request(REQUEST).iverilog_version)
        if missing:
            pytest.skip("; ".join(missing))

    def test_the_committed_loopback_runs_clean(self, tmp_path):
        self.require()
        work = tmp_path / "run"
        assert rc.main(["--build-dir", str(work), "--test-dir", str(work)]) == 0
        report = rc.parse_results(work / "results.xml")
        assert report.passed == 5 and report.failed == 0 and report.skipped == 0
        assert [name.split("::")[1] for name, _ in report.tests] == [
            "test_tx_emits_the_standard_data_code_groups",
            "test_loopback_round_trips_a_random_nibble_stream",
            "test_loopback_is_a_mux_not_a_short",
            "test_external_control_and_invalid_code_groups",
            "test_reset_clears_every_output_register",
        ]
        assert (work / "sim.vvp").is_file() and (work / "results.xml").is_file()

    def test_a_planted_failing_testbench_is_reported_as_a_failure(self, tmp_path, capsys):
        self.require()
        path = write_request(tmp_path, testbench={"module": "test_pcs_planted"})
        (path.parent / "test_pcs_planted.py").write_text(
            "import cocotb\n\n\n"
            "@cocotb.test()\nasync def test_passes(dut):\n    assert True\n\n\n"
            "@cocotb.test()\nasync def test_planted_failure(dut):\n    assert False, 'planted failure'\n"
        )
        work = tmp_path / "run"
        assert rc.main(["--request", str(path), "--build-dir", str(work), "--test-dir", str(work)]) == 1
        out = capsys.readouterr().out
        assert " passed  test_pcs_planted::test_passes" in out
        assert " failed  test_pcs_planted::test_planted_failure" in out
        assert "1 passed, 1 failed, 0 skipped" in out

    def test_the_request_also_passes_through_klt(self, tmp_path):
        self.require()
        klt = shutil.which("klt")
        if klt is None:
            pytest.skip("klt is not on PATH")
        proc = subprocess.run(
            [klt, "functional-verification", str(REQUEST), "--format", "json", "-o", str(tmp_path / "klt")],
            capture_output=True, text=True, check=False, timeout=600,
        )
        assert proc.returncode == 0, proc.stderr[-2000:]
        report = json.loads(proc.stdout)
        assert report["status"] == "pass"
        assert (report["passed_count"], report["failed_count"], report["skipped_count"]) == (5, 0, 0)
        assert report["hdl_toplevel"] == "eth_10_100_pcs" and report["testbench"] == "test_pcs_loopback"
        assert report["environment"]["random_seed"] == 20261216
        assert report["environment"]["engine_version"] == "13.0"


class TestPcsLineRegressions:
    """The 100BASE-TX line-coding request through cocotb + Icarus and klt,
    and the planted faults its bench must refuse."""

    pytestmark = pytest.mark.simulator

    def require(self):
        missing = rc.missing_prerequisites(rc.load_request(LINE_REQUEST).iverilog_version)
        if missing:
            pytest.skip("; ".join(missing))

    def test_the_committed_line_request_runs_clean(self, tmp_path):
        self.require()
        work = tmp_path / "run"
        assert rc.main(["--request", str(LINE_REQUEST), "--build-dir", str(work), "--test-dir", str(work)]) == 0
        report = rc.parse_results(work / "results.xml")
        assert report.passed == len(LINE_TESTCASES) and report.failed == 0 and report.skipped == 0
        assert [name.split("::")[1] for name, _ in report.tests] == LINE_TESTCASES
        assert (work / "sim.vvp").is_file() and (work / "results.xml").is_file()

    @pytest.mark.parametrize(
        "stage, needle, fault, first_interval, wire_bit_changes", LINE_PLANTED_FAULTS,
        ids=[fault[0] for fault in LINE_PLANTED_FAULTS],
    )
    def test_a_planted_fault_in_each_line_stage_fails_the_bench(
        self, tmp_path, capfd, stage, needle, fault, first_interval, wire_bit_changes,
    ):
        """A temporary mutation of the scrambler tap, the NRZI polarity or the
        MLT-3 cycle makes the runner exit 1 with the transmit comparisons
        failing at the first unit interval that differs; the receive half,
        driven from the model, is untouched and still passes."""
        self.require()
        rtl = LINE_RTL.read_text()
        assert rtl.count(needle) == 1, f"the {stage} mutation no longer applies"
        mutated = tmp_path / "eth_100basetx_line.v"
        mutated.write_text(rtl.replace(needle, fault))
        code, report, out = line_report(tmp_path, write_substituted_request(
            tmp_path, LINE_REQUEST, LINE_RTL, mutated, "test_pcs_line.py", "pcs_line_model.py", "pcs_code_groups.py"), capfd)
        assert code == 1
        expected_failures = set(LINE_ALL_TX_STAGES)
        if wire_bit_changes:
            expected_failures.add(LINE_TX_WIRE_ORDER)
        assert [name for name, status in report.tests if status == "failed"] == [
            f"test_pcs_line::{name}" for name in LINE_TESTCASES if name in expected_failures
        ]
        assert [name for name, status in report.tests if status == "passed"] == [
            f"test_pcs_line::{name}" for name in LINE_TESTCASES if name not in expected_failures
        ]
        assert f"unit interval {first_interval}: RTL (scrambled, NRZI, MLT-3)" in out
        assert report.skipped == 0

    def test_the_clean_line_rtl_passes_where_the_mutations_fail(self, tmp_path, capfd):
        """The same scratch path with the unmodified RTL: exit 0, every
        comparison passes -- the mutations, not the harness, cause the
        failures above."""
        self.require()
        code, report, _ = line_report(tmp_path, write_substituted_request(
            tmp_path, LINE_REQUEST, LINE_RTL, LINE_RTL, "test_pcs_line.py", "pcs_line_model.py", "pcs_code_groups.py"), capfd)
        assert code == 0 and report.passed == len(LINE_TESTCASES) and report.failed == 0

    def test_the_line_request_also_passes_through_klt(self, tmp_path):
        self.require()
        klt = shutil.which("klt")
        if klt is None:
            pytest.skip("klt is not on PATH")
        proc = subprocess.run(
            [klt, "functional-verification", str(LINE_REQUEST), "--format", "json", "-o", str(tmp_path / "klt")],
            capture_output=True, text=True, check=False, timeout=900,
        )
        assert proc.returncode == 0, proc.stderr[-2000:]
        report = json.loads(proc.stdout)
        assert report["status"] == "pass"
        assert (report["passed_count"], report["failed_count"], report["skipped_count"]) == (len(LINE_TESTCASES), 0, 0)
        assert report["hdl_toplevel"] == "eth_100basetx_line" and report["testbench"] == "test_pcs_line"
        assert report["environment"]["random_seed"] == 20261219
        assert report["environment"]["engine_version"] == "13.0"


class TestMdioRegressions:
    """The Clause 22 management request through cocotb + Icarus and klt,
    the planted faults its bench must refuse, and the identity the slave
    refuses to elaborate without."""

    pytestmark = pytest.mark.simulator

    def require(self):
        missing = rc.missing_prerequisites(rc.load_request(MDIO_REQUEST).iverilog_version)
        if missing:
            pytest.skip("; ".join(missing))

    def test_the_committed_mdio_request_runs_clean(self, tmp_path):
        self.require()
        work = tmp_path / "run"
        assert rc.main(["--request", str(MDIO_REQUEST), "--build-dir", str(work), "--test-dir", str(work)]) == 0
        report = rc.parse_results(work / "results.xml")
        assert report.passed == len(MDIO_TESTCASES) and report.failed == 0 and report.skipped == 0
        assert [name.split("::")[1] for name, _ in report.tests] == MDIO_TESTCASES
        assert (work / "sim.vvp").is_file() and (work / "results.xml").is_file()

    @pytest.mark.parametrize(
        "stage, needle, fault, failing, message", MDIO_PLANTED_FAULTS,
        ids=[fault[0] for fault in MDIO_PLANTED_FAULTS],
    )
    def test_a_planted_fault_in_the_management_slave_fails_the_bench(
        self, tmp_path, capfd, stage, needle, fault, failing, message,
    ):
        """A temporary mutation of the turnaround, the read data order, the
        address compare or the preamble length makes the runner exit 1 with
        exactly the tests that look at that behaviour failing on a
        comparison with the model, and the rest passing."""
        self.require()
        rtl = MDIO_RTL.read_text()
        assert rtl.count(needle) == 1, f"the {stage} mutation no longer applies"
        mutated = tmp_path / "eth_mdio.v"
        mutated.write_text(rtl.replace(needle, fault))
        code, report, out = line_report(tmp_path, write_substituted_request(
            tmp_path, MDIO_REQUEST, MDIO_RTL, mutated, "test_mdio.py", "mdio_model.py"), capfd)
        assert code == 1
        assert sorted(name.split("::")[1] for name, status in report.tests if status == "failed") == sorted(failing)
        assert sorted(name.split("::")[1] for name, status in report.tests if status == "passed") == sorted(
            set(MDIO_TESTCASES) - set(failing)
        )
        assert message in out, out[-3000:]
        assert report.skipped == 0

    def test_the_clean_management_rtl_passes_where_the_mutations_fail(self, tmp_path, capfd):
        """The same scratch path with the unmodified RTL: exit 0, every
        comparison passes -- the mutations, not the harness, cause the
        failures above."""
        self.require()
        code, report, _ = line_report(tmp_path, write_substituted_request(
            tmp_path, MDIO_REQUEST, MDIO_RTL, MDIO_RTL, "test_mdio.py", "mdio_model.py"), capfd)
        assert code == 0 and report.passed == len(MDIO_TESTCASES) and report.failed == 0

    def test_the_mdio_request_also_passes_through_klt(self, tmp_path):
        self.require()
        klt = shutil.which("klt")
        if klt is None:
            pytest.skip("klt is not on PATH")
        proc = subprocess.run(
            [klt, "functional-verification", str(MDIO_REQUEST), "--format", "json", "-o", str(tmp_path / "klt")],
            capture_output=True, text=True, check=False, timeout=900,
        )
        assert proc.returncode == 0, proc.stderr[-2000:]
        report = json.loads(proc.stdout)
        assert report["status"] == "pass"
        assert (report["passed_count"], report["failed_count"], report["skipped_count"]) == (len(MDIO_TESTCASES), 0, 0)
        assert report["hdl_toplevel"] == "mdio_tb" and report["testbench"] == "test_mdio"
        assert report["environment"]["random_seed"] == 20261220
        assert report["environment"]["engine_version"] == "13.0"

    @pytest.mark.parametrize("overrides, missing", MDIO_IDENTITY, ids=["neither", "address", "identifier"])
    def test_the_slave_refuses_to_elaborate_without_its_identity(self, tmp_path, overrides, missing):
        """``eth_mdio`` compiled by itself, with the flag the runners use:
        an instantiation that leaves a parameter out is refused at
        elaboration, naming it; one that gives both elaborates."""
        iverilog = shutil.which("iverilog")
        if iverilog is None:
            pytest.skip("iverilog is not on PATH")
        top = tmp_path / "top.v"
        top.write_text(
            "module top (input wire clk, input wire rst_n, input wire mdc, inout wire mdio);\n"
            f"  eth_mdio #({overrides}) u (.clk(clk), .rst_n(rst_n), .mdc(mdc), .mdio(mdio));\n"
            "endmodule\n"
        )

        def elaborate(path: Path):
            return subprocess.run(
                [iverilog, "-g2012", "-o", str(path), "-s", "top", str(MDIO_RTL), str(top)],
                capture_output=True, text=True, check=False, timeout=120,
            )

        refused = elaborate(tmp_path / "refused.vvp")
        assert refused.returncode != 0 and f"Missing value for parameter `{missing}`" in refused.stderr
        assert not (tmp_path / "refused.vvp").exists()
        given = top.read_text().replace("#()", "#(.PHY_ADDR(5'd3), .PHY_ID(32'h1))")
        given = given.replace("#(.PHY_ID(32'h1))", "#(.PHY_ADDR(5'd3), .PHY_ID(32'h1))")
        given = given.replace("#(.PHY_ADDR(5'd1))", "#(.PHY_ADDR(5'd1), .PHY_ID(32'h1))")
        top.write_text(given)
        accepted = elaborate(tmp_path / "accepted.vvp")
        assert accepted.returncode == 0, accepted.stderr
        assert (tmp_path / "accepted.vvp").is_file()


class Test10basetRegressions:
    """The 10BASE-T line-side request through cocotb + Icarus and klt, and
    the planted faults its bench must refuse."""

    pytestmark = pytest.mark.simulator

    def require(self):
        missing = rc.missing_prerequisites(rc.load_request(TENBASET_REQUEST).iverilog_version)
        if missing:
            pytest.skip("; ".join(missing))

    def test_the_committed_10baset_request_runs_clean(self, tmp_path):
        self.require()
        work = tmp_path / "run"
        assert rc.main(["--request", str(TENBASET_REQUEST), "--build-dir", str(work), "--test-dir", str(work)]) == 0
        report = rc.parse_results(work / "results.xml")
        assert report.passed == len(TENBASET_TESTCASES) and report.failed == 0 and report.skipped == 0
        assert [name.split("::")[1] for name, _ in report.tests] == TENBASET_TESTCASES
        assert (work / "sim.vvp").is_file() and (work / "results.xml").is_file()

    @pytest.mark.parametrize(
        "stage, needle, fault, failing, message", TENBASET_PLANTED_FAULTS,
        ids=[fault[0] for fault in TENBASET_PLANTED_FAULTS],
    )
    def test_a_planted_fault_in_the_10baset_block_fails_the_bench(
        self, tmp_path, capfd, stage, needle, fault, failing, message,
    ):
        """A temporary mutation of the polarity at the start of a frame or
        on the payload, of the hunt's first alignment, of the link pulse
        schedule, the jabber cut-off or the decoder's bit makes the runner
        exit 1 with exactly the tests that look at that behaviour failing
        on a comparison with the model or on the order test's own line, and
        the rest passing."""
        self.require()
        rtl = TENBASET_RTL.read_text()
        assert rtl.count(needle) == 1, f"the {stage} mutation no longer applies"
        mutated = tmp_path / "eth_10baset.v"
        mutated.write_text(rtl.replace(needle, fault))
        code, report, out = line_report(tmp_path, write_substituted_request(
            tmp_path, TENBASET_REQUEST, TENBASET_RTL, mutated, "test_10baset.py", "eth_10baset_model.py"), capfd)
        assert code == 1
        assert sorted(name.split("::")[1] for name, status in report.tests if status == "failed") == sorted(failing)
        assert sorted(name.split("::")[1] for name, status in report.tests if status == "passed") == sorted(
            set(TENBASET_TESTCASES) - set(failing)
        )
        assert message in out, out[-3000:]
        assert report.skipped == 0

    def test_the_clean_10baset_rtl_passes_where_the_mutations_fail(self, tmp_path, capfd):
        """The same scratch path with the unmodified RTL: exit 0, every
        comparison passes -- the mutations, not the harness, cause the
        failures above."""
        self.require()
        code, report, _ = line_report(tmp_path, write_substituted_request(
            tmp_path, TENBASET_REQUEST, TENBASET_RTL, TENBASET_RTL, "test_10baset.py", "eth_10baset_model.py"), capfd)
        assert code == 0 and report.passed == len(TENBASET_TESTCASES) and report.failed == 0

    def test_the_10baset_request_also_passes_through_klt(self, tmp_path):
        self.require()
        klt = shutil.which("klt")
        if klt is None:
            pytest.skip("klt is not on PATH")
        proc = subprocess.run(
            [klt, "functional-verification", str(TENBASET_REQUEST), "--format", "json", "-o", str(tmp_path / "klt")],
            capture_output=True, text=True, check=False, timeout=1800,
        )
        assert proc.returncode == 0, proc.stderr[-2000:]
        report = json.loads(proc.stdout)
        assert report["status"] == "pass"
        assert (report["passed_count"], report["failed_count"], report["skipped_count"]) == (len(TENBASET_TESTCASES), 0, 0)
        assert report["hdl_toplevel"] == "eth_10baset_tb" and report["testbench"] == "test_10baset"
        assert report["environment"]["random_seed"] == 20261222
        assert report["environment"]["engine_version"] == "13.0"


class TestAutonegRegressions:
    """The Clause 28 auto-negotiation request through cocotb + Icarus and
    klt, and the planted faults its bench must refuse."""

    pytestmark = pytest.mark.simulator

    def require(self):
        missing = rc.missing_prerequisites(rc.load_request(AUTONEG_REQUEST).iverilog_version)
        if missing:
            pytest.skip("; ".join(missing))

    def test_the_committed_autoneg_request_runs_clean(self, tmp_path):
        self.require()
        work = tmp_path / "run"
        assert rc.main(["--request", str(AUTONEG_REQUEST), "--build-dir", str(work), "--test-dir", str(work)]) == 0
        report = rc.parse_results(work / "results.xml")
        assert report.passed == len(AUTONEG_TESTCASES) and report.failed == 0 and report.skipped == 0
        assert [name.split("::")[1] for name, _ in report.tests] == AUTONEG_TESTCASES
        assert (work / "sim.vvp").is_file() and (work / "results.xml").is_file()

    @pytest.mark.parametrize(
        "stage, needle, fault, failing, message", AUTONEG_PLANTED_FAULTS,
        ids=[fault[0] for fault in AUTONEG_PLANTED_FAULTS],
    )
    def test_a_planted_fault_in_the_autoneg_block_fails_the_bench(
        self, tmp_path, capfd, stage, needle, fault, failing, message,
    ):
        """A temporary mutation of the match count, the priority order, the
        data pulse positions or the start of parallel detection makes the
        runner exit 1 with exactly the
        tests that look at that behaviour failing on a comparison with the
        model or a literal, and the rest passing."""
        self.require()
        rtl = AUTONEG_RTL.read_text()
        assert rtl.count(needle) == 1, f"the {stage} mutation no longer applies"
        mutated = tmp_path / "eth_autoneg.v"
        mutated.write_text(rtl.replace(needle, fault))
        code, report, out = line_report(tmp_path, write_substituted_request(
            tmp_path, AUTONEG_REQUEST, AUTONEG_RTL, mutated, "test_autoneg.py", "autoneg_model.py", "mdio_model.py"), capfd)
        assert code == 1
        assert sorted(name.split("::")[1] for name, status in report.tests if status == "failed") == sorted(failing)
        assert sorted(name.split("::")[1] for name, status in report.tests if status == "passed") == sorted(
            set(AUTONEG_TESTCASES) - set(failing)
        )
        assert message in out, out[-3000:]
        assert report.skipped == 0

    def test_the_clean_autoneg_rtl_passes_where_the_mutations_fail(self, tmp_path, capfd):
        """The same scratch path with the unmodified RTL: exit 0, every
        comparison passes -- the mutations, not the harness, cause the
        failures above."""
        self.require()
        code, report, _ = line_report(tmp_path, write_substituted_request(
            tmp_path, AUTONEG_REQUEST, AUTONEG_RTL, AUTONEG_RTL, "test_autoneg.py", "autoneg_model.py", "mdio_model.py"), capfd)
        assert code == 0 and report.passed == len(AUTONEG_TESTCASES) and report.failed == 0

    def test_the_autoneg_request_also_passes_through_klt(self, tmp_path):
        self.require()
        klt = shutil.which("klt")
        if klt is None:
            pytest.skip("klt is not on PATH")
        proc = subprocess.run(
            [klt, "functional-verification", str(AUTONEG_REQUEST), "--format", "json", "-o", str(tmp_path / "klt")],
            capture_output=True, text=True, check=False, timeout=1800,
        )
        assert proc.returncode == 0, proc.stderr[-2000:]
        report = json.loads(proc.stdout)
        assert report["status"] == "pass"
        assert (report["passed_count"], report["failed_count"], report["skipped_count"]) == (len(AUTONEG_TESTCASES), 0, 0)
        assert report["hdl_toplevel"] == "autoneg_tb" and report["testbench"] == "test_autoneg"
        assert report["environment"]["random_seed"] == 20261223
        assert report["environment"]["engine_version"] == "13.0"


RMII_REQUEST = VERIFICATION / "request-rmii.json"
RMII_RTL = REPO_ROOT / "rtl" / "eth_rmii.v"
RMII_WRAPPER = VERIFICATION / "rmii_tb.v"
RMII_MODULES = ("test_rmii.py", "rmii_model.py", "pcs_line_model.py", "pcs_code_groups.py",
                "eth_10baset_model.py")
RMII_TX_100 = "test_tx_100_matches_the_golden_model_through_the_line_loopback"
RMII_TX_100_END = "test_tx_100_keeps_the_end_marker_in_a_full_buffer"
RMII_TX_10 = "test_tx_10_matches_the_golden_model_at_the_far_phy"
RMII_SPEED_CHANGE = "test_first_frame_after_each_speed_change"
RMII_ELASTICITY_100_PLUS = "test_rx_elasticity_100_at_plus_100_ppm"
RMII_ELASTICITY_100_MINUS = "test_rx_elasticity_100_at_minus_100_ppm"
RMII_ELASTICITY_10_PLUS = "test_rx_elasticity_10_at_plus_100_ppm"
RMII_ELASTICITY_10_MINUS = "test_rx_elasticity_10_at_minus_100_ppm"
RMII_SHIFTED_EPOCHS = "test_ideal_cdr_delivers_all_symbols_at_shifted_epochs"
RMII_WRITER_STAGE = "test_rx_100_entry_reaches_the_buffer_one_line_clock_after_the_writer"
RMII_IPG = "test_receive_interpacket_spacing_at_both_speeds"
RMII_EMBEDDED_SFD = "test_manchester_error_ignores_embedded_preamble_until_carrier_loss"
RMII_TOGGLE = "test_crs_dv_toggles_after_carrier_loss_at_both_speeds"
RMII_FIFO_WRAP = "test_fifo_full_after_wrap_preserves_unread_entries"
RMII_OVERFLOW = "test_single_receive_overflow_crosses_to_ref_clk_at_both_speeds"
RMII_SHORT_10 = "test_short_10_mbps_frame_bridges_squelch_loss_before_playout"
RMII_CARRIER_ONLY = "test_carrier_without_decoded_data_at_both_speeds"
RMII_BAD_ESD = "test_malformed_esd_corrupts_a_frame_with_valid_fcs"
RMII_RX_ER = "test_rx_er_reports_coding_errors_at_both_speeds"
RMII_RESET = "test_reset_clears_the_rmii_outputs"
RMII_TESTCASES = [
    RMII_SHIFTED_EPOCHS,
    RMII_TX_100,
    RMII_TX_100_END,
    RMII_TX_10,
    RMII_SPEED_CHANGE,
    RMII_ELASTICITY_100_PLUS,
    RMII_ELASTICITY_100_MINUS,
    RMII_ELASTICITY_10_PLUS,
    RMII_ELASTICITY_10_MINUS,
    RMII_IPG,
    RMII_TOGGLE,
    RMII_FIFO_WRAP,
    RMII_WRITER_STAGE,
    RMII_OVERFLOW,
    RMII_SHORT_10,
    RMII_CARRIER_ONLY,
    RMII_BAD_ESD,
    RMII_EMBEDDED_SFD,
    RMII_RX_ER,
    RMII_RESET,
]
#: every test that compares 100 Mb/s receive data with the model: a 4-entry
#: 100 Mb/s buffer fails them all, the rate-offset tests with the rest
RMII_RECEIVE_100 = [
    RMII_TX_100, RMII_ELASTICITY_100_PLUS, RMII_ELASTICITY_100_MINUS,
    RMII_SHIFTED_EPOCHS, RMII_IPG, RMII_TOGGLE, RMII_BAD_ESD, RMII_RX_ER,
]
#: every test that compares 10 Mb/s receive data with the model: a 16-entry
#: 10 Mb/s buffer cannot hold the 32 pairs the regenerated preamble lets arrive
RMII_RECEIVE_10 = [RMII_ELASTICITY_10_PLUS, RMII_ELASTICITY_10_MINUS, RMII_IPG, RMII_TOGGLE,
                   RMII_EMBEDDED_SFD, RMII_RX_ER]
#: (fault, file, text to replace, planted fault, tests that fail)
RMII_PLANTED_FAULTS = [
    ("rxd bits swapped on the 100 Mb/s receive path", RMII_RTL,
     "      rxd    <= mode100 ? rxd100 : rxd10;",
     "      rxd    <= mode100 ? {rxd100[0], rxd100[1]} : rxd10;",
     [*RMII_RECEIVE_100, RMII_CARRIER_ONLY]),
    ("the 100 Mb/s receive buffer cut below what it needs", RMII_WRAPPER,
     "    parameter integer RX100_DEPTH     = 8,",
     "    parameter integer RX100_DEPTH     = 4,",
     # The writer-stage test watches this buffer's writes, which a full
     # buffer refuses.
     [*RMII_RECEIVE_100, RMII_WRITER_STAGE]),
    ("the 10 Mb/s receive buffer cut below what it needs", RMII_WRAPPER,
     "    parameter integer RX10_DEPTH      = 64\n",
     "    parameter integer RX10_DEPTH      = 16\n",
     RMII_RECEIVE_10),
    ("the 10 Mb/s transmit path offers bit 0 twice", RMII_RTL,
     "            tx10_din  <= {K_DATA, txd[1]};",
     "            tx10_din  <= {K_DATA, txd[0]};",
     [RMII_TX_10, RMII_SPEED_CHANGE]),
]


class TestRmiiRegressions:
    """The RMII request through cocotb + Icarus and klt, and the planted
    faults its bench must refuse."""

    pytestmark = pytest.mark.simulator

    def require(self):
        missing = rc.missing_prerequisites(rc.load_request(RMII_REQUEST).iverilog_version)
        if missing:
            pytest.skip("; ".join(missing))

    def test_the_committed_rmii_request_runs_clean(self, tmp_path):
        self.require()
        work = tmp_path / "run"
        assert rc.main(["--request", str(RMII_REQUEST), "--build-dir", str(work), "--test-dir", str(work)]) == 0
        report = rc.parse_results(work / "results.xml")
        assert report.passed == len(RMII_TESTCASES) and report.failed == 0 and report.skipped == 0
        assert [name.split("::")[1] for name, _ in report.tests] == RMII_TESTCASES
        assert (work / "sim.vvp").is_file() and (work / "results.xml").is_file()

    @pytest.mark.parametrize(
        "fault, source, needle, planted, failing", RMII_PLANTED_FAULTS,
        ids=[fault[0] for fault in RMII_PLANTED_FAULTS],
    )
    def test_a_planted_fault_in_the_rmii_path_fails_the_bench(
        self, tmp_path, capfd, fault, source, needle, planted, failing,
    ):
        """A swapped rxd pair on the 100 Mb/s receive path, a receive buffer
        cut at either speed (the negative control of the row 21 rate-offset
        tests) or a 10 Mb/s transmit bit offered twice makes the runner exit
        1 with exactly the tests that look at that behaviour failing, and
        the rest passing."""
        self.require()
        text = source.read_text()
        assert text.count(needle) == 1, f"the {fault} mutation no longer applies"
        mutated = tmp_path / source.name
        mutated.write_text(text.replace(needle, planted))
        code, report, out = line_report(tmp_path, write_substituted_request(
            tmp_path, RMII_REQUEST, source, mutated, *RMII_MODULES), capfd)
        assert code == 1
        assert sorted(name.split("::")[1] for name, status in report.tests if status == "failed") == sorted(failing)
        assert sorted(name.split("::")[1] for name, status in report.tests if status == "passed") == sorted(
            set(RMII_TESTCASES) - set(failing)
        )
        assert report.skipped == 0, out[-3000:]

    def test_the_clean_rmii_rtl_passes_where_the_mutations_fail(self, tmp_path, capfd):
        """The same scratch path with the unmodified RTL and wrapper: exit 0,
        every test passes -- the mutations, not the harness, cause the
        failures above."""
        self.require()
        code, report, _ = line_report(tmp_path, write_substituted_request(
            tmp_path, RMII_REQUEST, RMII_RTL, RMII_RTL, *RMII_MODULES), capfd)
        assert code == 0 and report.passed == len(RMII_TESTCASES) and report.failed == 0

    def test_the_rmii_request_also_passes_through_klt(self, tmp_path):
        self.require()
        klt = shutil.which("klt")
        if klt is None:
            pytest.skip("klt is not on PATH")
        proc = subprocess.run(
            [klt, "functional-verification", str(RMII_REQUEST), "--format", "json", "-o", str(tmp_path / "klt")],
            capture_output=True, text=True, check=False, timeout=1800,
        )
        assert proc.returncode == 0, proc.stderr[-2000:]
        report = json.loads(proc.stdout)
        assert report["status"] == "pass"
        assert (report["passed_count"], report["failed_count"], report["skipped_count"]) == (len(RMII_TESTCASES), 0, 0)
        assert report["hdl_toplevel"] == "rmii_tb" and report["testbench"] == "test_rmii"
        assert report["environment"]["random_seed"] == 20261227
        assert report["environment"]["engine_version"] == "13.0"


TOP_REQUEST = VERIFICATION / "request-top.json"
TOP_RTL = REPO_ROOT / "rtl" / "eth_10_100_top.v"
TOP_TRIM_RTL = REPO_ROOT / "rtl" / "eth_tx_trim.v"
TOP_AUTONEG_RTL = AUTONEG_RTL
TOP_WRAPPER = VERIFICATION / "eth_top_tb.v"
#: the request's RTL sources in their order
TOP_RTL_SOURCES = ("eth_10_100_top.v", "eth_tx_trim.v", "eth_mdio.v", "eth_autoneg.v", "eth_rmii.v",
                   "eth_100basetx_line.v", "eth_100basetx_cdr.v", "eth_10baset.v", "eth_10baset_squelch.v",
                   "eth_signal_detect.v")
TOP_MODULES = ("test_top.py", "autoneg_model.py", "mdio_model.py", "rmii_model.py")
TOP_DISABLED_100 = "test_tx_stays_disabled_until_the_trim_codes_are_committed"
TOP_FIRST_NLP = "test_the_first_10base_t_emission_is_a_whole_link_pulse"
TOP_FIRST_BURST = "test_the_first_fast_link_pulse_burst_is_whole"
TOP_INTERRUPTED = "test_interrupted_provisioning_and_reset_clear_the_committed_state"
TOP_ONE_EDGE_RESET = "test_a_one_edge_reset_reaches_the_cdr_with_the_rmii_writer"
TOP_REFERENCE = "test_reference_startup_gates_the_transmitter"
TOP_LINK_100 = "test_100_link_passes_frames_both_ways_over_rmii"
TOP_LINK_10 = "test_10_link_passes_frames_both_ways_over_rmii"
TOP_TESTCASES = [
    TOP_DISABLED_100, TOP_FIRST_NLP, TOP_FIRST_BURST, TOP_INTERRUPTED,
    TOP_ONE_EDGE_RESET, TOP_REFERENCE, TOP_LINK_100, TOP_LINK_10,
]
#: every test that checks the line quiet while the trim pair is not committed
#: or the reference not ready: the issue's TX-disabled check
TOP_TX_DISABLED = [TOP_DISABLED_100, TOP_FIRST_NLP, TOP_FIRST_BURST, TOP_INTERRUPTED, TOP_REFERENCE]
#: (fault, file, text to replace, planted fault, tests that fail)
TOP_PLANTED_FAULTS = [
    ("the provisioning gate removed from the top", TOP_RTL,
     "      tx_enable_r <= committed && ref_ready_s[1];",
     "      tx_enable_r <= 1'b1;",
     TOP_TX_DISABLED),
    ("a commit taken without both codes written", TOP_TRIM_RTL,
     "  wire commit_ok   = !committed_r && written_100 && written_10;",
     "  wire commit_ok   = !committed_r;",
     [TOP_DISABLED_100, TOP_INTERRUPTED]),
    ("the fast link pulse generator not held while TX is disabled", TOP_AUTONEG_RTL,
     "  wire tx_on  = tx_enable && ((an_state == S_ABILITY)",
     "  wire tx_on  = ((an_state == S_ABILITY)",
     [TOP_FIRST_BURST]),
]


class TestTopRequest:
    """Hermetic: the integrated top's request names the committed RTL."""

    def test_the_committed_top_request_loads_and_points_at_real_files(self):
        request = rc.load_request(TOP_REQUEST)
        assert request.path == TOP_REQUEST.resolve()
        assert request.sources == tuple((REPO_ROOT / "rtl" / name).resolve() for name in TOP_RTL_SOURCES) + (TOP_WRAPPER.resolve(),)
        assert request.hdl_toplevel == "eth_top_tb" and request.test_module == "test_top" and request.testcase is None
        assert request.timescale == ("1ns", "1ps") and request.random_seed == 20261227
        assert request.iverilog_version == "13.0"
        for name in TOP_MODULES:
            assert (request.base_dir / name).is_file(), name
        top = TOP_RTL.read_text()
        assert re.search(r"^module eth_10_100_top #?\(", top, re.M)
        # No default for the identity: the top exposes the slave's two parameters.
        assert re.search(r"parameter\s+\[4:0\]\s+PHY_ADDR\s*,", top) and re.search(r"parameter\s+\[31:0\]\s+PHY_ID\s*,", top)
        assert "TRISTATE_PAD (0)" in top, "the top must hand the pad its tristate"
        # The synthesis request names the same RTL files as the top's bench.
        synthesis = json.loads((REPO_ROOT / "flow" / "request-synth.json").read_text())
        assert [Path(source).name for source in synthesis["sources"]] == list(TOP_RTL_SOURCES)
        assert synthesis["hdl_toplevel"] == "eth_10_100_top"


@pytest.mark.parametrize("bench, registered", [
    ("test_rmii.py", RMII_TESTCASES),
    ("test_top.py", TOP_TESTCASES),
], ids=["rmii", "top"])
def test_every_bench_test_is_known_to_the_regressions(bench, registered):
    names = [
        node.name for node in ast.parse((VERIFICATION / bench).read_text()).body
        if isinstance(node, ast.AsyncFunctionDef) and any(
            ast.unparse(decorator.func if isinstance(decorator, ast.Call) else decorator) == "cocotb.test"
            for decorator in node.decorator_list
        )
    ]
    assert names == registered


class TestTopRegressions:
    """The integrated top's request through cocotb + Icarus and klt, and
    the planted faults its bench must refuse, the provisioning gate among
    them (the negative control issue #51 names)."""

    pytestmark = pytest.mark.simulator

    def require(self):
        missing = rc.missing_prerequisites(rc.load_request(TOP_REQUEST).iverilog_version)
        if missing:
            pytest.skip("; ".join(missing))

    def test_the_committed_top_request_runs_clean(self, tmp_path):
        self.require()
        work = tmp_path / "run"
        assert rc.main(["--request", str(TOP_REQUEST), "--build-dir", str(work), "--test-dir", str(work)]) == 0
        report = rc.parse_results(work / "results.xml")
        assert report.passed == len(TOP_TESTCASES) and report.failed == 0 and report.skipped == 0
        assert [name.split("::")[1] for name, _ in report.tests] == TOP_TESTCASES

    @pytest.mark.parametrize(
        "fault, source, needle, planted, failing", TOP_PLANTED_FAULTS,
        ids=[fault[0] for fault in TOP_PLANTED_FAULTS],
    )
    def test_a_planted_fault_fails_the_top_bench(self, tmp_path, capfd, fault, source, needle, planted, failing):
        """A top with the provisioning gate removed fails exactly the
        TX-disabled tests and still links; a commit taken without both codes,
        or a burst generator not held, fails the tests that look at that
        behaviour; every other test passes."""
        self.require()
        text = source.read_text()
        assert text.count(needle) == 1, f"the {fault} mutation no longer applies"
        mutated = tmp_path / source.name
        mutated.write_text(text.replace(needle, planted))
        code, report, out = line_report(tmp_path, write_substituted_request(
            tmp_path, TOP_REQUEST, source, mutated, *TOP_MODULES), capfd)
        assert code == 1
        assert sorted(name.split("::")[1] for name, status in report.tests if status == "failed") == sorted(failing)
        assert sorted(name.split("::")[1] for name, status in report.tests if status == "passed") == sorted(
            set(TOP_TESTCASES) - set(failing)
        )
        assert report.skipped == 0, out[-3000:]

    def test_the_clean_top_rtl_passes_where_the_mutations_fail(self, tmp_path, capfd):
        self.require()
        code, report, _ = line_report(tmp_path, write_substituted_request(
            tmp_path, TOP_REQUEST, TOP_RTL, TOP_RTL, *TOP_MODULES), capfd)
        assert code == 0 and report.passed == len(TOP_TESTCASES) and report.failed == 0

    def test_the_top_request_also_passes_through_klt(self, tmp_path):
        self.require()
        klt = shutil.which("klt")
        if klt is None:
            pytest.skip("klt is not on PATH")
        proc = subprocess.run(
            [klt, "functional-verification", str(TOP_REQUEST), "--format", "json", "-o", str(tmp_path / "klt")],
            capture_output=True, text=True, check=False, timeout=1800,
        )
        assert proc.returncode == 0, proc.stderr[-2000:]
        report = json.loads(proc.stdout)
        assert report["status"] == "pass"
        assert (report["passed_count"], report["failed_count"], report["skipped_count"]) == (len(TOP_TESTCASES), 0, 0)
        assert report["hdl_toplevel"] == "eth_top_tb" and report["testbench"] == "test_top"
        assert report["environment"]["random_seed"] == 20261227
        assert report["environment"]["engine_version"] == "13.0"
