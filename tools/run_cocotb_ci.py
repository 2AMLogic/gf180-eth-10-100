"""Run every committed cocotb request the way CI must: a skip is a failure.

    python3 tools/run_cocotb_ci.py [--request PATH ...] [--negative-control]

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
swapped) and expects the RMII loopback comparison to reject the swapped
preamble di-bit and the other requests to pass. Exit ``0`` when it does,
``1`` otherwise. Standard library only; the interpreter running this script
needs ``cocotb`` and the simulator on PATH.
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


def summarize(verdicts: dict[str, int], expecting_failure: str | None, build_root: Path = BUILD_ROOT) -> int:
    """Print one line per request and the job's verdict. ``expecting_failure``
    names the one request that must fail; None when every one must pass."""
    bad = 0
    if expecting_failure is not None and expecting_failure not in verdicts:
        print(f"{expecting_failure}: MISSING (negative control did not run)")
        bad += 1
    for name, code in verdicts.items():
        if expecting_failure == name:
            detected = code == 1 and detected_swap(build_root / Path(name).stem / "results.xml")
            verdict = "detected swapped RXD" if detected else "MISSING expected RXD comparison failure"
            bad += not detected
        else:
            verdict = {0: "pass"}.get(code, "FAIL" if code != SKIP_EXIT else "SKIPPED (a skip is a failure in CI)")
            bad += code != 0
        print(f"{name}: {verdict}")
    print("cocotb benches: OK" if not bad else f"cocotb benches: FAIL ({bad} finding{'s' if bad != 1 else ''})")
    return 1 if bad else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--request", action="append", type=Path, default=[],
                        help="a request to run instead of every committed one (repeatable)")
    parser.add_argument("--negative-control", action="store_true",
                        help="run over a broken copy of the tree and expect the RMII request to fail")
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
        expecting = BROKEN_REQUEST
    else:
        verdicts = {request.name: run_request(request, BUILD_ROOT) for request in requests}
        expecting = None
    return summarize(verdicts, expecting, BUILD_ROOT)


if __name__ == "__main__":
    sys.exit(main())
