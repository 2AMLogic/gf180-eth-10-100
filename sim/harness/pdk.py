"""Generic PDK discovery.

GENERIC CORE. No PDK path is ever hardcoded into a netlist or a testbench;
everything resolves through this module so the harness runs unchanged on a
developer box, a CI runner, or a fresh agent container. Unlike a
single-PDK harness, this module does not know the PDK's name, model file
names, or variant scheme in advance — those live in ``sim/pdk.json``, a
config file the block author writes once when bootstrapping (see
"EXTENSION POINT" below).

Resolution order (first hit wins):

1. ``<PDK_NAME_UPPER>_PDK_PATH`` -- absolute path to the *variant* directory
   itself, e.g. ``GF180_PDK_PATH=~/.volare/gf180mcuD`` when
   ``sim/pdk.json``'s ``"name"`` is ``"gf180"``.
2. ``PDK_ROOT`` (+ ``PDK``, default from config) -- the conventional
   open_pdks / volare / ciel / OpenLane environment.
3. ``sim/pdk.local.json`` -- machine-local override, git-ignored.
4. ``sim/pdk.json`` -- committed defaults: name, variant, search roots, and
   the relative paths to the files that make a variant directory "valid".
5. Built-in search roots -- volare store, ciel store, common install
   prefixes.

EXTENSION POINT -- ``sim/pdk.json`` (block-authored, not part of this core):

    {
      "name": "gf180",                          // required; drives the
                                                  // <NAME>_PDK_PATH env var
      "default_variant": "gf180mcuD",            // required
      "model_lib": "libs.tech/ngspice/sm141064.ngspice",   // required,
                                                  // relative to the variant
                                                  // dir -- the file
                                                  // corners.py's ``.lib``
                                                  // sections are read from
      "design_include": "libs.tech/ngspice/design.ngspice", // optional --
                                                  // global switches/params
                                                  // included ahead of the
                                                  // model library, if the
                                                  // PDK ships one
      "search_roots": ["/extra/pdk/store"]       // optional, prepended to
                                                  // the built-in roots
    }

A block with PDK-specific derived properties -- gf180-sar-adc's
``Pdk.mim_stack`` / ``Pdk.mim_subckt()``, which map a variant to the metal
pair its MIM capacitor model sits between -- adds them by subclassing
:class:`Pdk` or wrapping :func:`find_pdk`'s result, not by editing this
module. That is exactly the kind of block-specific derived data this core
has no way to know in advance.

THIS BLOCK -- gf180mcuD, the 3.3 V mixed-signal variant (CLAUDE.md: 3.3 V /
5 V / 6 V devices, no 1.8 V core FETs). ``sim/pdk.json`` carries the
configuration above verbatim, so ``find_pdk()`` resolves ``gf180mcuD`` from
``GF180_PDK_PATH``, ``PDK_ROOT``/``PDK``, ``sim/pdk.local.json`` or a search
root, and the deck includes the variant's ``design.ngspice`` ahead of the
model library's corner sections. Two things this PDK's install layout
settled, both kept generic here because no other PDK is affected:

- :meth:`Pdk.version` returns the *revision alone* when ``SOURCES`` records
  it the way a volare / ciel install does (``open_pdks <revision>`` on the
  first line), so ``sim/toolchain.json``'s ``pdk_version`` pin names just
  the revision. Any other first line is returned as written.
- :meth:`Pdk.lib_sections` lists the model library's top-level ``.lib`` names,
  including upper-case declarations such as ``.LIB typical``. The simulator
  tests use it to check that the installed library contains every corner section.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

HARNESS_DIR = Path(__file__).resolve().parent
SIM_DIR = HARNESS_DIR.parent
REPO_ROOT = SIM_DIR.parent

CONFIG_FILENAME = "pdk.json"
LOCAL_CONFIG_FILENAME = "pdk.local.json"

# Search roots used when nothing else pins the PDK down. Each is a directory
# expected to *contain* variant directories.
BUILTIN_SEARCH_ROOTS: tuple[str, ...] = (
    "~/.volare",
    "~/.ciel",
    "/usr/share/pdk",
    "/usr/local/share/pdk",
    "~/share/pdk",
    "/opt/pdk",
)

#: A top-level ``.lib <section>`` line (no file argument), in any letter
#: case and at the start of the line -- the sections a deck can select with
#: ``.lib <library> <section>``. Nested ``.lib 'file' section`` lines carry
#: a file argument and, in the PDK's own libraries, leading whitespace.
_TOP_LEVEL_LIB_RE = re.compile(r"^\.lib\s+([A-Za-z_]\w*)\s*$", re.IGNORECASE | re.MULTILINE)

INSTALL_HINT = """\
PDK not found (or sim/pdk.json is not configured yet).

sim/pdk.json must name the PDK and the model file this harness resolves
paths against, e.g.:

    {
      "name": "<pdk-name>",
      "default_variant": "<variant>",
      "model_lib": "path/relative/to/the/variant/dir/models.ngspice"
    }

Once configured, point the harness at an install with one of:

    export <NAME>_PDK_PATH=/path/to/<variant>       # exact variant dir
    # or the conventional pair:
    export PDK_ROOT=/path/to/pdk-root
    export PDK=<variant>

...or commit-free machine-local config in sim/pdk.local.json (same shape as
sim/pdk.json; local wins on every key).
"""


class PdkConfigError(RuntimeError):
    """``sim/pdk.json`` is missing a key this module cannot proceed without."""


class PdkNotFound(RuntimeError):
    """Raised when no usable PDK install can be located."""


@dataclass(frozen=True)
class Pdk:
    """A located PDK install."""

    name: str            # e.g. "gf180" -- from sim/pdk.json's "name"
    path: Path            # the resolved variant directory
    variant: str          # e.g. "gf180mcuD"
    source: str           # how it was found (for provenance)
    model_lib_rel: str    # relative path to the model .lib file, from config
    design_include_rel: str | None = None
    sources_snapshot: str = field(default="", repr=False)  # set by batch preflight

    @property
    def model_lib(self) -> Path:
        """Model ``.lib`` file. ``corners.py`` sections are read from here."""
        return self.path / self.model_lib_rel

    @property
    def design_include(self) -> Path | None:
        """Global switches/params include, if the PDK config names one."""
        return (self.path / self.design_include_rel) if self.design_include_rel else None

    @property
    def version(self) -> str:
        """Best-effort install revision, if the PDK records one in SOURCES.

        A volare / ciel install writes ``open_pdks <revision>`` on the first
        line; the revision alone is returned, so ``sim/toolchain.json``'s
        ``pdk_version`` pin names just the revision. Any other first line is
        returned as written (see the module docstring, THIS BLOCK).
        """
        text = self.sources_snapshot
        if not text:
            sources = self.path / "SOURCES"
            text = sources.read_text().strip() if sources.is_file() else ""
        if text:
            first = text.splitlines()[0].strip()
            parts = first.split()
            if len(parts) >= 2 and parts[0] == "open_pdks":
                return parts[1]
            return first
        return "unknown"

    def lib_sections(self) -> frozenset[str]:
        """Top-level ``.lib`` section names of :attr:`model_lib`, lower-cased.

        These are the names a deck may select with ``.lib <file> <section>``
        at the library's top level (``.lib typical`` / ``.LIB typical``);
        sections nested inside another ``.lib`` block are indented in the
        PDK's own files and are not listed. A missing or unreadable library
        is an empty set, so the caller turns it into its own diagnostic.
        """
        try:
            text = self.model_lib.read_text(errors="replace")
        except OSError:
            return frozenset()
        return frozenset(
            match.group(1).lower()
            for match in _TOP_LEVEL_LIB_RE.finditer(text)
        )

    def provenance(self) -> dict:
        return {
            "name": self.name,
            "path": str(self.path),
            "variant": self.variant,
            "version": self.version,
            "discovered_via": self.source,
        }


def _expand(path: str) -> Path:
    """Expand ``~``/``$VAR``, then anchor to an absolute, lexically normalized path.

    The result is relative to the cwd at discovery time, never the cwd of a
    later simulator subprocess (which runs in its own workdir). Uses
    ``os.path.abspath`` semantics: ``..``/``.`` are collapsed textually and
    symlinks are NOT resolved, so a symlinked install keeps its spelling.
    """
    return Path(os.path.abspath(os.path.expandvars(os.path.expanduser(path))))


def _load_config(sim_dir: Path) -> dict:
    """Merge ``sim/pdk.json`` with ``sim/pdk.local.json`` (local wins)."""
    config: dict = {}
    for name in (CONFIG_FILENAME, LOCAL_CONFIG_FILENAME):
        candidate = sim_dir / name
        if candidate.is_file():
            try:
                config.update(json.loads(candidate.read_text()))
            except json.JSONDecodeError as exc:  # pragma: no cover - config typo
                raise PdkConfigError(f"{candidate} is not valid JSON: {exc}") from exc
    return config


def _require_config(config: dict, key: str, path_hint: Path) -> str:
    value = config.get(key)
    if not value:
        raise PdkConfigError(
            f"{path_hint / CONFIG_FILENAME}: missing required key {key!r}.\n\n" + INSTALL_HINT
        )
    return value


def _is_valid_variant_dir(path: Path, model_lib_rel: str) -> bool:
    return (path / model_lib_rel).is_file()


def find_pdk(sim_dir: Path | None = None) -> Pdk:
    """Locate a PDK install, or raise :class:`PdkNotFound` / :class:`PdkConfigError`."""
    sim_dir = sim_dir or SIM_DIR
    config = _load_config(sim_dir)

    name = _require_config(config, "name", sim_dir)
    model_lib_rel = _require_config(config, "model_lib", sim_dir)
    design_include_rel = config.get("design_include")
    variant = os.environ.get("PDK") or config.get("variant") or config.get("default_variant")
    if not variant:
        raise PdkConfigError(
            f"{sim_dir / CONFIG_FILENAME}: missing 'default_variant' (or set $PDK)."
        )

    env_var = f"{name.upper()}_PDK_PATH"
    direct = os.environ.get(env_var)
    if direct:
        path = _expand(direct)
        if not _is_valid_variant_dir(path, model_lib_rel):
            raise PdkNotFound(
                f"${env_var}={direct} does not look like a {name} variant directory "
                f"(expected {path / model_lib_rel}).\n\n" + INSTALL_HINT
            )
        return Pdk(
            name=name, path=path, variant=path.name, source=env_var,
            model_lib_rel=model_lib_rel, design_include_rel=design_include_rel,
        )

    tried: list[str] = []

    pdk_root = os.environ.get("PDK_ROOT")
    if pdk_root:
        path = _expand(pdk_root) / variant
        tried.append(str(path))
        if _is_valid_variant_dir(path, model_lib_rel):
            return Pdk(
                name=name, path=path, variant=variant, source="PDK_ROOT",
                model_lib_rel=model_lib_rel, design_include_rel=design_include_rel,
            )

    roots = list(config.get("search_roots") or ()) + list(BUILTIN_SEARCH_ROOTS)
    for root in roots:
        path = _expand(root) / variant
        tried.append(str(path))
        if _is_valid_variant_dir(path, model_lib_rel):
            return Pdk(
                name=name, path=path, variant=variant, source=f"search_root:{root}",
                model_lib_rel=model_lib_rel, design_include_rel=design_include_rel,
            )

    raise PdkNotFound(
        "Looked for %s variant %r in:\n  %s\n\n%s"
        % (name, variant, "\n  ".join(tried), INSTALL_HINT)
    )

