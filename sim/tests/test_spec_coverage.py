"""Hermetic check that ``sim/spec-coverage.md`` indexes every row of the spec's
target table (spec section 2.3). No tools.

It checks the index's shape and links, and the RX replay provenance in row 17.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SPEC = REPO / "spec" / "target-spec.md"
INDEX = REPO / "sim" / "spec-coverage.md"

STATES = {"no evidence", "interim (schematic)", "pass", "fail"}
ROW_COUNT = 27
LINK = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
# Fail closed: a row is scored only by a record that says it ran on an extracted
# netlist (the harness's provenance line). A scoring record of another shape has
# to extend this rule deliberately.
EXTRACTED = re.compile(r"^- \*\*Netlist provenance\*\*: extracted", re.M)


def _rows(text: str, heading: str) -> list[list[str]]:
    """Cells of the numbered table rows in the ``## <heading>`` section."""
    section = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    assert section, f"no '## {heading}' section"
    return [
        [cell.strip() for cell in line.strip().strip("|").split("|")]
        for line in section[1].splitlines()
        if re.match(r"\|\s*\d+\s*\|", line)
    ]


def problems(spec: str, index: str, base: Path = INDEX.parent) -> list[str]:
    want = [(row[0], row[1]) for row in _rows(spec, "3. Target table")]
    rows = _rows(index, "Rows")
    found = []
    got = [(row[0], row[1]) for row in rows]
    if got != want:
        found.append(f"rows differ from the spec: missing {sorted(set(want) - set(got))}, "
                     f"unexpected {sorted(set(got) - set(want))}, or out of order")
    for row in rows:
        if len(row) != 6:
            found.append(f"row {row[0]}: {len(row)} cells, expected 6")
            continue
        number, _, state, record, commit, note = row
        for target in LINK.findall(record + note):
            if not (base / target).is_file():
                found.append(f"row {number}: linked file does not exist: {target}")
        if state not in STATES:
            found.append(f"row {number}: state {state!r} is not one of {sorted(STATES)}")
        elif state == "no evidence":
            if (record, commit) != ("—", "—"):
                found.append(f"row {number}: 'no evidence' carries a record or commit")
        else:
            links = LINK.findall(record)
            if len(links) != 1 or "/records/" not in links[0]:
                found.append(f"row {number}: needs exactly one record link, got {record!r}")
                continue
            if not re.fullmatch(r"`[0-9a-f]{7,40}`", commit):
                found.append(f"row {number}: DUT commit {commit!r} is not a commit hash")
            path = base / links[0]
            if state in ("pass", "fail") and path.is_file() and not EXTRACTED.search(path.read_text()):
                found.append(f"row {number}: {state!r} on a record that is not extracted-netlist evidence")
    return found


def _committed() -> tuple[str, str]:
    return SPEC.read_text(), INDEX.read_text()


def _mutate_row(index: str, number: int, cell: int, value: str) -> str:
    lines = index.splitlines()
    at = next(i for i, line in enumerate(lines) if line.startswith(f"| {number} |"))
    cells = lines[at].split("|")
    cells[cell + 1] = f" {value} "
    lines[at] = "|".join(cells)
    return "\n".join(lines) + "\n"


def test_index_matches_the_spec_table():
    spec, index = _committed()
    assert len(_rows(spec, "3. Target table")) == ROW_COUNT
    assert problems(spec, index) == []


def test_row_17_replay_provenance_matches_the_linked_record():
    row = next(row for row in _rows(INDEX.read_text(), "Rows") if row[0] == "17")
    (record_link,) = LINK.findall(row[3])
    record_path = INDEX.parent / record_link
    if record_path.stem != "20261226-192858-12eb6c4":
        pytest.skip("this regression covers the completed RX front end replay campaign")
    record = json.loads(record_path.with_suffix(".json").read_text())
    nominal_50m = record["units"]["r50m_tt_27c_3.30v"]
    assert "fleet" in Path(nominal_50m["where"]).parts

    replay_attach = re.search(
        r"^- \*\*Fleet grid \(replay transient grid\)\*\*:[^\n]*\n"
        r"  - earlier attach 1: pass: \d+ submitted / (\d+) passed",
        record_path.read_text(),
        re.M,
    )
    assert replay_attach, "the linked record must report its earlier replay attach"
    attached = int(replay_attach[1])
    resumed = record["fleets"]["replay"]["passed"] - attached
    claims = (
        "at 50 m codes 01 and 10 make 0 errors on the fleet",
        f"{attached} replay decks were attached",
        f"{resumed} replay decks came from admitted resume shards",
    )
    missing_claims = [claim for claim in claims if claim not in row[5]]
    assert not missing_claims, f"row 17 diverges from the fleet record: {missing_claims}"


def test_a_removed_row_fails():
    spec, index = _committed()
    cut = "".join(line for line in index.splitlines(True) if not line.startswith("| 13 |"))
    assert cut != index
    assert any("rows differ" in p for p in problems(spec, cut))


@pytest.mark.parametrize(("number", "cell", "value", "message"), [
    (13, 1, "TX jitters", "rows differ"),
    (9, 3, "[gone](tx-line-driver/records/nope.md)", "does not exist"),
    (9, 5, "see [gone](tx-line-driver/records/nope.md)", "does not exist"),
    (9, 3, "—", "exactly one record link"),
    (9, 2, "passing", "is not one of"),
    (9, 2, "pass", "not extracted-netlist evidence"),
    (9, 2, "fail", "not extracted-netlist evidence"),
    (13, 2, "interim (schematic)", "exactly one record link"),
    (9, 2, "no evidence", "carries a record or commit"),
])
def test_a_planted_fault_fails(number, cell, value, message):
    spec, index = _committed()
    found = problems(spec, _mutate_row(index, number, cell, value))
    assert any(message in p for p in found), found


def test_an_extracted_record_can_score_a_row(tmp_path):
    records = tmp_path / "bench" / "records"
    records.mkdir(parents=True)
    (records / "r.md").write_text("- **Netlist provenance**: extracted\n")
    spec = "## 3. Target table\n| 1 | Supply |\n"
    index = "## Rows\n| 1 | Supply | pass | [r](bench/records/r.md) | `0123abc` | |\n"
    assert problems(spec, index, tmp_path) == []
