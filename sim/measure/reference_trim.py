"""Reference calibration shared by the bias generator and TX campaigns."""

import json
from pathlib import Path

from harness.strict_json import no_duplicate_keys

RT_BITS = 5
RTRIM_RESET = 0
# The start-up bench's recommits after the first one: (time in us, code, speed
# mode, end of the segment in us). Codes 31 and 0 are the string's ends. The mode
# returns to 100BASE-TX at 800 us.
RECOMMITS = ((500, 31, "10", 600), (600, 0, "10", 800), (900, 31, "100", 1000), (1000, 0, "100", 1100), (1100, 31, "100", 1200))
STARTUP_END_US = RECOMMITS[-1][-1]

# DR-0001 D10 voltage screen for the 6 V NMOS shunts. Negative VDB and VSB
# forward-bias the NMOS junctions; use the same 0.3 V screen as the RX bench.
SHUNT_VOLTAGE_LIMITS = {
    "vgs": (-6.0, 6.0), "vgd": (-6.0, 6.0), "vgb": (-6.0, 6.0),
    "vds": (-6.6, 6.6), "vdb": (-0.3, 6.6), "vsb": (-0.3, 6.6),
}


def read_rcodes(path: Path) -> dict:
    try:
        codes = json.loads(path.read_text(), object_pairs_hook=no_duplicate_keys)
    except (OSError, ValueError) as exc:
        raise SystemExit(f"--rcodes {path}: {exc}") from exc
    if not isinstance(codes, dict):
        raise SystemExit("--rcodes requires a JSON object mapping process cases to reference codes")
    return codes


def rtrim_of(rcodes: dict, corner: str) -> int:
    """Require an explicit five-bit code, including when zero was selected."""
    code = rcodes.get(corner)
    if type(code) is not int or not 0 <= code < 2 ** RT_BITS:
        raise SystemExit(f"--rcodes requires a reference code from 0 to 31 for {corner}")
    return code


def reference_text(units: dict[str, dict]) -> str:
    """Report the staged reference, grouped when every unit in a case agrees."""
    by_corner = {}
    for uid, u in units.items():
        if "rtrim" in u.get("params", {}):
            corner = u["point"]["corner"]
            by_corner.setdefault(corner, {}).setdefault(u["params"]["rtrim"], []).append(uid)
    parts = []
    for corner, groups in sorted(by_corner.items()):
        for code, ids in groups.items():
            scope = corner if len(groups) == 1 else ", ".join(sorted(ids))
            parts.append(f"{scope} = {code}")
    return "; ".join(parts) or "no real-bias units"
