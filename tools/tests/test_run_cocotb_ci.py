"""Verdicts for the CI runner's negative control and its pytest runs."""

from pathlib import Path

import pytest

from tools.run_cocotb_ci import (
    BROKEN_REQUEST, ICARUS_SELECTION, ICARUS_TESTS, PLANTED_FAULTS, REGRESSIONS, SKIP_EXIT, TOP_MISMATCH,
    TOP_QUIET_TESTS, TOP_REQUEST, TOP_TESTCASE, report_verdict, summarize,
)


@pytest.mark.parametrize("report, expected_status", [
    ('<testcase name="a"/><testcase name="b"/>', 0),
    ('<testcase name="a"><skipped type="pytest.skip" message="cocotb is missing"/></testcase>', 1),
    ('<testcase name="a"><failure type="AssertionError" message="x"/></testcase>', 1),
    ('<testcase name="a"><error message="test initialization failed"/></testcase>', 1),
    ('', 1),
    (None, 1),
])
def test_planted_faults_pass_only_when_every_test_ran(tmp_path, capsys, report, expected_status):
    """A skip counts as a failure, as it does for a request; no report or no
    test is a failure too."""
    path = tmp_path / "results.xml"
    if report is not None:
        path.write_text(f"<testsuites><testsuite>{report}</testsuite></testsuites>")
    assert report_verdict(path, "planted faults") == expected_status
    out = capsys.readouterr().out
    assert ("planted faults: OK (2 passed)" if expected_status == 0 else "planted faults: FAIL") in out


def test_planted_faults_name_the_tests_that_did_not_pass(tmp_path, capsys):
    path = tmp_path / "results.xml"
    path.write_text(
        '<testsuites><testsuite>'
        '<testcase name="test_a"><skipped type="pytest.skip" message="iverilog is not on PATH"/></testcase>'
        '<testcase name="test_b"><failure type="AssertionError" message="x"/></testcase>'
        '<testcase name="test_c"/></testsuite></testsuites>'
    )
    assert report_verdict(path, "planted faults") == 1
    out = capsys.readouterr().out
    assert "planted faults: test_a: FAIL" in out and "planted faults: test_b: FAIL" in out
    assert "planted faults: FAIL (2 of 3 skipped, failed or errored)" in out


def test_the_verdict_of_a_run_is_reported_under_its_own_name(tmp_path, capsys):
    """The Icarus-gated unit tests get the same verdict, under their name."""
    path = tmp_path / "results.xml"
    path.write_text('<testsuites><testsuite><testcase name="test_a">'
                    '<skipped type="pytest.skip" message="needs Icarus (iverilog, vvp) to run the encoder"/>'
                    '</testcase></testsuite></testsuites>')
    assert report_verdict(path, "icarus tests") == 1
    out = capsys.readouterr().out
    assert "icarus tests: test_a: FAIL (skipped, failed or errored)" in out and "icarus tests: FAIL (1 of 1" in out
    assert "planted faults" not in out


def test_the_planted_fault_run_selects_the_simulator_regressions_without_klt():
    assert REGRESSIONS.name == "test_run_cocotb.py" and REGRESSIONS.is_file()
    assert PLANTED_FAULTS[:2] == ("-m", "simulator") and "not passes_through_klt" in PLANTED_FAULTS


def test_the_icarus_run_selects_the_iverilog_tests_of_the_sim_suite():
    """The Icarus-gated unit tests are selected by their marker over the whole
    sim suite, so a test that gains the marker runs in the job that has
    Icarus without a change here."""
    assert ICARUS_TESTS.is_dir() and ICARUS_TESTS.parent.name == "sim"
    assert ICARUS_SELECTION == ("-m", "iverilog")


@pytest.mark.parametrize(
    "rmii_exit, expected_status",
    [(None, 1), (0, 1), (SKIP_EXIT, 1), (1, 1)],
)
def test_negative_control_requires_a_simulator_result(rmii_exit, expected_status, capsys, tmp_path):
    results = {"request-pcs-line.json": 0}
    if rmii_exit is not None:
        results[BROKEN_REQUEST] = rmii_exit
    assert summarize(results, BROKEN_REQUEST, tmp_path) == expected_status
    if rmii_exit is None:
        assert f"{BROKEN_REQUEST}: MISSING" in capsys.readouterr().out


@pytest.mark.parametrize("failure, expected_status", [
    ('<failure type="AssertionError" message="RXD mismatch at slot 0: 2 vs 1"/>', 0),
    ('<failure type="AssertionError" message="unexpected carrier"/>', 1),
    ('<error message="test initialization failed"/>', 1),
    ('<skipped/>', 1),
    ('<failure', 1),
])
def test_negative_control_checks_the_loopback_comparison(tmp_path, failure, expected_status):
    work = tmp_path / "request-rmii"
    work.mkdir()
    (work / "results.xml").write_text(
        '<testsuites><testsuite><testcase classname="test_rmii" '
        'name="test_tx_100_matches_the_golden_model_through_the_line_loopback">'
        f'{failure}</testcase></testsuite></testsuites>'
    )
    assert summarize({BROKEN_REQUEST: 1}, BROKEN_REQUEST, tmp_path) == expected_status


@pytest.mark.parametrize("failure, expected_status", [
    ('<failure type="AssertionError" message="the 100BASE-TX link: A to B: RMII frame mismatch at frame 0, byte 8: '
     'got 72 bytes, the model 72"/>', 0),
    ('<failure type="AssertionError" message="the 100BASE-TX link: not within 3000 us"/>', 1),
    ('<error message="test initialization failed"/>', 1),
    ('<skipped/>', 1),
])
def test_negative_control_checks_the_top_bench_link_comparison(tmp_path, failure, expected_status):
    """The integrated top's 100 Mb/s link test must refuse the swapped
    di-bit on the frame mismatch marker, and that test alone."""
    work = tmp_path / "request-top"
    work.mkdir()
    (work / "results.xml").write_text(top_results({TOP_TESTCASE[1]: failure}))
    assert summarize({TOP_REQUEST: 1}, [TOP_REQUEST], tmp_path) == expected_status


def top_results(failures: dict[str, str], *failing_quiet: str) -> str:
    """A top-bench results.xml: the 100 Mb/s link test and the 10BASE-TX
    link test as ``failures`` gives them (a failure element, or empty for a
    pass), the TX-disabled tests passing except those named."""
    def case(name: str) -> str:
        failure = failures.get(name, "")
        for quiet in failing_quiet:
            if name == quiet:
                failure = '<failure type="AssertionError" message="the 100BASE-TX driver is on"/>'
        return f'<testcase classname="test_top" name="{name}">{failure}</testcase>'
    body = case(TOP_TESTCASE[1]) + case("test_10_link_passes_frames_both_ways_over_rmii")
    body += "".join(case(name) for name in TOP_QUIET_TESTS)
    return f'<testsuites><testsuite>{body}</testsuite></testsuites>'


def test_the_10base_t_link_test_may_fail_with_the_swap_but_not_the_tx_disabled_tests(tmp_path):
    """The swapped false-carrier indication reads as a preamble di-bit, so
    the 10BASE-TX link test's quiet check fails too: that is allowed. A
    TX-disabled test failing is not the expected detection."""
    work = tmp_path / "request-top"
    work.mkdir()
    mismatch = '<failure type="AssertionError" message="x RMII frame mismatch y"/>'
    (work / "results.xml").write_text(top_results(
        {TOP_TESTCASE[1]: mismatch, "test_10_link_passes_frames_both_ways_over_rmii": '<failure type="AssertionError" message="z"/>'}))
    assert summarize({TOP_REQUEST: 1}, [TOP_REQUEST], tmp_path) == 0
    (work / "results.xml").write_text(top_results({TOP_TESTCASE[1]: mismatch}, TOP_QUIET_TESTS[0]))
    assert summarize({TOP_REQUEST: 1}, [TOP_REQUEST], tmp_path) == 1


def test_both_comparisons_are_expected_over_the_whole_tree(tmp_path, capsys):
    """Over every request, the broken tree must fail the RMII bench and the
    top bench, each on its own detection, and nothing else; a run that
    selects only one of them expects only that one."""
    work = tmp_path / Path(BROKEN_REQUEST).stem
    work.mkdir()
    (work / "results.xml").write_text(
        '<testsuites><testsuite>'
        '<testcase classname="test_rmii" name="test_tx_100_matches_the_golden_model_through_the_line_loopback">'
        '<failure type="AssertionError" message="RXD mismatch at slot 0: 2 vs 1"/></testcase></testsuite></testsuites>'
    )
    work = tmp_path / Path(TOP_REQUEST).stem
    work.mkdir()
    (work / "results.xml").write_text(top_results(
        {TOP_TESTCASE[1]: f'<failure type="AssertionError" message="{TOP_MISMATCH} at frame 0"/>'}))
    verdicts = {"request-pcs-line.json": 0, BROKEN_REQUEST: 1, TOP_REQUEST: 1}
    assert summarize(verdicts, [BROKEN_REQUEST, TOP_REQUEST], tmp_path) == 0
    out = capsys.readouterr().out
    assert out.count("detected swapped RXD") == 2 and "cocotb benches: OK" in out
    assert summarize(verdicts, [BROKEN_REQUEST], tmp_path) == 1      # the top bench fails where it should pass
    assert summarize({BROKEN_REQUEST: 1, TOP_REQUEST: 0}, [BROKEN_REQUEST], tmp_path) == 0


@pytest.mark.parametrize("expecting", ["request-unknown.json", [BROKEN_REQUEST, "request-unknown.json"]])
def test_an_unregistered_expected_failure_is_refused(tmp_path, capsys, expecting):
    with pytest.raises(KeyError, match="request-unknown.json"):
        summarize({"request-unknown.json": 1}, expecting, tmp_path)
    assert capsys.readouterr().out == ""
