"""Process / voltage / temperature corner definitions for gf180mcuD, and
the PVT grid mechanics.

GENERIC CORE, as the scaffold shipped it: :class:`Corner`, :class:`PvtPoint`,
:func:`build_grid`, :func:`supply_points`, :func:`resolve_corners`,
:func:`select_corner_names`, :func:`parse_corner_list`,
:func:`register_corner`, :func:`register_corner_set`,
:class:`CornerSelectionError`, :func:`sabotage`, :func:`check_unique_artifact_ids`
-- the PVT-grid arithmetic (a corner x temperature x supply full factorial,
in a stable order), the corner-selection precedence (an explicit ``--corners``
override, else the testbench manifest's ``corners``, else
:data:`DEFAULT_CORNER_SET`; an empty or unknown selection is a
:class:`CornerSelectionError`, never a silent fallback), and the ``sabotage``
negative control that forces every corner's sections to typical so a
corner-runner self-test can prove corner switching takes effect.

THIS BLOCK -- the corner *sections*. gf180mcuD's ngspice model library
(``libs.tech/ngspice/sm141064.ngspice`` of the ``gf180mcuD`` variant this
block is designed in) has no single ``ss`` switch that skews every device;
each device family carries its own ``.lib`` section:

    MOS (3.3 V)   typical | ff | ss | fs | sf
    resistor      res_typical | res_ff | res_ss
    BJT           bjt_typical | bjt_ff | bjt_ss
    diode         diode_typical | diode_ff | diode_ss
    MOS cap       moscap_typical | moscap_ff | moscap_ss
    MIM cap       mimcap_typical | mimcap_ff | mimcap_ss

A named corner is therefore a bundle of sections, one per entry in
:data:`FAMILIES` in that order -- the same bundle scheme as the sibling
mixed-signal transceiver canary ``2AMLogic/gf180-usb2-phy`` (CLAUDE.md
"Harness bootstrap"). ``ff`` and ``ss`` skew every family together; ``fs``
and ``sf`` skew only the MOS family and leave the passives at typical. The
five MOS corners are the default set (``CORNER_SETS["mos"]``);
``CORNER_SETS["tt"]`` is the reduced single-corner smoke set, not a valid
evidence matrix on its own. ``design.ngspice`` is always included ahead of
the sections by ``runner.compose_deck``, because it defines the global
switch parameters (``sw_stat_global``, ``mc_skew``, ...) the sections use.

The PVT axes are the block's: a 3.3 V nominal supply (the ``gf180mcuD`` 3.3 V
device family) at +/-10 %, and -40 / 27 / 125 C. The ratified spec (issue #1)
owns those numbers; until it lands they are the defaults named here, and
:func:`default_pvt_grid` is the one call that expands a corner selection over
them (five corners x three temperatures x three supplies = 45 points).

EXTENSION POINT -- a block-specific corner that this PHY later needs (a
termination-resistor skew, a MIM-cap decoupling corner) is added with
:func:`register_corner` / :func:`register_corner_set`, never by forking the
mechanics below.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field

# Default PVT axes. A block's own CLAUDE.md / spec should state its PVT
# requirement explicitly; these are reasonable open-PDK defaults to start
# from, not a substitute for that statement.
DEFAULT_TEMPERATURES_C: tuple[float, ...] = (-40.0, 27.0, 125.0)
DEFAULT_SUPPLY_TOLERANCE: float = 0.10  # +/-10 %
DEFAULT_NOMINAL_SUPPLY_V: float = 3.3   # gf180mcuD 3.3 V device family

#: Device families in the order their ``.lib`` sections are included in the
#: generated deck (see runner.compose_deck). Every entry of :data:`CORNERS`
#: carries exactly one section per family, in this order.
FAMILIES: tuple[str, ...] = ("mos", "res", "bjt", "diode", "moscap", "mimcap")


@dataclass(frozen=True)
class Corner:
    """A named process corner: an ordered list of model ``.lib`` sections,
    one per entry in :data:`FAMILIES`."""

    name: str
    sections: tuple[str, ...]
    description: str = ""


def _bundle(
    mos: str, res: str, bjt: str, diode: str, moscap: str, mimcap: str
) -> tuple[str, ...]:
    """One section per :data:`FAMILIES`, in order."""
    return (mos, res, bjt, diode, moscap, mimcap)


_TYPICAL = _bundle(
    mos="typical",
    res="res_typical",
    bjt="bjt_typical",
    diode="diode_typical",
    moscap="moscap_typical",
    mimcap="mimcap_typical",
)


def _all(skew: str, description: str) -> Corner:
    """Global corner: every device family skewed the same direction."""
    return Corner(
        name=skew,
        sections=_bundle(
            mos=skew,
            res=f"res_{skew}",
            bjt=f"bjt_{skew}",
            diode=f"diode_{skew}",
            moscap=f"moscap_{skew}",
            mimcap=f"mimcap_{skew}",
        ),
        description=description,
    )


def _mos_only(name: str, mos_section: str, description: str) -> Corner:
    """MOS skewed, passives at typical."""
    return Corner(name=name, sections=(mos_section,) + _TYPICAL[1:], description=description)


def _passive_only(name: str, family: str, section: str, description: str) -> Corner:
    """One passive family skewed, MOS and the other passives at typical."""
    sections = list(_TYPICAL)
    sections[FAMILIES.index(family)] = section
    return Corner(name=name, sections=tuple(sections), description=description)


#: The five classic MOS corners over the six gf180mcuD families, plus the
#: passive-only corners a bias network or a terminated input depends on.
CORNERS: dict[str, Corner] = {
    "tt": Corner("tt", _TYPICAL, "all device families typical"),
    "ff": _all("ff", "all device families fast"),
    "ss": _all("ss", "all device families slow"),
    "fs": _mos_only("fs", "fs", "fast NMOS / slow PMOS, passives typical"),
    "sf": _mos_only("sf", "sf", "slow NMOS / fast PMOS, passives typical"),
    "res_ff": _passive_only("res_ff", "res", "res_ff", "resistors fast (low rho), rest typical"),
    "res_ss": _passive_only("res_ss", "res", "res_ss", "resistors slow (high rho), rest typical"),
    "bjt_ff": _passive_only("bjt_ff", "bjt", "bjt_ff", "BJTs fast, rest typical"),
    "bjt_ss": _passive_only("bjt_ss", "bjt", "bjt_ss", "BJTs slow, rest typical"),
    "mimcap_ff": _passive_only("mimcap_ff", "mimcap", "mimcap_ff", "MIM capacitance fast (low), rest typical"),
    "mimcap_ss": _passive_only("mimcap_ss", "mimcap", "mimcap_ss", "MIM capacitance slow (high), rest typical"),
}

CORNER_SETS: dict[str, tuple[str, ...]] = {
    # Minimum bar for a quick smoke run. Not a valid evidence matrix on its own.
    "tt": ("tt",),
    # The five classic MOS corners -- the default.
    "mos": ("tt", "ff", "ss", "fs", "sf"),
    # Everything: the MOS corners plus the resistor / BJT / MIM skews.
    "full": ("tt", "ff", "ss", "fs", "sf", "res_ff", "res_ss", "bjt_ff", "bjt_ss", "mimcap_ff", "mimcap_ss"),
    # spec/target-spec.md section 2.1: the rows that depend on an on-chip
    # resistor or MIM capacitor; x 9 temperature-supply points = 81.
    "m81": ("tt", "ff", "ss", "fs", "sf", "res_ff", "res_ss", "mimcap_ff", "mimcap_ss"),
}
DEFAULT_CORNER_SET = "mos"


def register_corner(
    name: str, sections: tuple[str, ...], description: str = "", *, sets: tuple[str, ...] = ()
) -> None:
    """Extension point: add a block-specific corner (and optionally the
    corner set(s) it belongs to) on top of the generic core.

    ``sections`` must have one entry per :data:`FAMILIES` in order -- add to
    ``FAMILIES`` first if this corner needs a device family the core does not
    already sweep (e.g. a capacitor or resistor family).
    """
    if len(sections) != len(FAMILIES):
        raise ValueError(
            f"corner {name!r}: {len(sections)} section(s) given, "
            f"expected one per family {FAMILIES!r}"
        )
    CORNERS[name] = Corner(name=name, sections=sections, description=description)
    for set_name in sets:
        CORNER_SETS[set_name] = CORNER_SETS.get(set_name, ()) + (name,)


def register_corner_set(name: str, corner_names: tuple[str, ...]) -> None:
    """Extension point: name a group of (already-registered) corners."""
    unknown = [c for c in corner_names if c not in CORNERS]
    if unknown:
        raise KeyError(f"corner set {name!r} references unknown corner(s): {unknown}")
    CORNER_SETS[name] = tuple(corner_names)


class CornerSelectionError(KeyError, ValueError):
    """A corner selection that cannot be resolved: empty, blank, or naming a
    corner / corner set that is not registered.

    Subclasses ``KeyError`` (what :func:`resolve_corners` raised for unknown
    names before) and ``ValueError`` (what manifest validation raises), so
    existing ``except`` clauses keep working. ``str()`` is the plain message,
    not ``KeyError``'s quoted repr, so a CLI can print it as-is.
    """

    def __str__(self) -> str:
        return str(self.args[0]) if self.args else ""


def parse_corner_list(text: str) -> list[str]:
    """Split a comma-separated ``--corners`` value into names.

    Surrounding whitespace is ignored; an empty value or an empty element
    (``""``, ``"mos,"``, ``" , "``) is a :class:`CornerSelectionError` rather
    than silently meaning "the default".
    """
    names = [part.strip() for part in text.split(",")]
    if not any(names):
        raise CornerSelectionError("empty corner selection; name at least one corner or corner set")
    if not all(names):
        raise CornerSelectionError(f"corner selection {text!r} contains an empty name")
    return names


def select_corner_names(
    cli_names: list[str] | tuple[str, ...] | None,
    manifest_names: list[str] | tuple[str, ...] | None,
) -> list[str]:
    """Which corner / corner-set names a run should use.

    Precedence: an explicit CLI selection (``cli_names`` not ``None``) wins;
    otherwise the testbench manifest's ``corners`` selection; otherwise the
    generic :data:`DEFAULT_CORNER_SET`. A selection that is present but
    empty is an error, never a fallback to the next source.
    """
    for source, names in (("--corners", cli_names), ("manifest 'corners'", manifest_names)):
        if names is None:
            continue
        names = list(names)
        if not names:
            raise CornerSelectionError(f"{source}: empty corner selection")
        return names
    return [DEFAULT_CORNER_SET]


def resolve_corners(names: list[str] | tuple[str, ...] | None) -> list[Corner]:
    """Turn a list of corner *or* corner-set names into Corner objects.

    ``None`` means the generic :data:`DEFAULT_CORNER_SET`. An empty list, a
    blank name, or a name that is neither a registered corner nor a
    registered corner set raises :class:`CornerSelectionError`.
    """
    if names is None:
        names = [DEFAULT_CORNER_SET]
    names = list(names)
    if not names:
        raise CornerSelectionError("empty corner selection; name at least one corner or corner set")
    resolved: list[Corner] = []
    seen: set[str] = set()
    for name in names:
        if not isinstance(name, str) or not name.strip():
            raise CornerSelectionError(f"invalid corner name {name!r}")
        expanded = CORNER_SETS.get(name, (name,))
        for corner_name in expanded:
            if corner_name in seen:
                continue
            if corner_name not in CORNERS:
                raise CornerSelectionError(
                    f"unknown corner {corner_name!r}; "
                    f"known corners: {', '.join(sorted(CORNERS))}; "
                    f"known sets: {', '.join(sorted(CORNER_SETS))}"
                )
            seen.add(corner_name)
            resolved.append(CORNERS[corner_name])
    return resolved


def sabotage(corner_list: list[Corner]) -> list[Corner]:
    """Return the same corner *names* with every section forced to typical.

    This is the harness's negative control, not a feature: it reproduces the
    exact silent failure mode a corner sweep is most exposed to -- a runner
    that appears to sweep process corners but actually simulates typical
    everywhere (wrong model include, ignored parameter, wrong section name).
    A self-test should run once normally and once sabotaged; the sabotaged
    run's per-axis sensitivity checks (see report.axis_sensitivity) MUST
    fail. If they pass, corner switching is not taking effect and every
    downstream evidence record is worthless. Force ``--no-write`` whenever
    this is used -- a sabotaged run must never enter the evidence tree.
    """
    typical = CORNERS["tt"].sections
    return [
        Corner(name=corner.name, sections=typical, description=f"SABOTAGED ({corner.description})")
        for corner in corner_list
    ]


def supply_points(
    nominal_v: float = DEFAULT_NOMINAL_SUPPLY_V,
    tolerance: float = DEFAULT_SUPPLY_TOLERANCE,
) -> list[float]:
    """Nominal supply and its +/- tolerance rails, low to high."""
    if tolerance <= 0:
        return [round(nominal_v, 6)]
    return [
        round(nominal_v * (1.0 - tolerance), 6),
        round(nominal_v, 6),
        round(nominal_v * (1.0 + tolerance), 6),
    ]


def _format_supply(vdd: float) -> str:
    """Shortest fixed-point text of ``vdd`` with >= 2 and <= 6 decimals."""
    text = f"{vdd:.6f}".rstrip("0")
    whole, _, frac = text.partition(".")
    return f"{whole}.{frac.ljust(2, '0')}"


class DuplicateArtifactError(ValueError):
    """Two grid points map to the same per-point artifact id."""


def check_unique_artifact_ids(points: "list[PvtPoint]") -> None:
    """Raise :class:`DuplicateArtifactError` if any two points share a
    ``corner_id`` (and so would overwrite each other's deck and log)."""
    seen: dict[str, PvtPoint] = {}
    dupes: list[str] = []
    for point in points:
        cid = point.corner_id
        if cid in seen:
            dupes.append(cid)
        seen[cid] = point
    if dupes:
        raise DuplicateArtifactError(
            "duplicate PVT artifact id(s) in grid: "
            + ", ".join(sorted(set(dupes)))
            + "; remove duplicate corners/temperatures/supplies"
        )


@dataclass(frozen=True)
class PvtPoint:
    """One point in the PVT grid -- exactly one ngspice invocation."""

    corner: Corner
    temp_c: float
    vdd: float
    index: int = field(default=0, compare=False)

    @property
    def corner_id(self) -> str:
        """``<process>_<temp>c_<supply>v`` -- the per-corner log/evidence id.

        The supply keeps at least two decimals (``1.80``) and grows to as many
        as needed (up to 6, matching :func:`supply_points` rounding) so close
        supplies such as 1.801 and 1.804 get distinct ids. Grids whose
        supplies are exact to two decimals (the defaults) keep their
        historical ids.
        """
        return f"{self.corner.name}_{self.temp_c:g}c_{_format_supply(self.vdd)}v"

    def as_dict(self) -> dict:
        return {
            "corner": self.corner.name,
            "corner_sections": list(self.corner.sections),
            "temp_c": self.temp_c,
            "vdd": self.vdd,
            "corner_id": self.corner_id,
        }


def build_grid(
    corners: list[Corner],
    temperatures: list[float] | tuple[float, ...],
    supplies: list[float],
) -> list[PvtPoint]:
    """Full factorial P x V x T grid, in a stable, reproducible order."""
    return [
        PvtPoint(corner=corner, temp_c=float(temp), vdd=float(vdd), index=i)
        for i, (corner, temp, vdd) in enumerate(
            itertools.product(corners, temperatures, supplies)
        )
    ]


def default_pvt_grid(
    corner_names: list[str] | tuple[str, ...] | None = None,
    nominal_v: float = DEFAULT_NOMINAL_SUPPLY_V,
    tolerance: float = DEFAULT_SUPPLY_TOLERANCE,
    temperatures: list[float] | tuple[float, ...] = DEFAULT_TEMPERATURES_C,
) -> list[PvtPoint]:
    """This block's corner x supply x temperature grid in one call.

    ``corner_names`` selects corners or corner sets exactly as ``--corners``
    does (``None`` is :data:`DEFAULT_CORNER_SET`, the five MOS corners), and
    the axes default to the 3.3 V +/-10 % supply and the -40/27/125 C
    temperatures named at the top of this module. With the defaults the grid
    is the mandated 5 x 3 x 3 = 45 points, in :func:`build_grid`'s stable
    order; ``cli run`` composes the same grid from the testbench manifest.
    A bare string is a ``--corners``-style comma-separated selection.
    """
    if isinstance(corner_names, str):
        corner_names = parse_corner_list(corner_names)
    corners = resolve_corners(corner_names)
    return build_grid(corners, list(temperatures), supply_points(nominal_v, tolerance))
