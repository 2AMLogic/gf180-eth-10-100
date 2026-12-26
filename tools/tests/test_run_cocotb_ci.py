"""Verdicts for the CI runner's negative control."""

import pytest

from tools.run_cocotb_ci import BROKEN_REQUEST, SKIP_EXIT, summarize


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
