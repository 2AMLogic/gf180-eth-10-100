"""Collection check for the pytest suites the CI unit-test job runs.

    python3 tools/check_test_collection.py [--root DIR] [-m MARKER] SUITE [SUITE ...]

For every SUITE (a directory relative to DIR, default: the current directory),
collect the tests the CI selection runs -- ``python -m pytest --collect-only -q
-m MARKER SUITE``, without ``-m`` when MARKER is empty -- and report the suite
unless that collection returns at least one test. A single pytest invocation
over several suites exits 0 while one of them collects nothing, so an emptied
or deselected test tree can hide behind the suites that still collect.

A suite is reported when its directory is missing, or when the collection
returns no test or ends in a pytest error. Exit status: 0 when every suite
collects, 1 when any is reported, 2 when the check could not run. Standard
library only; the interpreter running this script needs pytest.
"""

from __future__ import annotations

import argparse
import importlib.util
import subprocess
import sys
from pathlib import Path

CHECK = "collection"


def collected_node_ids(output: str) -> list[str]:
    return [line for line in output.splitlines() if ".py::" in line]


def collect(root: Path, suite: str, marker: str) -> tuple[int, list[str]]:
    command = [
        sys.executable,
        "-m",
        "pytest",
        "--collect-only",
        "-q",
        "-p",
        "no:cacheprovider",
    ]
    if marker:
        command += ["-m", marker]
    result = subprocess.run(
        [*command, suite],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode, collected_node_ids(result.stdout)


def suite_report(root: Path, suite: str, marker: str) -> tuple[int, str | None]:
    if not (root / suite).is_dir():
        return 0, "suite directory is missing"
    status, node_ids = collect(root, suite, marker)
    if status == 0 and node_ids:
        return len(node_ids), None
    what = f"collected {len(node_ids)} tests" if node_ids else "collected no tests"
    return len(node_ids), f"{what}; pytest --collect-only exited {status}"


def plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'s' if count != 1 else ''}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--root",
        type=Path,
        default=Path.cwd(),
        help="directory the suites are relative to (default: the current directory)",
    )
    parser.add_argument(
        "-m",
        "--marker",
        default="",
        help="pytest -m expression of the CI selection (default: every test)",
    )
    parser.add_argument(
        "suites",
        nargs="+",
        metavar="SUITE",
        help="directory holding a pytest suite",
    )
    args = parser.parse_args(argv)
    if importlib.util.find_spec("pytest") is None:
        print(f"error: pytest is not installed for {sys.executable}", file=sys.stderr)
        return 2
    findings = 0
    for suite in args.suites:
        count, problem = suite_report(args.root, suite, args.marker)
        if problem is None:
            print(f"{suite}: {plural(count, 'test')} collected")
            continue
        findings += 1
        print(f"{suite}: [{CHECK}] {problem}")
    if findings:
        print(f"test collection: FAIL ({plural(findings, 'finding')})")
        return 1
    print("test collection: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
