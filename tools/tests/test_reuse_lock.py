"""reuse.lock.json: every pinned file is committed and hashes as recorded, and
each derived file is what its generator makes from the pinned upstream file.
Hermetic: no PDK, no network, no sibling checkout."""

from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
LOCK = json.loads((REPO / "reuse.lock.json").read_text())


def mismatches(lock: dict, root: Path = REPO) -> list[str]:
    """Locked local paths that are missing or do not hash as the lock says."""
    bad = []
    for imp in lock["imports"]:
        for entry in [*imp["files"], *imp.get("derived", [])]:
            path = root / entry["local"]
            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
                bad.append(entry["local"])
    return bad


def test_pins_name_repository_and_full_commit():
    for imp in LOCK["imports"]:
        assert "/" in imp["from"]
        assert len(imp["commit"]) == 40 and int(imp["commit"], 16) >= 0
        assert imp["files"]


def test_committed_files_match_the_lock():
    assert mismatches(LOCK) == []


def test_negative_control_an_altered_hash_is_caught():
    for i, imp in enumerate(LOCK["imports"]):
        for key in ("files", "derived"):
            for j, entry in enumerate(imp.get(key, [])):
                bad = copy.deepcopy(LOCK)
                digest = entry["sha256"]
                bad["imports"][i][key][j]["sha256"] = ("0" if digest[0] != "0" else "1") + digest[1:]
                assert mismatches(bad) == [entry["local"]]


def test_derived_netlist_is_current():
    done = subprocess.run([sys.executable, str(REPO / "design/gen_bandgap_include.py"), "--check"], check=False)
    assert done.returncode == 0


def test_derivation_keeps_every_device_line():
    def devices(path: str) -> list[str]:
        return [line for line in (REPO / path).read_text().splitlines() if line[:1] in ("X", "R", "+", ".")]

    upstream = devices("third_party/gf180-bandgap/design/netlist/bandgap_top.spice")
    derived = devices("design/netlist/bandgap_top.inc.spice")
    assert [line for line in derived if line[0] != "."] == [line for line in upstream if line[0] != "."]
