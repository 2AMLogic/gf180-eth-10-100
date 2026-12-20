"""Planted-failure tests for tools/check_test_collection.py."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools import check_test_collection as collection

REPO_ROOT = Path(__file__).resolve().parents[2]
CHECKER = REPO_ROOT / "tools" / "check_test_collection.py"
COCOTB_TESTBENCHES = ("verification/test_pcs_loopback.py", "verification/test_pcs_line.py")
HYGIENE_SUITE = "tools/tests"
TEST_SUITES = ("sim/tests", "verification/tests")
MARKER = "not simulator"
INI = "[pytest]\nmarkers =\n    simulator: needs ngspice and the gf180mcuD PDK\n"
TEST = "def test_ok():\n    assert True\n"
SIMULATOR_TEST = (
    "import pytest\n\n@pytest.mark.simulator\ndef test_simulated():\n    assert True\n"
)
BROKEN_TEST = (
    "import no_such_module_for_a_planted_fault\n\n"
    "\n"
    "def test_never_reached():\n    assert True\n"
)
PYTEST_AVAILABLE = importlib.util.find_spec("pytest") is not None


def run_checker(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CHECKER), "--root", str(root), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def make_tree(root: Path, files: dict[str, str]) -> None:
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


def suite_files(*suites: str, test: str = TEST) -> dict[str, str]:
    return {f"{suite}/test_probe.py": test for suite in suites}


def with_ci_suites(
    suites: tuple[str, ...] = (HYGIENE_SUITE, *TEST_SUITES), **overrides: str
) -> dict[str, str]:
    files = {"pytest.ini": INI, **suite_files(*suites)}
    files.update(overrides)
    return files


class NodeIdTests(unittest.TestCase):
    def test_only_node_ids_are_counted(self) -> None:
        output = (
            "tools/tests/test_a.py::test_one\n"
            "tools/tests/test_a.py::TestGroup::test_two[x y]\n"
            "\n"
            "2 tests collected, 1 deselected in 0.01s\n"
        )
        self.assertEqual(
            collection.collected_node_ids(output),
            [
                "tools/tests/test_a.py::test_one",
                "tools/tests/test_a.py::TestGroup::test_two[x y]",
            ],
        )

    def test_collection_error_report_is_not_counted(self) -> None:
        output = (
            "\n"
            "==================================== ERRORS ====\n"
            "____________________ ERROR collecting err/tests/test_x.py __________\n"
            "err/tests/test_x.py:1: in <module>\n"
            "E   ModuleNotFoundError: No module named 'no_such_module'\n"
            "ERROR err/tests/test_x.py\n"
            "no tests collected, 1 error in 0.23s\n"
        )
        self.assertEqual(collection.collected_node_ids(output), [])


@unittest.skipUnless(PYTEST_AVAILABLE, "pytest is not installed")
class CollectionCheckTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def subtree(self, name: str, files: dict[str, str]) -> Path:
        root = self.root / name
        make_tree(root, files)
        return root

    def test_every_suite_collecting_passes(self) -> None:
        root = self.subtree("clean", with_ci_suites())
        result = run_checker(root, "-m", MARKER, HYGIENE_SUITE, *TEST_SUITES)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("test collection: OK", result.stdout)
        for suite in (HYGIENE_SUITE, *TEST_SUITES):
            self.assertIn(f"{suite}: 1 test collected", result.stdout)

    def test_omitted_test_tree_fails_while_the_hygiene_suite_collects(self) -> None:
        for omitted in TEST_SUITES:
            with self.subTest(omitted=omitted):
                kept = tuple(suite for suite in TEST_SUITES if suite != omitted)
                root = self.subtree(
                    f"omitted-{omitted.replace('/', '-')}",
                    with_ci_suites((HYGIENE_SUITE, *kept)),
                )
                result = run_checker(root, "-m", MARKER, HYGIENE_SUITE, *TEST_SUITES)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn(
                    f"{omitted}: [collection] suite directory is missing", result.stdout
                )
                self.assertIn(f"{HYGIENE_SUITE}: 1 test collected", result.stdout)
                self.assertIn("test collection: FAIL (1 finding)", result.stdout)

    def test_emptied_test_tree_fails_while_the_hygiene_suite_collects(self) -> None:
        for emptied in TEST_SUITES:
            with self.subTest(emptied=emptied):
                files = with_ci_suites(**{f"{emptied}/conftest.py": ""})
                del files[f"{emptied}/test_probe.py"]
                root = self.subtree(f"emptied-{emptied.replace('/', '-')}", files)
                result = run_checker(root, "-m", MARKER, HYGIENE_SUITE, *TEST_SUITES)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn(
                    f"{emptied}: [collection] collected no tests; "
                    "pytest --collect-only exited 5",
                    result.stdout,
                )
                self.assertIn(f"{HYGIENE_SUITE}: 1 test collected", result.stdout)
                self.assertIn("test collection: FAIL (1 finding)", result.stdout)

    def test_every_empty_suite_is_reported(self) -> None:
        root = self.subtree("hygiene-only", with_ci_suites((HYGIENE_SUITE,)))
        result = run_checker(root, "-m", MARKER, HYGIENE_SUITE, *TEST_SUITES)
        self.assertEqual(result.returncode, 1)
        for suite in TEST_SUITES:
            self.assertIn(f"{suite}: [collection] ", result.stdout)
        self.assertIn("test collection: FAIL (2 findings)", result.stdout)

    def test_tests_the_marker_deselects_leave_a_suite_empty(self) -> None:
        root = self.subtree(
            "deselected", with_ci_suites(**{"sim/tests/test_probe.py": SIMULATOR_TEST})
        )
        result = run_checker(root, "-m", MARKER, HYGIENE_SUITE, *TEST_SUITES)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn(
            "sim/tests: [collection] collected no tests; "
            "pytest --collect-only exited 5",
            result.stdout,
        )
        self.assertIn("verification/tests: 1 test collected", result.stdout)
        result = run_checker(root, HYGIENE_SUITE, *TEST_SUITES)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("sim/tests: 1 test collected", result.stdout)

    def test_collection_error_is_reported(self) -> None:
        root = self.subtree(
            "broken", with_ci_suites(**{"sim/tests/test_probe.py": BROKEN_TEST})
        )
        result = run_checker(root, "-m", MARKER, HYGIENE_SUITE, *TEST_SUITES)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn(
            "sim/tests: [collection] collected no tests; "
            "pytest --collect-only exited 2",
            result.stdout,
        )

    def test_suite_without_arguments_is_a_usage_error(self) -> None:
        result = run_checker(self.root)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")

    def test_cocotb_testbench_is_not_collected_as_a_unit_test(self) -> None:
        for testbench in COCOTB_TESTBENCHES:
            self.assertTrue((REPO_ROOT / testbench).is_file())
        status, node_ids = collection.collect(REPO_ROOT, "verification", MARKER)
        self.assertEqual(status, 0)
        self.assertTrue(node_ids)
        self.assertEqual(
            [
                node_id
                for node_id in node_ids
                if any(node_id.startswith(testbench) for testbench in COCOTB_TESTBENCHES)
            ],
            [],
        )


if __name__ == "__main__":
    unittest.main()
