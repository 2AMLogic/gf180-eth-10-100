"""Every request in ``flow/`` names 3.3 V library corners (issue #51,
DR-0001 D10).

The block has one 3.3 V supply (spec row 1), and DR-0001 D10 fixes the
digital library ``gf180mcu_fd_sc_mcu9t5v0`` at its five 3.3 V corners: the
only ones with slow and fast timing models at 3.3 V. The place-and-route
starter once carried ``tt_025C_1v80``, the library's 1.8 V point, from the
scaffold. This suite is the check that no corner of another supply remains
in a flow request, hermetic (``flow/validate_request.py``'s
:func:`corner_problems`, standard library only, no PDK), with the negative
control the issue names: restoring the ``1v80`` corner fails it, and so
does every other corner the library ships.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import validate_request as vr

FLOW = Path(__file__).resolve().parents[1]
REQUESTS = sorted(FLOW.glob("request-*.json"))
REQUEST_PAR = FLOW / "request-par.json"
#: the requests this directory held when the check was written; a request
#: is never dropped from the scan, and one added later is picked up by the glob.
KNOWN_REQUESTS = {
    "request-par.json", "request-synth.json", "request-sta-ref-clk.json",
    "request-sta-line-clk.json", "request-sta-ten-clk.json", "request-sta-mdc.json",
    "request-lvs.json", "request-drc.json", "request-openrcx.json",
    "request-sta-postroute-ref-clk.json", "request-sta-postroute-line-clk.json",
    "request-sta-postroute-ten-clk.json", "request-sta-postroute-mdc.json",
}
#: the PDK variant D10's library ships in; the layout requests (issue #208)
#: name it directly, since they read a GDS, not a Liberty corner.
PDK_VARIANT = "gf180mcuD"


def names_a_library_corner(path: Path) -> bool:
    """Whether a request's ``pdk`` block is a cell library and a corner --
    what :func:`vr.corner_problems` reads -- rather than a layout request
    naming a PDK variant, or no ``pdk`` block at all."""
    try:
        pdk = vr.load(path).get("pdk")
    except ValueError:
        return False
    return isinstance(pdk, dict) and "cell_library" in pdk


#: the requests a Liberty corner is read from, by name.
LIBRARY_REQUESTS = [path for path in REQUESTS if names_a_library_corner(path)]
#: ... and the rest: the layout checks, which name the PDK variant instead.
LAYOUT_REQUESTS = [path for path in REQUESTS if path not in LIBRARY_REQUESTS]


def named_corners(pdk: dict) -> list[str]:
    corners = []
    for key in ("corner", "corners"):
        value = pdk.get(key)
        if isinstance(value, str):
            corners.append(value)
        elif isinstance(value, list):
            corners.extend(entry for entry in value if isinstance(entry, str))
    return corners


def refused(corner: str, where: str = "pdk") -> str:
    return (f"{where}: {vr.LIBRARY_3V3} has no 3.3 V timing model at corner {corner!r}; "
            f"DR-0001 D10 names {' or '.join(vr.CORNERS_3V3)}")


def test_the_scan_sees_this_directory_s_requests():
    assert {request.name for request in REQUESTS} == KNOWN_REQUESTS, "a request in flow/ is not picked up by the scan"
    assert {request.name for request in LIBRARY_REQUESTS} == {
        "request-par.json", "request-synth.json", "request-sta-ref-clk.json",
        "request-sta-line-clk.json", "request-sta-ten-clk.json", "request-sta-mdc.json",
        "request-sta-postroute-ref-clk.json", "request-sta-postroute-line-clk.json",
        "request-sta-postroute-ten-clk.json", "request-sta-postroute-mdc.json",
    }
    assert {request.name for request in LAYOUT_REQUESTS} == {"request-lvs.json", "request-drc.json", "request-openrcx.json"}


@pytest.mark.parametrize("path", LIBRARY_REQUESTS, ids=lambda path: path.name)
def test_every_flow_request_names_a_3v3_corner_of_the_d10_library(path):
    text = path.read_text()
    doc = vr.load(path)
    pdk = doc["pdk"]
    assert pdk["cell_library"] == vr.LIBRARY_3V3
    corners = named_corners(pdk)
    assert corners, f"{path.name} names no corner"
    assert all(corner in vr.CORNERS_3V3 for corner in corners), (path.name, corners)
    assert vr.corner_problems(pdk, "pdk") == []
    # No corner of another supply anywhere in the document, by name.
    strays = [corner for corner in vr.CORNERS_OTHER if corner in text]
    assert strays == [], f"{path.name} still names {strays}"
    assert "1v80" not in text and "1v62" not in text and "1v98" not in text, path.name


@pytest.mark.parametrize("path", LAYOUT_REQUESTS, ids=lambda path: path.name)
def test_every_layout_request_names_the_pdk_variant_of_the_d10_library(path):
    """The lvs, drc and openrcx requests read the route's artifacts, so they
    carry no Liberty corner to check; they pin the install the route and the
    library came from instead (a `pdk` field, or -- for openrcx, which names
    the PDK's own LEF and rules files -- the `gf180mcuD` path in each), so a
    sibling 3LM/4LM variant is never picked by accident."""
    text = path.read_text()
    doc = vr.load(path)
    if path.name == "request-openrcx.json":
        paths = [*doc["lefs"], *(c[k] for c in doc["corners"].values() for k in ("tech_lef", "rules"))]
        assert paths and all("/gf180mcuD/" in p for p in paths), paths
        assert doc["engine"] == "openrcx"
    else:
        named = doc.get("pdk") or doc.get("reference", {}).get("pdk")
        assert named == PDK_VARIANT, path.name
        assert doc.get("deck") == "gf180mcu" or doc.get("layout", {}).get("deck") == "gf180mcu", path.name
    strays = [corner for corner in vr.CORNERS_OTHER if corner in text]
    assert strays == [] and "1v80" not in text, (path.name, strays)


def test_no_json_in_flow_names_a_corner_of_another_supply():
    strays = {}
    for path in sorted(FLOW.glob("*.json")):
        text = path.read_text()
        hits = [corner for corner in vr.CORNERS_OTHER if corner in text]
        if hits or "1v80" in text:
            strays[path.name] = hits or ["1v80"]
    assert strays == {}, strays


@pytest.mark.parametrize("corner", vr.CORNERS_OTHER)
@pytest.mark.parametrize("path", LIBRARY_REQUESTS, ids=lambda path: path.name)
def test_restoring_any_other_corner_of_the_library_is_refused(path, corner):
    """The negative control: the same request with the library's 1.8 V, 4.5 V
    or 5 V point in place of its 3.3 V corner fails the check, naming the
    corner and D10's five."""
    doc = vr.load(path)
    doc["pdk"]["corner"] = corner
    assert vr.corner_problems(doc["pdk"], "pdk") == [refused(corner)]


def test_the_starters_1v80_corner_fails_the_corner_test(tmp_path, capsys):
    """The starter as the scaffold left it -- ``tt_025C_1v80`` -- is
    refused by the offline validator and by its command line (exit 1)."""
    doc = vr.load(REQUEST_PAR)
    assert doc["pdk"]["corner"] == "ss_125C_3v00" and doc["pdk"]["cell_library"] == vr.LIBRARY_3V3
    doc["pdk"]["corner"] = "tt_025C_1v80"
    problems = vr.validate(doc, "request")
    assert refused("tt_025C_1v80", "request.pdk") in problems, problems
    planted = tmp_path / "request-par.json"
    planted.write_text(json.dumps(doc))
    assert vr.main([str(planted)]) == 1
    assert "invalid: " + refused("tt_025C_1v80", str(planted) + ".pdk") in capsys.readouterr().out


@pytest.mark.parametrize("corner", vr.CORNERS_3V3)
def test_every_d10_corner_passes(corner):
    assert vr.corner_problems({"cell_library": vr.LIBRARY_3V3, "corner": corner}, "pdk") == []


def test_a_corner_list_is_checked_entry_by_entry():
    pdk = {"cell_library": vr.LIBRARY_3V3, "corners": ["tt_025C_3v30", "ss_125C_3v00", "tt_025C_5v00", "ff_125C_1v98"]}
    assert vr.corner_problems(pdk, "request.pdk") == [refused("tt_025C_5v00", "request.pdk"), refused("ff_125C_1v98", "request.pdk")]


def test_another_library_s_corners_are_its_own():
    """The check is D10's for its library: a sky130 request at that
    library's own 1.8 V corner is not this check's to refuse."""
    pdk = {"cell_library": "sky130_fd_sc_hd", "corner": "tt_025C_1v80"}
    assert vr.corner_problems(pdk, "pdk") == []
    assert vr.corner_problems({"cell_library": 3, "corner": "tt_025C_1v80"}, "pdk") == []
