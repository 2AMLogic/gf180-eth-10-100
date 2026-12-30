"""Run every committed cocotb request the way CI must: a skip is a failure.

    python3 tools/run_cocotb_ci.py [--request PATH ...] [--negative-control]
                                   [--planted-faults] [--icarus-tests]

For each ``verification/request-*.json`` that git tracks (or for the
requests named), run ``verification/run_cocotb.py`` with its own build and
test directory under ``verification/_build/`` and print its verdict.

Exit status: ``0`` when every request ran at least one test and every
executed test passed; ``1`` when any request failed, could not run, or
skipped -- ``run_cocotb.py`` exits 77 when ``iverilog``, ``cocotb`` or the
pinned compiler version is missing, and a bench that never ran must not
leave the job green; ``2`` when the requests could not be listed.

``--negative-control`` runs the same requests over a broken copy of the
tree (``rtl/eth_rmii.v`` with the rxd bits of the 100 Mb/s receive path
swapped) and expects the two benches that compare 100 Mb/s RMII receive
data to refuse the swapped di-bit -- the RMII loopback comparison
(``request-rmii.json``) and the integrated top's 100 Mb/s link
(``request-top.json``, issue #51) -- and the other requests to pass. Exit
``0`` when they do, ``1`` otherwise.

``--planted-faults`` then runs the planted-fault regressions of
``verification/tests/test_run_cocotb.py`` (marker ``simulator``): each
plants one fault in the RTL or the test-only top and requires its bench to
fail on exactly the tests that look at that behaviour, with the clean tree
passing the same scratch path. The exit is ``1`` when any of them is
skipped -- a missing prerequisite skips them, as it skips a request. The
``klt`` pass-through tests are left out, as they need ``klt``.

``--icarus-tests`` then runs the unit tests of ``sim/tests`` marked
``iverilog`` -- the row 15 benches' committed-equals-generated guard and
the encoder checks, which the unit-test job skips for want of Icarus -- in
the job that has it, and requires each to run and pass: the exit is ``1``
when any is skipped, as it is for a request.

Standard library only; the interpreter running this script needs ``cocotb``
and the simulator on PATH for ``--planted-faults``, and ``pytest`` for
either pytest option.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "verification" / "run_cocotb.py"
REQUEST_GLOB = "verification/request-*.json"
SKIP_EXIT = 77
BUILD_ROOT = ROOT / "verification" / "_build" / "ci"
#: (file, text to replace, planted fault): a single flipped di-bit on the
#: 100 Mb/s receive path, which the bench's data comparison must refuse.
BROKEN = ("rtl/eth_rmii.v",
          "      rxd    <= mode100 ? rxd100 : rxd10;",
          "      rxd    <= mode100 ? {rxd100[0], rxd100[1]} : rxd10;")
BROKEN_REQUEST = "request-rmii.json"
#: The top bench's comparison the same fault must refuse (issue #51): its
#: 100 Mb/s link test, on the mismatch marker test_top.py puts in every
#: frame decode failure, while its TX-disabled tests, which look at the
#: transmit side only, keep passing. Its 10BASE-TX link test may fail too:
#: the swap turns the false-carrier indication (RXD 10) into a preamble
#: di-bit, which that test's quiet check refuses.
TOP_REQUEST = "request-top.json"
TOP_TESTCASE = ("test_top", "test_100_link_passes_frames_both_ways_over_rmii")
TOP_MISMATCH = "RMII frame mismatch"
TOP_QUIET_TESTS = (
    "test_tx_stays_disabled_until_the_trim_codes_are_committed",
    "test_the_first_10base_t_emission_is_a_whole_link_pulse",
    "test_the_first_fast_link_pulse_burst_is_whole",
    "test_interrupted_provisioning_and_reset_clear_the_committed_state",
    "test_reference_startup_gates_the_transmitter",
)


def committed_requests(root: Path = ROOT) -> list[Path]:
    """The request files git tracks under ``root``, sorted by name."""
    listing = subprocess.run(["git", "-C", str(root), "ls-files", REQUEST_GLOB],
                             capture_output=True, text=True, check=False)
    if listing.returncode != 0:
        print(f"error: cannot list {REQUEST_GLOB} under {root}: {listing.stderr.strip()}", file=sys.stderr)
        return []
    requests = [root / line for line in listing.stdout.split("\n") if line.strip()]
    for request in requests:
        if not request.is_file():
            print(f"error: {request} is tracked but missing", file=sys.stderr)
            return []
    return requests


def run_request(request: Path, build_root: Path) -> int:
    """Run ``request`` through the runner in its own directory; its exit code."""
    work = build_root / request.stem
    # A failed build must never leave the previous run's results available.
    if work.exists():
        shutil.rmtree(work)
    proc = subprocess.run(
        [sys.executable, str(RUNNER), "--request", str(request),
         "--build-dir", str(work), "--test-dir", str(work)],
        capture_output=True, text=True, errors="replace", check=False,
    )
    print(f"--- {request.name}: exit {proc.returncode}")
    output = (proc.stdout + proc.stderr).rstrip()
    if output:
        print(output)
    return proc.returncode


def broken_tree(destination: Path) -> Path:
    """A copy of ``rtl/`` and of ``verification/``'s requests, testbenches,
    testbench tops and models under ``destination``, with the fault planted."""
    shutil.copytree(ROOT / "rtl", destination / "rtl")
    verification = destination / "verification"
    verification.mkdir()
    for pattern in ("request-*.json", "*.py", "*_tb.v"):
        for source in (ROOT / "verification").glob(pattern):
            shutil.copy(source, verification / source.name)
    source, needle, fault = BROKEN
    text = (destination / source).read_text()
    if text.count(needle) != 1:
        raise RuntimeError(f"the negative control no longer applies: {needle!r} occurs {text.count(needle)} times in {source}")
    (destination / source).write_text(text.replace(needle, fault))
    return destination


def detected_swap(results: Path) -> bool:
    """Require the loopback's RXD comparison, not just a nonzero runner exit."""
    try:
        root = ET.parse(results).getroot()
    except (OSError, ET.ParseError):
        return False
    if root.find(".//error") is not None or root.find(".//skipped") is not None:
        return False
    case = root.find(".//testcase[@classname='test_rmii']"
                     "[@name='test_tx_100_matches_the_golden_model_through_the_line_loopback']")
    if case is None:
        return False
    failure = case.find("failure[@type='AssertionError']")
    # Swapping the first 01 of the regenerated preamble produces 10.
    return failure is not None and "RXD mismatch at slot 0: 2 vs 1" in failure.get("message", "")


def detected_top_swap(results: Path) -> bool:
    """Require the top bench's 100 Mb/s link comparison, not just a nonzero
    runner exit: the 100 Mb/s receive path is what the fault swaps, so its
    link test fails on the frame mismatch marker while the TX-disabled
    tests, on the transmit side, still pass."""
    try:
        root = ET.parse(results).getroot()
    except (OSError, ET.ParseError):
        return False
    if root.find(".//error") is not None or root.find(".//skipped") is not None:
        return False
    module, name = TOP_TESTCASE
    cases = root.findall(f".//testcase[@classname='{module}']")
    failed = {case.get("name") for case in cases if case.find("failure") is not None}
    if not set(TOP_QUIET_TESTS) <= {case.get("name") for case in cases} or failed & set(TOP_QUIET_TESTS):
        return False
    case = next((case for case in cases if case.get("name") == name), None)
    failure = case.find("failure[@type='AssertionError']") if case is not None else None
    return failure is not None and TOP_MISMATCH in failure.get("message", "")


#: The requests a broken copy of the tree must make fail, each with the
#: check that its own bench refused the fault. Only those present in the
#: run are expected.
EXPECTED_FAILURES = {BROKEN_REQUEST: detected_swap, TOP_REQUEST: detected_top_swap}
#: The planted-fault regressions (``-m simulator``) and the report they
#: write; the ``klt`` pass-through tests of the same module are deselected.
REGRESSIONS = ROOT / "verification" / "tests" / "test_run_cocotb.py"
PLANTED_FAULTS = ("-m", "simulator", "-k", "not passes_through_klt")
PLANTED_FAULTS_DIR = BUILD_ROOT / "planted-faults"
#: The unit tests of ``sim/tests`` that need Icarus (``-m iverilog``): the
#: row 15 benches' committed-equals-generated guard and the encoder checks.
#: The unit-test job installs no Icarus and skips them; this job has it, and
#: here a skip is a failure, as a request's is (issue #160).
ICARUS_TESTS = ROOT / "sim" / "tests"
ICARUS_SELECTION = ("-m", "iverilog")
ICARUS_TESTS_DIR = BUILD_ROOT / "icarus-tests"


def summarize(verdicts: dict[str, int], expecting_failure, build_root: Path = BUILD_ROOT) -> int:
    """Print one line per request and the job's verdict.
    ``expecting_failure`` names the request(s) that must fail -- None when
    every one must pass -- and each is held to its own detection; a name
    with none in ``EXPECTED_FAILURES`` raises ``KeyError``."""
    if expecting_failure is None:
        expecting = {}
    elif isinstance(expecting_failure, str):
        expecting = {expecting_failure: EXPECTED_FAILURES[expecting_failure]}
    else:
        expecting = {name: EXPECTED_FAILURES[name] for name in expecting_failure}
    bad = 0
    for name, detect in expecting.items():
        if name not in verdicts:
            print(f"{name}: MISSING (negative control did not run)")
            bad += 1
    for name, code in verdicts.items():
        if name in expecting:
            detected = code == 1 and expecting[name](build_root / Path(name).stem / "results.xml")
            verdict = "detected swapped RXD" if detected else "MISSING expected RXD comparison failure"
            bad += not detected
        else:
            verdict = {0: "pass"}.get(code, "FAIL" if code != SKIP_EXIT else "SKIPPED (a skip is a failure in CI)")
            bad += code != 0
        print(f"{name}: {verdict}")
    print("cocotb benches: OK" if not bad else f"cocotb benches: FAIL ({bad} finding{'s' if bad != 1 else ''})")
    return 1 if bad else 0


def report_verdict(report: Path, label: str) -> int:
    """Print the verdict of a pytest run from its junit ``report``, ``label``
    naming it in what is printed: ``0`` when at least one test ran and none
    was skipped, failed or errored; ``1`` otherwise, naming each."""
    try:
        root = ET.parse(report).getroot()
    except (OSError, ET.ParseError):
        print(f"{label}: FAIL (no report: pytest did not run)")
        return 1
    cases = root.findall(".//testcase")
    bad = {case.get("name") for case in cases
           if any(case.find(tag) is not None for tag in ("skipped", "failure", "error"))}
    for name in sorted(bad):
        print(f"{label}: {name}: FAIL (skipped, failed or errored)")
    if not cases:
        print(f"{label}: FAIL (no test ran)")
        return 1
    print(f"{label}: OK ({len(cases)} passed)" if not bad
          else f"{label}: FAIL ({len(bad)} of {len(cases)} skipped, failed or errored)")
    return 1 if bad else 0


def pytest_run(selection: tuple[str, ...], target: Path, work: Path, label: str) -> int:
    """Run pytest over ``target`` with ``selection`` (its ``-m`` and ``-k``
    arguments) under ``work`` from the repository root, print its output and
    return :func:`report_verdict` on the report it writes."""
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *selection,
         f"--junitxml={work / 'results.xml'}", str(target)],
        cwd=ROOT, capture_output=True, text=True, errors="replace", check=False,
    )
    output = (proc.stdout + proc.stderr).rstrip()
    if output:
        print(output)
    return report_verdict(work / "results.xml", label)


def planted_faults(work: Path = PLANTED_FAULTS_DIR) -> int:
    """Run the planted-fault regressions under ``work``; their verdict."""
    return pytest_run(PLANTED_FAULTS, REGRESSIONS, work, "planted faults")


def icarus_tests(work: Path = ICARUS_TESTS_DIR) -> int:
    """Run the Icarus-gated unit tests of ``sim/tests`` under ``work``; their
    verdict."""
    return pytest_run(ICARUS_SELECTION, ICARUS_TESTS, work, "icarus tests")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--request", action="append", type=Path, default=[],
                        help="a request to run instead of every committed one (repeatable)")
    parser.add_argument("--negative-control", action="store_true",
                        help="run over a broken copy of the tree and expect the RMII request to fail")
    parser.add_argument("--planted-faults", action="store_true",
                        help="also run the planted-fault regressions of verification/tests/test_run_cocotb.py "
                             "(a skip is a failure)")
    parser.add_argument("--icarus-tests", action="store_true",
                        help="also run the unit tests of sim/tests marked iverilog (a skip is a failure)")
    args = parser.parse_args(argv)

    requests = args.request or committed_requests()
    if not requests:
        return 2
    if args.negative_control:
        if any(request.resolve().parent != ROOT / "verification" or not request.is_file()
               for request in requests):
            print("error: negative control requires requests under verification/", file=sys.stderr)
            return 2
        with tempfile.TemporaryDirectory(prefix="gf180-eth-broken-") as scratch:
            try:
                tree = broken_tree(Path(scratch))
            except (OSError, RuntimeError) as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 1
            # Always use the copied requests so their sources resolve to
            # the mutated tree, even when CI selects just the RMII bench.
            verdicts = {request.name: run_request(tree / "verification" / request.name, BUILD_ROOT)
                        for request in requests}
        expecting = [name for name in EXPECTED_FAILURES if name in verdicts]
    else:
        verdicts = {request.name: run_request(request, BUILD_ROOT) for request in requests}
        expecting = None
    code = summarize(verdicts, expecting, BUILD_ROOT)
    if args.planted_faults:
        code = planted_faults() or code
    if args.icarus_tests:
        code = icarus_tests() or code
    return code


if __name__ == "__main__":
    sys.exit(main())
