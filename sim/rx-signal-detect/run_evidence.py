"""Keep a klt run's environment with the unit receipts it actually produced."""

from __future__ import annotations

import fcntl
import hashlib
import json
import subprocess
from pathlib import Path

from harness.batch import unit_verdict


def local_stamp(pdk: Path) -> str | None:
    try:
        with (pdk / "SOURCES").open() as f:
            revision = f.readline().strip()
    except (OSError, UnicodeError):
        return None
    return f"{pdk.name}, {revision}" if revision else None


def fleet_stamp(remote: dict, uid: str) -> dict:
    """A single job, or the one shard of a split job that ran this unit."""
    shard = remote
    if "shards" in remote or remote.get("split"):
        matches = [s for s in remote.get("shards") or [] if uid in (s.get("unit_ids") or [])]
        if len(matches) != 1:
            return {}
        shard = matches[0]
        remote = shard.get("remote") if isinstance(shard.get("remote"), dict) else {}
    job = shard.get("job_id")
    if not job or remote.get("job_id") not in (None, job):
        return {}
    pdk = (shard.get("worker_pdk") or (remote.get("worker_environment") or {}).get("pdk")
           or (shard.get("worker_environment") or {}).get("pdk") or {})
    return {
        "job_id": job,
        "shard_index": shard.get("index"),
        "instances": remote.get("instance_type") or shard.get("instance_type"),
        "worker_klt": remote.get("runner_klt_version") or shard.get("runner_klt_version"),
        "client_klt": remote.get("client_klt_version") or shard.get("client_klt_version"),
        "pdk": f"{pdk['variant']}, {pdk['stamp_text']}" if pdk.get("variant") and pdk.get("stamp_text") else None,
    }


def receipt_version(path: Path) -> tuple[int, int]:
    stat = path.stat()
    return stat.st_ino, stat.st_ctime_ns


def save_environments(outdir: Path, before: dict, report: dict, local: dict | None) -> None:
    """Attach stamps only where klt wrote a fresh receipt matching its report row."""
    rows = {row["id"]: row for row in report.get("units") or []}
    remote = (report.get("environment") or {}).get("remote") or {}
    for path in outdir.glob("*/unit.json"):
        uid = path.parent.name
        row = rows.get(uid)
        if not row or row.get("resumed") or unit_verdict(row)[0] != "ok":
            continue
        if before.get(path) == receipt_version(path):
            continue
        try:
            raw = path.read_bytes()
            result = json.loads(raw)["result"]
        except (OSError, ValueError, KeyError):
            continue
        if result.get("id") != uid or not all(row.get(key) == value for key, value in result.items()):
            continue
        fields = fleet_stamp(remote, uid) if local is None else local
        stamp = {"receipt_sha256": hashlib.sha256(raw).hexdigest(),
                 "environment": {k: v for k, v in fields.items() if v is not None}}
        temp = path.with_name(".environment.tmp")
        temp.write_text(json.dumps(stamp) + "\n")
        temp.replace(path.with_name("environment.json"))


def run(cmd: list[str], outdir: Path, *, cwd: Path, pdk: Path | None = None, **kwargs) -> subprocess.CompletedProcess:
    """klt replaces a unit directory on execution and leaves it in place on
    reuse. Serialize writers through stamp publication and read this process's
    own report. A failed retry can leave both an old receipt and an old report."""
    outdir.mkdir(parents=True, exist_ok=True)
    with (outdir / ".campaign.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        before = {p: receipt_version(p) for p in outdir.glob("*/unit.json")}
        stamp = local_stamp(pdk) if pdk else None
        done = subprocess.run([*cmd, "-o", str(outdir)], cwd=cwd, stdout=subprocess.PIPE,
                              text=True, check=False, **kwargs)
        if pdk and done.returncode:
            return done
        try:
            report = json.loads(done.stdout)
        except ValueError:
            return done
        local = None
        if pdk:
            local = {"klt": (report.get("environment") or {}).get("klt_version"),
                     "pdk": stamp if local_stamp(pdk) == stamp else None}
        save_environments(outdir, before, report, local)
        return done


def producer(record: Path, raw: bytes, unit: dict, *, build: Path, deck: str) -> dict:
    """Freeze the verified receipt and only the environment bound to those bytes."""
    digest = hashlib.sha256(raw).hexdigest()
    environment = {}
    try:
        saved = json.loads(record.with_name("environment.json").read_bytes())
        if saved["receipt_sha256"] == digest and isinstance(saved["environment"], dict):
            environment = saved["environment"]
    except (OSError, ValueError, KeyError, TypeError):
        pass  # A legacy or damaged stamp leaves the measurement available.
    relative = record.relative_to(build)
    return {"source": relative.parts[0], "receipt": relative.as_posix(), "receipt_sha256": digest,
            "deck_sha256": unit["key"]["deck_sha256"], "engine": unit["result"].get("engine_version"),
            "thread_pin": "set num_threads=1" in deck.splitlines(), "environment": environment}
