#!/usr/bin/env python3
"""Validate a ``klt.place_and_route.request/1`` document structurally, with
the Python standard library alone -- the check a PDK-free CI leg can run.

``klt place-and-route`` validates the request itself when it runs
(``klayout_tools.place_and_route.load_request``), but that needs the
``klt`` install and, to actually run, the PDK and OpenROAD. This script
checks what can be checked offline: the schema identifier, the fields the
contract requires and their types, the closed set of top-level keys (a
misspelt key would otherwise be dropped silently), and the three things this
repo's own ``flow/README.md`` adds -- every request carries a ``power``
block with a named power net, ground net and at least one strap (structural
power delivery), the netlist stem names the top-level module, and (issue
#51) a request in ``gf180mcu_fd_sc_mcu9t5v0`` names one of DR-0001 D10's
3.3 V corners, not the 1.8 V point the starter once carried
(:func:`corner_problems`, which ``flow/tests/test_corners.py`` runs over
every request in this directory). It does not resolve the PDK, the netlist
or any path.

Exit codes: ``0`` valid, ``1`` invalid (every problem is printed).

Usage, from the repository root::

    python3 flow/validate_request.py flow/request-par.json
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

SCHEMA = "klt.place_and_route.request/1"

#: Top-level keys ``klt place-and-route`` reads (klayout-tools
#: ``place_and_route._ALLOWED_REQUEST_KEYS``), restated so a typo is caught offline.
ALLOWED_KEYS = frozenset({
    "schema", "engine", "netlist", "hdl_toplevel", "pdk", "floorplan", "io", "macros",
    "power", "constraints", "seed", "threads", "target_stage", "route_critical_nets_percentage",
    "placement_density", "route_congestion_iterations", "route_allow_congestion",
    "max_antenna_repair_iterations", "library", "post_route_spef", "post_route_sdf",
    "post_route_sdf_time_unit", "portable_paths", "output_dbu_um", "backend", "batch",
    "outputs", "instance_groups",
})
REQUIRED_KEYS = ("netlist", "hdl_toplevel", "pdk", "floorplan", "seed")

#: The digital standard-cell library DR-0001 D10 fixes, and the corners it
#: fixes for it: the library's 3.3 V points, the only ones with slow and
#: fast timing models at 3.3 V. The block has one 3.3 V supply (spec row 1),
#: so a request naming another of the library's corners -- its 1.8 V, 4.5 V
#: or 5 V points, the ``tt_025C_1v80`` the starter once carried among them --
#: is a wrong supply and is refused (:func:`corner_problems`).
LIBRARY_3V3 = "gf180mcu_fd_sc_mcu9t5v0"
CORNERS_3V3 = ("tt_025C_3v30", "ff_n40C_3v60", "ff_125C_3v60", "ss_n40C_3v00", "ss_125C_3v00")
#: every other corner the installed library ships a liberty file for
CORNERS_OTHER = ("tt_025C_1v80", "ff_n40C_1v98", "ff_125C_1v98", "ss_n40C_1v62", "ss_125C_1v62",
                 "tt_025C_5v00", "ff_n40C_5v50", "ff_125C_5v50", "ss_n40C_4v50", "ss_125C_4v50")


class _Problems:
    def __init__(self) -> None:
        self.items: list[str] = []

    def add(self, message: str) -> None:
        self.items.append(message)

    def extend(self, messages: list[str]) -> None:
        self.items.extend(messages)

    def text(self, doc, key: str, where: str) -> bool:
        value = doc.get(key) if isinstance(doc, dict) else None
        if not isinstance(value, str) or not value.strip():
            self.add(f"{where}.{key} must be a non-blank string, got {value!r}")
            return False
        return True

    def number(self, doc, key: str, where: str, lo: float, hi: float, *, inclusive_lo=True) -> bool:
        value = doc.get(key) if isinstance(doc, dict) else None
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            self.add(f"{where}.{key} must be a finite number, got {value!r}")
            return False
        inside = lo <= value if inclusive_lo else lo < value
        if not inside or value > hi:
            relation = ">=" if inclusive_lo else ">"
            self.add(f"{where}.{key} must be {relation} {lo:g} and <= {hi:g}, got {value!r}")
            return False
        return True

    def object(self, doc, key: str, where: str) -> dict | None:
        value = doc.get(key) if isinstance(doc, dict) else None
        if not isinstance(value, dict):
            self.add(f"{where}.{key} must be an object, got {type(value).__name__}")
            return None
        return value


def corner_problems(pdk: dict, where: str) -> list[str]:
    """The corners a ``pdk`` block names that are not DR-0001 D10's 3.3 V
    corners of ``gf180mcu_fd_sc_mcu9t5v0``. A request in another library is
    not this check's (its corner set is its own); the names it reads are
    ``corner`` and, as ``klt sta`` takes it, every entry of ``corners``."""
    if not isinstance(pdk, dict) or pdk.get("cell_library") != LIBRARY_3V3:
        return []
    named = []
    for key in ("corner", "corners"):
        value = pdk.get(key)
        if isinstance(value, str):
            named.append(value)
        elif isinstance(value, list):
            named.extend(entry for entry in value if isinstance(entry, str))
    return [f"{where}: {LIBRARY_3V3} has no 3.3 V timing model at corner {corner!r}; "
            f"DR-0001 D10 names {' or '.join(CORNERS_3V3)}"
            for corner in named if corner not in CORNERS_3V3]


def _positive(value) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value) and value > 0


def clock_problems(constraints: dict, where: str) -> list[str]:
    """The clocks of a ``constraints`` block as ``klt place-and-route`` takes
    them: the scalar ``clock_port`` with an optional positive finite
    ``clock_period_ns``, or a non-empty ``clocks`` list of a port and a
    positive finite period each, never both; ``clock_groups``, when given,
    is at least two non-empty groups of declared ports."""
    found = []
    scalar = "clock_port" in constraints or "clock_period_ns" in constraints
    if scalar and "clocks" in constraints:
        found.append(f"{where}: give clock_port or clocks, not both")
    if scalar:
        port = constraints.get("clock_port")
        if not isinstance(port, str) or not port.strip():
            found.append(f"{where}.clock_port must be a non-blank string, got {port!r}")
        if "clock_period_ns" in constraints and not _positive(constraints["clock_period_ns"]):
            found.append(f"{where}.clock_period_ns must be > 0 and <= inf, got {constraints['clock_period_ns']!r}")
    ports = []
    if "clocks" in constraints:
        clocks = constraints["clocks"]
        if not isinstance(clocks, list) or not clocks:
            found.append(f"{where}.clocks must be a non-empty array, got {clocks!r}")
        else:
            for index, clock in enumerate(clocks):
                label = f"{where}.clocks[{index}]"
                port = clock.get("port") if isinstance(clock, dict) else None
                if not isinstance(port, str) or not port.strip():
                    found.append(f"{label}.port must be a non-blank string, got {port!r}")
                    continue
                if not _positive(clock.get("period_ns")):
                    found.append(f"{label}.period_ns must be > 0 and <= inf, got {clock.get('period_ns')!r}")
                ports.append(port)
            if len(set(ports)) != len(ports):
                found.append(f"{where}.clocks names a port twice")
    groups = constraints.get("clock_groups")
    if groups is not None:
        if not isinstance(groups, list) or len(groups) < 2 or not all(isinstance(group, list) and group for group in groups):
            found.append(f"{where}.clock_groups must be at least two non-empty arrays, got {groups!r}")
        else:
            declared = set(ports) | {constraints.get("clock_port")}
            stray = sorted({name for group in groups for name in group if isinstance(name, str)} - declared)
            if stray:
                found.append(f"{where}.clock_groups names undeclared clock(s) {', '.join(map(repr, stray))}")
    return found


def validate(doc, where: str = "request") -> list[str]:
    """Every structural problem in an already-decoded request document."""
    problems = _Problems()
    if not isinstance(doc, dict):
        return [f"{where}: the request must be a JSON object, got {type(doc).__name__}"]
    if doc.get("schema") != SCHEMA:
        problems.add(f"{where}.schema must be {SCHEMA!r}, got {doc.get('schema')!r}")
    for key in REQUIRED_KEYS:
        if key not in doc:
            problems.add(f"{where}: required field {key!r} is missing")
    unknown = sorted(set(doc) - ALLOWED_KEYS)
    if unknown:
        problems.add(f"{where}: unknown top-level field(s) {', '.join(map(repr, unknown))}")

    problems.text(doc, "netlist", where)
    toplevel = problems.text(doc, "hdl_toplevel", where)
    problems.text(doc, "engine", where)
    seed = doc.get("seed")
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        problems.add(f"{where}.seed must be a non-negative integer, got {seed!r}")
    if "target_stage" in doc:
        problems.text(doc, "target_stage", where)

    pdk = problems.object(doc, "pdk", where)
    if pdk is not None:
        problems.text(pdk, "cell_library", f"{where}.pdk")
        problems.text(pdk, "corner", f"{where}.pdk")
        problems.extend(corner_problems(pdk, f"{where}.pdk"))
    floorplan = problems.object(doc, "floorplan", where)
    if floorplan is not None:
        problems.text(floorplan, "method", f"{where}.floorplan")
        problems.number(floorplan, "utilization_pct", f"{where}.floorplan", 0, 100, inclusive_lo=False)
    io = doc.get("io")
    if io is not None:
        io = problems.object(doc, "io", where)
        if io is not None:
            problems.text(io, "layer_h", f"{where}.io")
            problems.text(io, "layer_v", f"{where}.io")
    constraints = doc.get("constraints")
    if constraints is not None:
        constraints = problems.object(doc, "constraints", where)
        if constraints is not None:
            problems.extend(clock_problems(constraints, f"{where}.constraints"))

    power = problems.object(doc, "power", where)
    if power is not None:
        problems.text(power, "power_net", f"{where}.power")
        problems.text(power, "ground_net", f"{where}.power")
        straps = power.get("straps")
        if not isinstance(straps, list) or not straps:
            problems.add(f"{where}.power.straps must be a non-empty array, got {straps!r}")
        else:
            for index, strap in enumerate(straps):
                label = f"{where}.power.straps[{index}]"
                if not isinstance(strap, dict):
                    problems.add(f"{label} must be an object, got {type(strap).__name__}")
                    continue
                problems.text(strap, "layer", label)
                problems.number(strap, "width_um", label, 0, math.inf, inclusive_lo=False)
                problems.number(strap, "pitch_um", label, 0, math.inf, inclusive_lo=False)

    netlist = doc.get("netlist")
    if toplevel and isinstance(netlist, str) and netlist.strip():
        if Path(netlist).stem.find(doc["hdl_toplevel"]) < 0:
            problems.add(
                f"{where}.netlist {netlist!r} does not name the top-level module "
                f"{doc['hdl_toplevel']!r} (klt synthesize writes <hdl_toplevel>_*.v)"
            )
    return problems.items


def _no_duplicate_keys(pairs):
    seen: dict = {}
    for key, value in pairs:
        if key in seen:
            raise ValueError(f"duplicate JSON object key {key!r}")
        seen[key] = value
    return seen


def load(path: str | Path) -> dict:
    path = Path(path)
    try:
        doc = json.loads(path.read_text(), object_pairs_hook=_no_duplicate_keys)
    except OSError as exc:
        raise ValueError(f"{path}: cannot be read: {exc}") from exc
    except ValueError as exc:
        raise ValueError(f"{path} is not valid JSON: {exc}") from exc
    return doc


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("usage: validate_request.py <klt.place_and_route.request/1 file>", file=sys.stderr)
        return 2
    try:
        doc = load(args[0])
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    problems = validate(doc, where=args[0])
    for problem in problems:
        print(f"invalid: {problem}")
    if not problems:
        print(f"ok: {args[0]} is a structurally valid {SCHEMA} document")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
