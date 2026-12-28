"""The ideal TX line driver benches (issue #48): the committed fragments and
manifests of sim/tx-driver-{mlt3,10baset,trim} are what their generator writes,
and every output sink terminal a manifest measures keeps its D10 check.
Hermetic: no PDK, no ngspice. The real-bias twins are checked by test_bias_gen.py.
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest

SIM = Path(__file__).resolve().parents[1]
BENCHES = {"tx-driver-mlt3": "tx_driver_mlt3", "tx-driver-10baset": "tx_driver_10baset", "tx-driver-trim": "tx_driver_trim"}
SINK = re.compile(r"v(?:g[sdb]|d[sb]|sb)(100|10)([pn])_(max|min)$")


def load_generator():
    spec = importlib.util.spec_from_file_location("gen_benches_tx", SIM / "tx-line-driver" / "gen_benches.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_committed_benches_are_what_the_generator_writes(tmp_path):
    gen = load_generator()
    gen.SIM = tmp_path
    gen.main()
    written = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("testbench/*"))
    assert written == sorted(f"{exp}/testbench/{name}" for exp, stem in BENCHES.items() for name in ("tb.json", f"{stem}.spice"))
    for rel in written:
        assert (tmp_path / rel).read_text() == (SIM / rel).read_text(), f"{rel} was edited by hand; re-run sim/tx-line-driver/gen_benches.py"


@pytest.mark.parametrize(("experiment", "modes"), [("tx-driver-mlt3", ("100",)), ("tx-driver-10baset", ("10",)),
                                                  ("tx-driver-trim", ("100", "10"))])
def test_every_measured_sink_terminal_keeps_its_d10_check(experiment, modes):
    """The sinks' measurements and checks are the two halves of one probe per
    device (issue #157): each mode's sinks, p before n, twelve terminals each,
    every one of them with its check."""
    tb = json.loads((SIM / experiment / "testbench" / "tb.json").read_text())
    sinks = [k for k in tb["measure"] if SINK.match(k)]
    order = [SINK.match(k).groups()[:2] for k in sinks]
    assert len(sinks) == 24 * len(modes)
    assert order == [(m, p) for m in modes for p in "pn" for _ in range(12)]
    assert all(k in tb["checks"] for k in sinks)
