"""Repository hygiene checks for gf180-eth-10-100 (T1 item 10).

    python3 tools/check_repo_hygiene.py [--root DIR] [--hygiene-only]

Checks, over the tree rooted at DIR (default: the current directory):

* JSON syntax of layout/toolchain.json, signoff/*.json and flow/*.json;
* no unfilled scaffold placeholder marker in any git-tracked file outside
  the vendored tool directories (.loom, .claude, .codex, .agents);
* the README.md status fence under "## Status": its first fenced block must
  carry exactly one "Area (measured, post-layout):" line (not yet measured,
  or a number with units) and exactly one "Design stage:" line holding one
  token of the five-rung ladder;
* unless --hygiene-only is given, the T1 item 10 attestation cited by
  signoff/block-manifest.json is still current: every file the envelope
  inventoried re-hashes to the recorded raw-byte sha256 (or still exists,
  for a presence-only entry), and the manifest pin, the envelope's recorded
  input hash and the inventory file agree. This mirrors the raw-bytes part
  of `klt signoff --manifest` grading so CI can catch a stale attestation
  without klt installed; `klt signoff --manifest` remains the grader.

Exit status: 0 when every check passes, 1 when any finding is reported, 2
when the tree could not be examined. Stdlib only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

VENDORED_DIRS = (".agents", ".claude", ".codex", ".loom")
MANIFEST = "signoff/block-manifest.json"
REQUIRED_JSON = ("layout/toolchain.json", MANIFEST)
JSON_GLOBS = ("signoff/*.json", "flow/*.json")
README = "README.md"
STATUS_HEADING = "## Status"
AREA_KEY = "Area (measured, post-layout):"
STAGE_KEY = "Design stage:"
STAGE_TOKENS = (
    "spec",
    "schematic-sim",
    "layout-DRC-LVS-clean",
    "extracted-verified",
    "silicon",
)
AREA_VALUE = re.compile(
    r"not yet measured|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\s*[^\W\d_]\S*"
)
FILL_MARKER = re.compile(b"<!--" + rb"\s*FILL:")
FENCE = "```"
HEADING = re.compile(r"#{1,2}\s")
ITEM = "10"
CHECKER = "tools/check_repo_hygiene.py"
ATTEST_INVENTORY = "signoff/item-10.inventory.json"
ATTEST_ENVELOPE = "signoff/item-10.attest.json"
RAW_BYTES = "sha256-raw-bytes"
SHAPE_ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError)
REATTEST = (
    f"the repo owner re-attests with klt signoff --attest {ITEM} --inventory {ATTEST_INVENTORY} "
    f"-o {ATTEST_ENVELOPE}, then copies the content_hash it prints into the evidence entry for item {ITEM} of {MANIFEST}"
)


class Finding(NamedTuple):
    check: str
    path: str
    line: int | None
    message: str


def is_vendored(path: str) -> bool:
    return path.split("/", 1)[0] in VENDORED_DIRS


def tracked_files(root: Path) -> list[str]:
    result = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=False
    )
    if result.returncode != 0:
        raise RuntimeError(
            "git ls-files failed under "
            f"{root}: {result.stderr.decode(errors='replace').strip()}"
        )
    names = (
        raw.decode("utf-8", "surrogateescape")
        for raw in result.stdout.split(b"\0")
        if raw
    )
    return sorted(name for name in names if not is_vendored(name))


def json_error(text: str) -> str | None:
    def object_without_duplicates(pairs: list[tuple[str, object]]) -> dict[str, object]:
        obj: dict[str, object] = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError(f"duplicate key {key!r}")
            obj[key] = value
        return obj

    def refuse(name: str) -> object:
        raise ValueError(f"{name} is not valid JSON")

    try:
        json.loads(
            text, object_pairs_hook=object_without_duplicates, parse_constant=refuse
        )
    except ValueError as exc:
        return str(exc)
    return None


def check_json(root: Path) -> list[Finding]:
    paths = set(REQUIRED_JSON)
    for pattern in JSON_GLOBS:
        paths.update(path.relative_to(root).as_posix() for path in root.glob(pattern))
    findings: list[Finding] = []
    for rel in sorted(paths):
        path = root / rel
        if not path.is_file():
            findings.append(Finding("json", rel, None, "required JSON file is missing"))
            continue
        try:
            error = json_error(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError) as exc:
            error = f"unreadable: {exc}"
        if error:
            findings.append(Finding("json", rel, None, f"invalid JSON: {error}"))
    return findings


def check_fill_markers(root: Path, files: list[str]) -> list[Finding]:
    findings: list[Finding] = []
    for rel in files:
        path = root / rel
        if not path.is_file():
            continue
        data = path.read_bytes()
        match = FILL_MARKER.search(data)
        if match:
            line = data.count(b"\n", 0, match.start()) + 1
            findings.append(
                Finding("fill-marker", rel, line, "unfilled placeholder marker")
            )
    return findings


def status_fence(text: str) -> list[tuple[int, str]] | None:
    lines = text.splitlines()
    start = next(
        (i for i, line in enumerate(lines) if line.strip() == STATUS_HEADING), None
    )
    if start is None:
        return None
    body: list[tuple[int, str]] = []
    opened = False
    for index in range(start + 1, len(lines)):
        stripped = lines[index].lstrip()
        if opened:
            if stripped.startswith(FENCE):
                return body
            body.append((index + 1, stripped))
        elif stripped.startswith(FENCE):
            opened = True
        elif HEADING.match(lines[index]):
            return None
    return body if opened else None


def valid_area(value: str) -> bool:
    return AREA_VALUE.fullmatch(value) is not None


def valid_stage(value: str) -> bool:
    return value in STAGE_TOKENS


def check_status_fence(root: Path) -> list[Finding]:
    try:
        text = (root / README).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return [Finding("status-fence", README, None, f"unreadable: {exc}")]
    fence = status_fence(text)
    if fence is None:
        return [
            Finding(
                "status-fence",
                README,
                None,
                f'no fenced block under "{STATUS_HEADING}"',
            )
        ]
    findings: list[Finding] = []
    rules = (
        (AREA_KEY, valid_area, "not yet measured or a number with units"),
        (STAGE_KEY, valid_stage, "one of " + " | ".join(STAGE_TOKENS)),
    )
    for key, valid, rule in rules:
        hits = [
            (number, line[len(key) :].strip())
            for number, line in fence
            if line.startswith(key)
        ]
        if len(hits) != 1:
            findings.append(
                Finding(
                    "status-fence",
                    README,
                    hits[0][0] if hits else None,
                    f'expected exactly one "{key}" line in the status fence, found {len(hits)}',
                )
            )
        elif not valid(hits[0][1]):
            findings.append(
                Finding(
                    "status-fence",
                    README,
                    hits[0][0],
                    f'"{key}" must be {rule}; got "{hits[0][1]}"',
                )
            )
    return findings


def check_hygiene(root: Path) -> list[Finding]:
    root = Path(root)
    return [
        *check_json(root),
        *check_fill_markers(root, tracked_files(root)),
        *check_status_fence(root),
    ]


def digest(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def attestation_findings(
    root: Path, rel: str, entry: dict[str, object]
) -> list[Finding]:
    envelope = json.loads((root / rel).read_text(encoding="utf-8"))
    bound = envelope["provenance"]["input"]
    inventory = bound["path"]
    if isinstance(inventory, str):
        inventory_rel, base = inventory, (root / rel).parent
    elif inventory.get("scope") == "repo":
        inventory_rel, base = inventory["path"], root
    else:
        raise ValueError(f"unsupported input path {inventory!r}")
    actual = digest(base / inventory_rel)
    pinned = entry.get("content_hash")
    recorded = bound.get("content_hash")
    findings: list[Finding] = []
    if pinned != actual:
        findings.append(
            Finding(
                "attestation",
                MANIFEST,
                None,
                f'evidence "{ITEM}" pins {pinned}, but {inventory_rel} hashes to {actual}',
            )
        )
    if recorded != actual:
        findings.append(
            Finding(
                "attestation",
                rel,
                None,
                f"was attested against {inventory_rel} at {recorded}, which now hashes to {actual}",
            )
        )
    if envelope.get("status") != "pass" or envelope.get("t1_item") != int(ITEM):
        findings.append(
            Finding(
                "attestation", rel, None, f"is not a passing item {ITEM} attestation"
            )
        )
    for check in envelope["attestation"]["checks"]:
        if check.get("role") != "hygiene":
            continue
        path = root / check["path"]
        if check.get("attest") == "presence":
            if not path.is_file():
                findings.append(
                    Finding(
                        "attestation",
                        check["path"],
                        None,
                        "is inventoried for presence but is missing",
                    )
                )
        elif check.get("hash_algorithm", RAW_BYTES) != RAW_BYTES:
            algorithm = check["hash_algorithm"]
            findings.append(
                Finding(
                    "attestation",
                    check["path"],
                    None,
                    f'is bound by "{algorithm}", which this check cannot verify',
                )
            )
        elif not path.is_file():
            findings.append(
                Finding(
                    "attestation", check["path"], None, "is inventoried but is missing"
                )
            )
        elif digest(path) != check.get("content_hash"):
            findings.append(
                Finding(
                    "attestation",
                    check["path"],
                    None,
                    f"changed after {rel} was attested",
                )
            )
    return findings


def check_attestation(root: Path) -> list[Finding]:
    root = Path(root)
    try:
        entry = json.loads((root / MANIFEST).read_text(encoding="utf-8"))["evidence"][
            ITEM
        ]
        rel = str(entry["file"])
    except SHAPE_ERRORS:
        return []
    try:
        return attestation_findings(root, rel, entry)
    except SHAPE_ERRORS as exc:
        return [
            Finding(
                "attestation",
                rel,
                None,
                f"malformed or unreadable attestation envelope: {exc!r}",
            )
        ]


def check_all(root: Path) -> list[Finding]:
    return [*check_hygiene(root), *check_attestation(root)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--root",
        type=Path,
        default=Path.cwd(),
        help="repository root to check (default: the current directory)",
    )
    parser.add_argument(
        "--hygiene-only",
        action="store_true",
        help="skip the item 10 attestation freshness check (the mode the attestation itself audits)",
    )
    args = parser.parse_args(argv)
    try:
        findings = check_hygiene(args.root)
        if not args.hygiene_only:
            findings += check_attestation(args.root)
    except (OSError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    for finding in findings:
        where = (
            f"{finding.path}:{finding.line}:" if finding.line else f"{finding.path}:"
        )
        print(f"{where} [{finding.check}] {finding.message}")
    if any(finding.check == "attestation" for finding in findings):
        print(f"hint: {REATTEST}")
    if findings:
        print(
            f"repo hygiene: FAIL ({len(findings)} finding{'s' if len(findings) != 1 else ''})"
        )
        return 1
    print("repo hygiene: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
