"""Planted-failure tests for tools/check_repo_hygiene.py."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools import check_repo_hygiene as hygiene

REPO_ROOT = Path(__file__).resolve().parents[2]
CHECKER = REPO_ROOT / "tools" / "check_repo_hygiene.py"
MARKER_PREFIX = ("<!--" + " FILL:").encode("utf-8")
MARKER = MARKER_PREFIX.decode("utf-8") + " who owns this -->"
CLEAN_FILES = {
    "layout/toolchain.json": '{"klt_required_commands": ["drc"]}\n',
    "signoff/block-manifest.json": '{"block": "fixture", "kind": "analog"}\n',
    "flow/request-par.json": '{"schema": "klt.place_and_route.request/1"}\n',
}


def readme(area: str = "not yet measured", stage: str = "spec", tail: str = "") -> str:
    return (
        "# fixture\n"
        "\n"
        "## Status\n"
        "\n"
        "```\n"
        f"{hygiene.AREA_KEY} {area}\n"
        f"{hygiene.STAGE_KEY} {stage}\n"
        "```\n" + tail
    )


def run_checker(root: Path, *flags: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CHECKER), "--root", str(root), *flags],
        capture_output=True,
        text=True,
        check=False,
    )


def digest(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, document: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


def attest(
    root: Path,
    hygiene_files: tuple[str, ...],
    presence: tuple[str, ...] = ("README.md",),
) -> None:
    checks: list[dict[str, object]] = []
    for rel in (*hygiene_files, *presence):
        check: dict[str, object] = {
            "check": "present",
            "role": "hygiene",
            "path": rel,
            "passed": True,
        }
        if rel in presence:
            check["attest"] = "presence"
        else:
            check["content_hash"] = digest(root / rel)
        checks.append(check)
    checks.append(
        {
            "check": "command",
            "role": "audit",
            "name": "repo-hygiene",
            "argv": ["python3", hygiene.CHECKER, "--hygiene-only"],
            "cwd": ".",
            "exit_status": 0,
            "passed": True,
        }
    )
    inventory = {
        "schema_version": 2,
        "kind": "t1-attestation-inventory",
        "t1_item": 10,
        "hygiene": [
            *hygiene_files,
            *({"path": rel, "attest": "presence"} for rel in presence),
        ],
        "checks": [
            {
                "name": "repo-hygiene",
                "argv": ["python3", hygiene.CHECKER, "--hygiene-only"],
            }
        ],
    }
    write_json(root / hygiene.ATTEST_INVENTORY, inventory)
    pin = digest(root / hygiene.ATTEST_INVENTORY)
    envelope = {
        "schema_version": 1,
        "kind": "generic",
        "status": "pass",
        "t1_item": 10,
        "source": hygiene.ATTEST_INVENTORY,
        "attestation": {
            "producer": "klt signoff --attest",
            "hash_algorithm": "sha256-raw-bytes",
            "checks": checks,
        },
        "provenance": {
            "input": {
                "path": {"path": hygiene.ATTEST_INVENTORY, "scope": "repo"},
                "content_hash": pin,
            }
        },
    }
    write_json(root / hygiene.ATTEST_ENVELOPE, envelope)
    manifest = json.loads((root / hygiene.MANIFEST).read_text(encoding="utf-8"))
    manifest.setdefault("evidence", {})["10"] = {
        "file": hygiene.ATTEST_ENVELOPE,
        "content_hash": pin,
    }
    write_json(root / hygiene.MANIFEST, manifest)


def read_json(path: Path) -> dict[str, object]:
    return json.loads(path.read_text(encoding="utf-8"))


class RepoHygieneTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self._repos = 0

    def make_repo(self, files: dict[str, str], track: bool = True) -> Path:
        self._repos += 1
        root = self.root / f"repo{self._repos}"
        for rel, content in files.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        if track:
            subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
        return root

    def findings(self, root: Path) -> list[hygiene.Finding]:
        return hygiene.check_hygiene(root)

    def test_clean_repo_passes(self) -> None:
        root = self.make_repo({"README.md": readme(), **CLEAN_FILES})
        self.assertEqual(self.findings(root), [])
        self.assertEqual(run_checker(root).returncode, 0)

    def test_checker_and_test_sources_do_not_carry_the_marker(self) -> None:
        self.assertIsNotNone(hygiene.FILL_MARKER.search(MARKER.encode("utf-8")))
        for source in (CHECKER, Path(__file__).resolve()):
            self.assertNotIn(MARKER_PREFIX, source.read_bytes(), str(source))

    def test_planted_fill_marker_is_caught(self) -> None:
        root = self.make_repo(
            {
                "README.md": readme(),
                "docs/plan.md": f"# plan\n\n{MARKER}\n",
                **CLEAN_FILES,
            }
        )
        findings = self.findings(root)
        self.assertEqual([f.path for f in findings], ["docs/plan.md"])
        self.assertEqual([f.line for f in findings], [3])
        result = run_checker(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("docs/plan.md:3:", result.stdout)

    def test_marker_in_vendored_dir_is_ignored(self) -> None:
        root = self.make_repo(
            {
                "README.md": readme(),
                ".claude/skills/repo/template.md": MARKER,
                ".loom/scripts/template.md": MARKER,
                **CLEAN_FILES,
            }
        )
        self.assertEqual(self.findings(root), [])

    def test_untracked_file_is_not_scanned(self) -> None:
        root = self.make_repo({"README.md": readme(), **CLEAN_FILES})
        (root / "scratch.md").write_text(MARKER, encoding="utf-8")
        self.assertEqual(self.findings(root), [])

    def test_invalid_design_stage_token_is_caught(self) -> None:
        root = self.make_repo({"README.md": readme(stage="done"), **CLEAN_FILES})
        findings = self.findings(root)
        self.assertEqual([(f.path, f.line) for f in findings], [("README.md", 7)])
        self.assertEqual(run_checker(root).returncode, 1)

    def test_every_ladder_token_passes(self) -> None:
        for stage in hygiene.STAGE_TOKENS:
            with self.subTest(stage=stage):
                root = self.make_repo({"README.md": readme(stage=stage), **CLEAN_FILES})
                self.assertEqual(self.findings(root), [])

    def test_status_tokens_in_html_comment_are_ignored(self) -> None:
        tail = (
            "\n<!-- The keys above: Design stage: not-a-token, and\n"
            f"{hygiene.AREA_KEY} 1.059 mm² is an example only. -->\n"
        )
        root = self.make_repo({"README.md": readme(tail=tail), **CLEAN_FILES})
        self.assertEqual(self.findings(root), [])

    def test_only_the_first_fenced_block_is_parsed(self) -> None:
        tail = "\n```\nDesign stage: not-a-token\n```\n"
        root = self.make_repo({"README.md": readme(tail=tail), **CLEAN_FILES})
        self.assertEqual(self.findings(root), [])

    def test_missing_status_fence_is_caught(self) -> None:
        root = self.make_repo(
            {"README.md": "# fixture\n\n## Status\n\nNo fence here.\n", **CLEAN_FILES}
        )
        findings = self.findings(root)
        self.assertEqual([f.path for f in findings], ["README.md"])
        self.assertEqual(run_checker(root).returncode, 1)

    def test_duplicate_status_key_is_caught(self) -> None:
        text = readme().replace(
            f"{hygiene.STAGE_KEY} spec\n",
            f"{hygiene.STAGE_KEY} spec\n{hygiene.STAGE_KEY} silicon\n",
        )
        root = self.make_repo({"README.md": text, **CLEAN_FILES})
        self.assertEqual([f.path for f in self.findings(root)], ["README.md"])

    def test_area_values(self) -> None:
        for area, ok in (
            ("1.059 mm²", True),
            ("0.75mm2", True),
            ("1.059", False),
            ("tbd", False),
        ):
            with self.subTest(area=area):
                root = self.make_repo({"README.md": readme(area=area), **CLEAN_FILES})
                self.assertEqual(self.findings(root) == [], ok)

    def test_malformed_json_is_caught(self) -> None:
        for rel in ("layout/toolchain.json", "signoff/other.json", "flow/broken.json"):
            with self.subTest(path=rel):
                root = self.make_repo(
                    {"README.md": readme(), **CLEAN_FILES, rel: "{not json"}
                )
                findings = self.findings(root)
                self.assertEqual([f.path for f in findings], [rel])
                self.assertEqual(run_checker(root).returncode, 1)

    def test_duplicate_json_key_is_caught(self) -> None:
        root = self.make_repo(
            {
                "README.md": readme(),
                **CLEAN_FILES,
                "signoff/other.json": '{"a": 1, "a": 2}\n',
            }
        )
        self.assertEqual([f.path for f in self.findings(root)], ["signoff/other.json"])

    def test_missing_required_json_is_caught(self) -> None:
        files = {"README.md": readme(), **CLEAN_FILES}
        del files["signoff/block-manifest.json"]
        root = self.make_repo(files)
        self.assertEqual(
            [f.path for f in self.findings(root)], ["signoff/block-manifest.json"]
        )

    def test_current_repo_passes(self) -> None:
        self.assertEqual(hygiene.check_all(REPO_ROOT), [])
        self.assertEqual(run_checker(REPO_ROOT).returncode, 0)

    def test_manifest_declares_the_block(self) -> None:
        manifest = read_json(REPO_ROOT / hygiene.MANIFEST)
        self.assertEqual(manifest["block"], "gf180-eth-10-100")
        self.assertEqual(manifest["kind"], "mixed-signal")
        self.assertEqual(sorted(manifest["partition_boundary"]), ["analog", "digital"])


HYGIENE_FILES = ("LICENSE", ".github/workflows/ci.yml", hygiene.CHECKER)
ATTESTED_FILES = {
    "README.md": readme(),
    "LICENSE": "Apache License 2.0\n",
    ".github/workflows/ci.yml": "name: CI\non: [push]\n",
    hygiene.CHECKER: "# fixture checker\n",
    **CLEAN_FILES,
}


class AttestationFreshnessTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        for rel, content in ATTESTED_FILES.items():
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        attest(self.root, HYGIENE_FILES)
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        subprocess.run(["git", "-C", str(self.root), "add", "-A"], check=True)

    def edit(self, rel: str, content: str) -> None:
        (self.root / rel).write_text(content, encoding="utf-8")

    def test_fresh_attestation_passes(self) -> None:
        self.assertEqual(hygiene.check_attestation(self.root), [])
        self.assertEqual(hygiene.check_all(self.root), [])
        self.assertEqual(run_checker(self.root).returncode, 0)

    def test_edited_hygiene_file_is_stale(self) -> None:
        self.edit("LICENSE", "changed after attestation\n")
        findings = hygiene.check_attestation(self.root)
        self.assertEqual([f.path for f in findings], ["LICENSE"])
        result = run_checker(self.root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("klt signoff --attest 10", result.stdout)
        self.assertEqual(run_checker(self.root, "--hygiene-only").returncode, 0)

    def test_missing_presence_file_is_stale(self) -> None:
        (self.root / "README.md").unlink()
        self.assertEqual(
            [f.path for f in hygiene.check_attestation(self.root)], ["README.md"]
        )

    def test_edited_inventory_breaks_the_manifest_pin(self) -> None:
        inventory = read_json(self.root / hygiene.ATTEST_INVENTORY)
        inventory["description"] = "edited after attestation"
        write_json(self.root / hygiene.ATTEST_INVENTORY, inventory)
        findings = hygiene.check_attestation(self.root)
        self.assertEqual(
            sorted(f.path for f in findings),
            [hygiene.MANIFEST, hygiene.ATTEST_ENVELOPE],
        )

    def test_manifest_pin_disagreeing_with_the_envelope_is_stale(self) -> None:
        manifest = read_json(self.root / hygiene.MANIFEST)
        manifest["evidence"]["10"]["content_hash"] = "sha256:" + "0" * 64
        write_json(self.root / hygiene.MANIFEST, manifest)
        self.assertEqual(
            [f.path for f in hygiene.check_attestation(self.root)], [hygiene.MANIFEST]
        )

    def test_unsupported_hash_mode_fails_closed(self) -> None:
        envelope = read_json(self.root / hygiene.ATTEST_ENVELOPE)
        envelope["attestation"]["checks"][0]["hash_algorithm"] = (
            "sha256-canonical-yaml-v1"
        )
        write_json(self.root / hygiene.ATTEST_ENVELOPE, envelope)
        self.assertEqual(
            [f.path for f in hygiene.check_attestation(self.root)], ["LICENSE"]
        )

    def test_failing_envelope_is_not_fresh(self) -> None:
        envelope = read_json(self.root / hygiene.ATTEST_ENVELOPE)
        envelope["status"] = "fail"
        write_json(self.root / hygiene.ATTEST_ENVELOPE, envelope)
        self.assertEqual(
            [f.path for f in hygiene.check_attestation(self.root)],
            [hygiene.ATTEST_ENVELOPE],
        )

    def test_malformed_envelope_is_reported(self) -> None:
        (self.root / hygiene.ATTEST_ENVELOPE).write_text(
            '{"kind": "generic"}\n', encoding="utf-8"
        )
        self.assertEqual(
            [f.path for f in hygiene.check_attestation(self.root)],
            [hygiene.ATTEST_ENVELOPE],
        )

    def test_uncited_attestation_is_skipped(self) -> None:
        manifest = read_json(self.root / hygiene.MANIFEST)
        del manifest["evidence"]["10"]
        write_json(self.root / hygiene.MANIFEST, manifest)
        (self.root / "LICENSE").write_text("changed\n", encoding="utf-8")
        self.assertEqual(hygiene.check_attestation(self.root), [])

    def test_current_repo_attestation_is_fresh(self) -> None:
        self.assertEqual(hygiene.check_attestation(REPO_ROOT), [])


if __name__ == "__main__":
    unittest.main()
