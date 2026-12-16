#!/usr/bin/env python3
"""Run a ``klt.functional_verification.request/1`` document with cocotb and
Icarus Verilog -- the digital harness's runner.

The request file is the same document ``klt functional-verification`` takes
(``verification/request-pcs-loopback.json``), so the sibling canary's
`klt`-driven path (``2AMLogic/gf180-usb2-phy``) and this runner cannot drift
on sources, top level or testbench module. This runner needs only Python,
``iverilog``/``vvp`` and an importable ``cocotb``: no ``klt``, no PDK. Like
``klt``, it builds and runs through cocotb's first-party ``Runner`` API and
derives the verdict from the run's own ``results.xml``, never from the
simulator's exit code.

Exit codes: ``0`` at least one test executed and every executed test passed;
``1`` a test failed, or the run could not build, elaborate or report;
``77`` skipped -- a prerequisite is missing, with the reason on stderr as a
``SKIP:`` line, so a PDK-free or tool-light CI leg stays green without
silently passing.

Usage, from the repository root::

    python3 verification/run_cocotb.py
    python3 verification/run_cocotb.py --request verification/request-pcs-loopback.json \\
        --build-dir verification/_build/pcs --test-dir verification/_build/pcs
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_REQUEST = HERE / "request-pcs-loopback.json"
REQUEST_SCHEMA = "klt.functional_verification.request/1"
DEFAULT_BUILD_DIR = HERE / "_build" / "pcs-loopback"
#: Exit status for "skipped: a prerequisite is missing" (the Autoconf ``EX_SKIP`` convention).
SKIP_EXIT = 77


class RequestError(ValueError):
    """The request document is not one this runner can execute."""


@dataclass(frozen=True)
class Request:
    path: Path
    base_dir: Path
    sources: tuple[Path, ...]
    hdl_toplevel: str
    test_module: str
    testcase: tuple[str, ...] | None
    timescale: tuple[str, str]
    random_seed: int | None
    iverilog_version: str | None = None


def _no_duplicate_keys(pairs):
    seen: dict = {}
    for key, value in pairs:
        if key in seen:
            raise RequestError(f"duplicate JSON object key {key!r}")
        seen[key] = value
    return seen


def _non_blank(doc: dict, key: str, where: str) -> str:
    value = doc.get(key)
    if not isinstance(value, str) or not value.strip():
        raise RequestError(f"{where}: {key!r} must be a non-blank string, got {value!r}")
    return value.strip()


def _iverilog_pin(entries, where: str) -> str | None:
    if entries is None:
        return None
    if not isinstance(entries, list):
        raise RequestError(f"{where}: 'requires_tools' must be an array")
    pin = None
    for index, entry in enumerate(entries):
        field = f"{where}: requires_tools[{index}]"
        if not isinstance(entry, dict) or entry.get("name") != "iverilog":
            raise RequestError(f"{field}: the standalone runner supports an iverilog requirement")
        if entry.keys() - {"name", "version"}:
            raise RequestError(f"{field}: the standalone runner supports only 'name' and 'version'")
        if entry.get("version") is not None:
            version = _non_blank(entry, "version", field)
            if pin is not None and pin != version:
                raise RequestError(f"{field}: conflicting iverilog versions {pin!r} and {version!r}")
            pin = version
    return pin


def load_request(path: str | Path = DEFAULT_REQUEST) -> Request:
    """Validate the subset of the request contract this runner consumes.

    Relative paths resolve against the request file's own directory, the
    convention ``klt functional-verification`` uses. Every violation names
    the request file and the field.
    """
    path = Path(path).resolve()
    where = str(path)
    try:
        text = path.read_text()
    except OSError as exc:
        raise RequestError(f"{where}: cannot be read: {exc}") from exc
    try:
        doc = json.loads(text, object_pairs_hook=_no_duplicate_keys)
    except ValueError as exc:
        raise RequestError(f"{where} is not valid JSON: {exc}") from exc
    if not isinstance(doc, dict):
        raise RequestError(f"{where}: the request must be a JSON object")
    if doc.get("schema") != REQUEST_SCHEMA:
        raise RequestError(
            f"{where}: 'schema' must be {REQUEST_SCHEMA!r}, got {doc.get('schema')!r}"
        )
    if doc.get("engine", "icarus") != "icarus":
        raise RequestError(f"{where}: this runner drives Icarus Verilog only, engine {doc.get('engine')!r}")
    base_dir = path.parent
    raw_sources = doc.get("sources")
    if not isinstance(raw_sources, list) or not raw_sources:
        raise RequestError(f"{where}: 'sources' must be a non-empty array of file paths")
    sources: list[Path] = []
    for index, entry in enumerate(raw_sources):
        if not isinstance(entry, str) or not entry.strip():
            raise RequestError(f"{where}: 'sources'[{index}] must be a non-blank path, got {entry!r}")
        candidate = Path(_expand(entry.strip()))
        if not candidate.is_absolute():
            candidate = Path(os.path.normpath(base_dir / candidate))
        if not candidate.is_file():
            raise RequestError(f"{where}: 'sources'[{index}] {entry!r} is not a file (resolved to {candidate})")
        sources.append(candidate)
    testbench = doc.get("testbench")
    if not isinstance(testbench, dict):
        raise RequestError(f"{where}: 'testbench' must be an object")
    module = _non_blank(testbench, "module", f"{where}: 'testbench'")
    if not (base_dir / f"{module}.py").is_file():
        raise RequestError(f"{where}: testbench module {module!r} is not {base_dir / f'{module}.py'}")
    testcase = testbench.get("testcase")
    if testcase is not None:
        if isinstance(testcase, str):
            testcase = (testcase,)
        if not isinstance(testcase, (list, tuple)) or not testcase or not all(isinstance(t, str) and t.strip() for t in testcase):
            raise RequestError(f"{where}: 'testbench.testcase' must be null, a name or an array of names")
        testcase = tuple(t.strip() for t in testcase)
    options = doc.get("options", {})
    if not isinstance(options, dict):
        raise RequestError(f"{where}: 'options' must be an object")
    timescale = options.get("timescale", ["1ns", "1ps"])
    if (
        not isinstance(timescale, list) or len(timescale) != 2
        or not all(isinstance(part, str) and part.strip() for part in timescale)
    ):
        raise RequestError(f"{where}: 'options.timescale' must be [unit, precision], got {timescale!r}")
    random_seed = options.get("random_seed")
    if random_seed is not None and (isinstance(random_seed, bool) or not isinstance(random_seed, int)):
        raise RequestError(f"{where}: 'options.random_seed' must be an integer or null, got {random_seed!r}")
    return Request(
        path=path, base_dir=base_dir, sources=tuple(sources),
        hdl_toplevel=_non_blank(doc, "hdl_toplevel", where),
        test_module=module, testcase=testcase,
        timescale=(timescale[0].strip(), timescale[1].strip()), random_seed=random_seed,
        iverilog_version=_iverilog_pin(doc.get("requires_tools"), where),
    )


def _expand(text: str) -> str:
    """Expand ``~`` and environment variables in a request path."""
    return os.path.expandvars(os.path.expanduser(text))


def missing_prerequisites(iverilog_version: str | None = None) -> list[str]:
    """Check the Icarus binaries, any requested compiler version, and cocotb."""
    missing = []
    compiler = shutil.which("iverilog")
    if compiler is None:
        missing.append("iverilog is not on PATH")
    elif iverilog_version is not None:
        try:
            probe = subprocess.run([compiler, "-V"], capture_output=True, text=True,
                                   errors="replace", timeout=10, check=True)
        except (OSError, subprocess.SubprocessError) as exc:
            missing.append(f"iverilog {iverilog_version} required, version probe failed: {exc}")
        else:
            banner = re.search(r"^Icarus Verilog version (\S+)", probe.stdout + "\n" + probe.stderr, re.MULTILINE)
            found = banner.group(1) if banner else "unknown"
            if banner is None or found != iverilog_version:
                missing.append(f"iverilog {iverilog_version} required, found {found}")
    if shutil.which("vvp") is None:
        missing.append("vvp is not on PATH")
    for module in ("cocotb", "cocotb_tools"):
        if importlib.util.find_spec(module) is None:
            missing.append(f"the {module} Python package is not importable (pip install cocotb)")
    return missing


@dataclass(frozen=True)
class Report:
    """The verdict read from a cocotb ``results.xml``."""

    tests: tuple[tuple[str, str], ...]

    @property
    def passed(self) -> int:
        return sum(1 for _, status in self.tests if status == "passed")

    @property
    def failed(self) -> int:
        return sum(1 for _, status in self.tests if status == "failed")

    @property
    def skipped(self) -> int:
        return sum(1 for _, status in self.tests if status == "skipped")

    @property
    def exit_code(self) -> int:
        """``0`` only when at least one test executed and none failed; a
        regression that registered zero tests or skipped every test is ``1``."""
        return 0 if self.passed > 0 and self.failed == 0 else 1

    def describe(self) -> str:
        lines = [f"{status:>7}  {name}" for name, status in self.tests]
        lines.append(f"{self.passed} passed, {self.failed} failed, {self.skipped} skipped")
        return "\n".join(lines)


def parse_results(xml_path: str | Path) -> Report:
    """Per-test status from a JUnit-style ``results.xml``: ``failed`` for a
    testcase holding a ``failure`` or ``error``, ``skipped`` for one holding
    ``skipped``, ``passed`` otherwise."""
    try:
        root = ET.parse(str(xml_path)).getroot()
    except (OSError, ET.ParseError) as exc:
        raise RequestError(f"{xml_path}: results.xml cannot be read: {exc}") from exc
    tests: list[tuple[str, str]] = []
    for case in root.iter("testcase"):
        name = case.get("name") or ""
        classname = case.get("classname") or ""
        label = f"{classname}::{name}" if classname else name
        if case.find("failure") is not None or case.find("error") is not None:
            tests.append((label, "failed"))
        elif case.find("skipped") is not None:
            tests.append((label, "skipped"))
        else:
            tests.append((label, "passed"))
    return Report(tuple(tests))


def run(request: Request, build_dir: Path, test_dir: Path) -> Report:
    """Build the sources with Icarus and run the testbench module through
    cocotb's ``Runner``; the report is parsed from the run's ``results.xml``."""
    try:
        from cocotb_tools.runner import get_runner
    except ImportError as exc:
        raise RequestError(f"cocotb's runner is not importable: {exc}") from exc
    build_dir = build_dir.resolve()
    test_dir = test_dir.resolve()
    build_dir.mkdir(parents=True, exist_ok=True)
    test_dir.mkdir(parents=True, exist_ok=True)
    runner = get_runner("icarus")
    runner.build(
        sources=[str(source) for source in request.sources],
        hdl_toplevel=request.hdl_toplevel,
        always=True,
        build_dir=str(build_dir),
        timescale=request.timescale,
    )
    results_xml = test_dir / "results.xml"
    original_path = list(sys.path)
    cocotb_exit = 0
    try:
        sys.path.insert(0, str(request.base_dir))
        try:
            runner.test(
                test_module=request.test_module,
                hdl_toplevel=request.hdl_toplevel,
                test_dir=str(test_dir),
                results_xml=str(results_xml),
                testcase=request.testcase,
                seed=request.random_seed,
                timescale=request.timescale,
            )
        except SystemExit as exc:
            # cocotb's Runner exits 1 when a test failed; the verdict is
            # read from the results.xml it wrote, never from that exit code.
            cocotb_exit = exc.code
    finally:
        sys.path[:] = original_path
    if not results_xml.is_file():
        raise RequestError(
            f"{results_xml}: the run produced no results.xml (cocotb exit {cocotb_exit!r}); "
            f"see the logs in {test_dir}"
        )
    return parse_results(results_xml)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="run_cocotb", description=__doc__.split("\n\n")[0])
    parser.add_argument("--request", default=str(DEFAULT_REQUEST), help="klt.functional_verification.request/1 file")
    parser.add_argument("--build-dir", default=str(DEFAULT_BUILD_DIR), help="where Icarus compiles the sources")
    parser.add_argument("--test-dir", default=None, help="where cocotb runs and writes results.xml (default: the build dir)")
    parser.add_argument("--check", action="store_true", help="validate the request and report prerequisites, run nothing")
    args = parser.parse_args(argv)

    try:
        request = load_request(args.request)
    except RequestError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    missing = missing_prerequisites(request.iverilog_version)
    if args.check:
        for line in missing:
            print(f"missing: {line}")
        print("SKIP: prerequisites missing" if missing else "ok: request valid, prerequisites present")
        return SKIP_EXIT if missing else 0
    if missing:
        print("SKIP: " + "; ".join(missing), file=sys.stderr)
        return SKIP_EXIT

    build_dir = Path(args.build_dir).resolve()
    test_dir = Path(args.test_dir).resolve() if args.test_dir else build_dir
    try:
        report = run(request, build_dir, test_dir)
    except RequestError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"error: the simulator run failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(report.describe())
    print("results.xml:", test_dir / "results.xml")
    return report.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
