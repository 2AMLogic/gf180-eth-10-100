"""Verdicts for the CI runner's negative control."""

import pytest

from tools.run_cocotb_ci import BROKEN_REQUEST, SKIP_EXIT, summarize


@pytest.mark.parametrize(
    "rmii_exit, expected_status",
    [(None, 1), (0, 1), (SKIP_EXIT, 1), (1, 0)],
)
def test_negative_control_requires_the_rmii_request_to_fail(rmii_exit, expected_status, capsys):
    results = {"request-pcs-line.json": 0}
    if rmii_exit is not None:
        results[BROKEN_REQUEST] = rmii_exit
    assert summarize(results, BROKEN_REQUEST) == expected_status
    if rmii_exit is None:
        assert f"{BROKEN_REQUEST}: MISSING" in capsys.readouterr().out
