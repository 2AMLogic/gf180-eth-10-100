"""Hermetic tests for this block's gf180mcuD extensions of the generic PVT
harness (``sim/harness/``): corner bundles, PDK resolution and revision,
toolchain pins, the manifest's shared-subcircuit inputs, and deck
composition. No PDK and no ngspice are required; the two tests that read the
installed library skip, with the reason, when gf180mcuD is absent.

Run: ``python3 -m pytest sim/tests/test_harness_gf180.py`` from the repo root.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from harness import cli, corners, pdk, runner, testbench, toolchain
from harness.corners import Corner
from harness.pdk import Pdk, PdkNotFound

SIM_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = SIM_DIR.parent
SECTION_RE = re.compile(r"^(typical|ff|ss|fs|sf)$|^(res|bjt|diode|moscap|mimcap)_(typical|ff|ss)$")
PASSIVE_CORNERS = ("res_ff", "res_ss", "bjt_ff", "bjt_ss")


def fake_pdk(root: Path, sources: str | None = "open_pdks deadbeef\n") -> Pdk:
    (root / "libs.tech" / "ngspice").mkdir(parents=True, exist_ok=True)
    (root / "libs.tech" / "ngspice" / "sm141064.ngspice").write_text("* fake\n")
    (root / "libs.tech" / "ngspice" / "design.ngspice").write_text("* fake\n")
    if sources is not None:
        (root / "SOURCES").write_text(sources)
    return Pdk(
        name="gf180", path=root, variant="gf180mcuD", source="test",
        model_lib_rel="libs.tech/ngspice/sm141064.ngspice",
        design_include_rel="libs.tech/ngspice/design.ngspice",
    )


def installed_pdk():
    try:
        return pdk.find_pdk()
    except (PdkNotFound, pdk.PdkConfigError) as exc:
        pytest.skip(f"gf180mcuD is not installed: {exc}")


def write_experiment(root: Path, manifest: dict, fragment: str = "V1 in 0 1\n", subckts=None):
    directory = root / "exp" / "testbench"
    directory.mkdir(parents=True)
    (directory / "frag.spice").write_text(fragment)
    for name, text in (subckts or {}).items():
        target = directory.parent / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    (directory / "tb.json").write_text(json.dumps(manifest))
    return directory


def manifest(**overrides) -> dict:
    base = {
        "name": "exp", "netlist": "frag.spice",
        "measure": {"v": "v(in)"}, "checks": {"v": {"max": 1.0}},
    }
    base.update(overrides)
    return base


class TestGf180Corners:
    def test_pvt_axes_are_the_blocks(self):
        assert corners.DEFAULT_NOMINAL_SUPPLY_V == 3.3
        assert corners.DEFAULT_SUPPLY_TOLERANCE == 0.10
        assert corners.DEFAULT_TEMPERATURES_C == (-40.0, 27.0, 125.0)
        assert corners.supply_points() == [2.97, 3.3, 3.63]
        assert corners.supply_points(3.3, 0.0) == [3.3]

    def test_five_corners_times_supply_times_temperature_in_one_call(self):
        grid = corners.default_pvt_grid()
        assert len(grid) == 5 * 3 * 3 == 45
        assert [p.corner.name for p in grid[:3]] == ["tt", "tt", "tt"]
        assert grid[0].corner_id == "tt_-40c_2.97v" and grid[-1].corner_id == "sf_125c_3.63v"
        assert len({p.corner_id for p in grid}) == 45
        assert [(p.temp_c, p.vdd) for p in grid[:3]] == [(-40.0, 2.97), (-40.0, 3.3), (-40.0, 3.63)]
        assert len(corners.default_pvt_grid("tt")) == 9
        assert len(corners.default_pvt_grid(["tt", "ff"])) == 18
        assert len(corners.default_pvt_grid("full")) == 81
        assert len(corners.default_pvt_grid("mos", temperatures=[27.0])) == 15
        with pytest.raises(corners.CornerSelectionError):
            corners.default_pvt_grid("typical")

    def test_every_corner_is_one_gf180mcuD_section_per_family(self):
        assert corners.FAMILIES == ("mos", "res", "bjt", "diode", "moscap", "mimcap")
        assert set(corners.CORNERS) == {"tt", "ff", "ss", "fs", "sf", *PASSIVE_CORNERS}
        for name, corner in corners.CORNERS.items():
            assert len(corner.sections) == len(corners.FAMILIES), name
            assert len(set(corner.sections)) == len(corners.FAMILIES), name
            for section in corner.sections:
                assert SECTION_RE.match(section), (name, section)

    def test_the_bundle_semantics(self):
        typical = ("typical", "res_typical", "bjt_typical", "diode_typical",
                   "moscap_typical", "mimcap_typical")
        assert corners.CORNERS["tt"].sections == typical
        assert corners.CORNERS["ff"].sections == ("ff", "res_ff", "bjt_ff", "diode_ff",
                                                  "moscap_ff", "mimcap_ff")
        assert corners.CORNERS["ss"].sections == ("ss", "res_ss", "bjt_ss", "diode_ss",
                                                  "moscap_ss", "mimcap_ss")
        for name in ("fs", "sf"):
            assert corners.CORNERS[name].sections == (name,) + typical[1:]
        for name in PASSIVE_CORNERS:
            differing = [
                f for f, a, b in zip(corners.FAMILIES, typical, corners.CORNERS[name].sections, strict=True)
                if a != b
            ]
            assert differing == [name.rsplit("_", 1)[0]], name

    def test_sets_and_selection_rules(self):
        assert corners.CORNER_SETS["mos"] == ("tt", "ff", "ss", "fs", "sf")
        assert corners.CORNER_SETS["tt"] == ("tt",)
        assert set(corners.CORNER_SETS["full"]) == set(corners.CORNERS)
        assert corners.DEFAULT_CORNER_SET == "mos"
        assert [c.name for c in corners.resolve_corners(["mos", "tt"])] == ["tt", "ff", "ss", "fs", "sf"]
        assert [c.name for c in corners.resolve_corners(None)] == ["tt", "ff", "ss", "fs", "sf"]
        assert corners.parse_corner_list(" tt , ss ") == ["tt", "ss"]
        with pytest.raises(corners.CornerSelectionError):
            corners.resolve_corners(["mos", ""])
        with pytest.raises(corners.CornerSelectionError):
            corners.parse_corner_list("mos,")
        with pytest.raises(corners.CornerSelectionError):
            corners.select_corner_names([], None)
        assert corners.select_corner_names(None, ["tt"]) == ["tt"]

    def test_sabotage_forces_every_corner_to_typical_but_keeps_its_name(self):
        sabotaged = corners.sabotage(corners.resolve_corners(["mos"]))
        assert [c.name for c in sabotaged] == ["tt", "ff", "ss", "fs", "sf"]
        assert {c.sections for c in sabotaged} == {corners.CORNERS["tt"].sections}
        assert all(c.description.startswith("SABOTAGED") for c in sabotaged)
        assert corners.sabotage([]) == []

    def test_registering_a_block_corner_needs_one_section_per_family(self):
        typical = corners.CORNERS["tt"].sections
        with pytest.raises(ValueError):
            corners.register_corner("cap_ss", ("mimcap_ss",))
        try:
            corners.register_corner("mim_ss", typical[:5] + ("mimcap_ss",), "MIM slow", sets=("passives",))
            corners.register_corner_set("mims", ("tt", "mim_ss"))
            assert corners.CORNERS["mim_ss"].sections[-1] == "mimcap_ss"
            assert corners.CORNER_SETS["passives"] == ("mim_ss",)
            assert [c.name for c in corners.resolve_corners(["mims"])] == ["tt", "mim_ss"]
            with pytest.raises(KeyError):
                corners.register_corner_set("bad", ("nosuch",))
        finally:
            corners.CORNERS.pop("mim_ss", None)
            corners.CORNER_SETS.pop("passives", None)
            corners.CORNER_SETS.pop("mims", None)

    def test_duplicate_artifact_ids_are_refused(self):
        grid = corners.default_pvt_grid("tt")
        with pytest.raises(corners.DuplicateArtifactError):
            corners.check_unique_artifact_ids(grid + grid[:1])
        corners.check_unique_artifact_ids(grid)
        point = corners.PvtPoint(Corner("tt", ("typical",)), 27.0, 3.3)
        assert point.corner_id == "tt_27c_3.30v"
        assert point.as_dict() == {
            "corner": "tt", "corner_sections": ["typical"], "temp_c": 27.0, "vdd": 3.3,
            "corner_id": "tt_27c_3.30v",
        }

    def test_cli_offers_thread_control_on_run_and_selftest(self):
        parser = cli.build_parser()
        for command in ("run", "selftest"):
            args = parser.parse_args([command, "exp", "--num-threads", "1"])
            assert args.num_threads == 1
        assert parser.parse_args(["run", "exp"]).num_threads == 0
        with pytest.raises(SystemExit):
            parser.parse_args(["selftest", "exp", "--num-threads", "-1"])


class TestPdkResolution:
    def test_version_is_the_open_pdks_revision_alone(self, tmp_path):
        assert fake_pdk(tmp_path).version == "deadbeef"
        assert fake_pdk(tmp_path, "something else\nopen_pdks x\n").version == "something else"
        assert fake_pdk(tmp_path, "open_pdks\n").version == "open_pdks"
        (tmp_path / "SOURCES").unlink()
        assert fake_pdk(tmp_path, None).version == "unknown"

    def test_lib_sections_lists_top_level_sections_case_insensitively(self, tmp_path):
        found = fake_pdk(tmp_path)
        found.model_lib.write_text(
            "* header\n.LIB typical\n .lib 'sm141064.ngspice' nfet_03v3_t\n.ENDL typical\n"
            ".lib moscap_typical\n.lib res_typical\n.lib 'sm141064_mim.ngspice' cap_mim_new\n"
            ".lib res\n"
        )
        assert found.lib_sections() == frozenset({"typical", "moscap_typical", "res_typical", "res"})
        found.model_lib.unlink()
        assert found.lib_sections() == frozenset()

    def test_committed_pdk_json_configures_the_3v3_variant(self):
        config = json.loads((SIM_DIR / "pdk.json").read_text())
        assert config["name"] == "gf180"
        assert config["default_variant"] == "gf180mcuD"
        assert config["model_lib"] == "libs.tech/ngspice/sm141064.ngspice"
        assert config["design_include"] == "libs.tech/ngspice/design.ngspice"
        found = installed_pdk()
        assert found.variant == "gf180mcuD"
        assert found.design_include == found.path / "libs.tech" / "ngspice" / "design.ngspice"
        assert found.design_include.is_file() and found.model_lib.is_file()
        assert re.fullmatch(r"[0-9a-f]{40}", found.version)

    def test_environment_overrides_win_over_the_committed_config(self, tmp_path, monkeypatch):
        fake = fake_pdk(tmp_path / "elsewhere" / "gf180mcuD", "open_pdks feedface\n")
        monkeypatch.setenv("GF180_PDK_PATH", str(fake.path))
        found = installed_pdk()
        assert found.path == fake.path and found.source == "GF180_PDK_PATH" and found.version == "feedface"
        monkeypatch.setenv("PDK_ROOT", str(tmp_path / "elsewhere"))
        monkeypatch.setenv("GF180_PDK_PATH", str(tmp_path / "nope"))
        with pytest.raises(PdkNotFound, match="does not look like a gf180 variant"):
            pdk.find_pdk()
        monkeypatch.delenv("GF180_PDK_PATH")
        found = installed_pdk()
        assert found.path == fake.path and found.source == "PDK_ROOT"

    def test_a_missing_config_names_the_required_key(self, tmp_path):
        with pytest.raises(pdk.PdkConfigError, match="missing required key 'name'"):
            pdk.find_pdk(tmp_path)
        (tmp_path / "pdk.json").write_text("{")
        with pytest.raises(pdk.PdkConfigError, match="not valid JSON"):
            pdk.find_pdk(tmp_path)

    def test_installed_library_has_every_corner_section(self):
        sections = installed_pdk().lib_sections()
        missing = sorted({s for c in corners.CORNERS.values() for s in c.sections} - sections)
        assert missing == [], missing
        assert {"typical", "ff", "ss", "fs", "sf"} <= sections


class TestToolchainPins:
    def test_committed_pins_are_well_formed_and_satisfied_here(self):
        pins = toolchain.load_pins()
        assert set(pins) == {"pdk_version", "ngspice_min_major", "python_min"}
        assert re.fullmatch(r"[0-9a-f]{40}", pins["pdk_version"])
        assert isinstance(pins["ngspice_min_major"], int) and pins["ngspice_min_major"] >= 1
        found = installed_pdk()
        assert toolchain.check(found.version, f"ngspice-{pins['ngspice_min_major']}", pins["python_min"], pins) == []
        drifts = toolchain.check("feedface", f"ngspice-{pins['ngspice_min_major'] - 1}", "3.0", pins)
        assert [d.tool for d in drifts] == ["pdk", "ngspice", "python"]
        assert [d.tool for d in toolchain.check("unknown", f"ngspice-{pins['ngspice_min_major']}", pins["python_min"], pins)] == ["pdk"]

    def test_malformed_pins_are_refused(self, tmp_path, monkeypatch):
        path = tmp_path / "toolchain.json"
        monkeypatch.setattr(toolchain, "SIM_DIR", tmp_path)
        assert toolchain.load_pins() == {}
        for text in (
            '{"ngspice_min_major": true}', '{"ngspice_min_major": 1.5}', '{"pdk_version": " "}',
            '{"python_min": "three"}', '{"nope": 1}', '{"pdk_version": "a", "pdk_version": "b"}',
        ):
            path.write_text(text)
            with pytest.raises(toolchain.PinsError):
                toolchain.load_pins()
        path.write_text('{"_comment": ["nothing pinned"]}')
        assert toolchain.load_pins() == {}


class TestSharedSubckts:
    def test_manifest_subckts_are_captured_hashed_frozen_and_included(self, tmp_path):
        directory = write_experiment(
            tmp_path, manifest(subckts=["../common/fix.spice"]),
            fragment="X1 in out fix\nV1 in 0 1\n", subckts={"common/fix.spice": "* fix\n.subckt fix a b\nR1 a b 1k\n.ends\n"},
        )
        tb = testbench.load(directory)
        assert tb.subckts == (directory.parent / "common" / "fix.spice",)
        assert tb.subckt_paths == tb.subckts
        entry = tb.provenance()["subckts"][0]
        assert entry == {"path": "fix.spice", "sha256": __import__("hashlib").sha256(tb.subckt_bytes[0]).hexdigest()}
        point = corners.PvtPoint(corners.CORNERS["tt"], 27.0, 3.3)
        deck = runner.compose_deck(tb, fake_pdk(tmp_path / "pdk"), point)
        lines = deck.splitlines()
        shared = lines.index(f'.include "{tb.subckts[0]}"')
        assert lines[shared - 1].startswith("* ---- shared subcircuits")
        assert shared < lines.index(f'.include "{tb.netlist}"')
        assert all(shared > i for i, line in enumerate(lines) if line.startswith(".lib "))
        frozen = testbench.freeze(tb, tmp_path / "frozen")
        assert sorted(p.name for p in frozen.iterdir()) == ["fix.spice", "frag.spice", "tb.json"]
        assert tb.subckt_paths == (frozen / "fix.spice",)
        deck = runner.compose_deck(tb, fake_pdk(tmp_path / "pdk"), point)
        assert f'.include "{frozen / "fix.spice"}"' in deck.splitlines()
        assert f'.include "{tb.subckts[0]}"' not in deck

    def test_a_manifest_without_subckts_behaves_as_before(self, tmp_path):
        tb = testbench.load(write_experiment(tmp_path, manifest()))
        assert tb.subckts == () and tb.subckt_paths == () and tb.captured_subckts() == ()
        assert "subckts" not in tb.provenance()
        deck = runner.compose_deck(tb, fake_pdk(tmp_path / "pdk"), corners.PvtPoint(corners.CORNERS["tt"], 27.0, 3.3))
        assert "shared subcircuits" not in deck

    def test_subckt_shapes_that_are_refused_at_load(self, tmp_path):
        cases = {
            "[]": ValueError, '"fix.spice"': ValueError, "[1]": ValueError, '["  "]': ValueError,
            '["../missing.spice"]': FileNotFoundError, '[".."]': FileNotFoundError,
            '["../frag.spice"]': ValueError, '["../common", "../common"]': FileNotFoundError,
        }
        for value, error in cases.items():
            raw = json.dumps(manifest()).replace('"measure"', f'"subckts": {value}, "measure"')
            directory = tmp_path / value / "exp" / "testbench"
            directory.mkdir(parents=True)
            (directory / "frag.spice").write_text("V1 in 0 1\n")
            (directory.parent / "common").mkdir()
            (directory.parent / "frag.spice").write_text("* another file with the fragment's basename\n")
            (directory / "tb.json").write_text(raw)
            with pytest.raises(error):
                testbench.load(directory)

    def test_subckts_follow_the_fragment_ownership_rules(self, tmp_path):
        for text in (".temp 27\n", ".include models\n", ".param vdd_val=3.3\n", ".LIB typical\n", ".end\n"):
            directory = write_experiment(
                tmp_path / text.strip().replace(" ", "_").replace(".", "_"),
                manifest(subckts=["../common/bad.spice"]), subckts={"common/bad.spice": text},
            )
            with pytest.raises(ValueError, match=r"bad\.spice: shared subcircuit files (must not contain|must not assign)"):
                testbench.load(directory)
        directory = write_experiment(
            tmp_path / "scoped", manifest(subckts=["../common/ok.spice"]),
            subckts={"common/ok.spice": ".subckt fix a b\n.param vdd_val=1\n.ends fix\n"},
        )
        assert testbench.load(directory).subckts

    def test_a_misspelt_key_is_still_refused(self, tmp_path):
        directory = write_experiment(tmp_path, manifest(subckt=["../common/fix.spice"]))
        with pytest.raises(ValueError, match="unknown top-level manifest field\\(s\\) 'subckt'"):
            testbench.load(directory)


class TestDeckComposition:
    def test_deck_selects_every_family_section_after_the_design_include(self, tmp_path):
        tb = testbench.load(write_experiment(tmp_path, manifest()))
        point = corners.PvtPoint(corners.CORNERS["sf"], -40.0, 2.97)
        deck = runner.compose_deck(tb, fake_pdk(tmp_path / "pdk"), point).splitlines()
        libs = [line for line in deck if line.startswith(".lib ")]
        assert [line.split()[-1] for line in libs] == list(corners.CORNERS["sf"].sections)
        design = [line for line in deck if line.startswith(".include")][0]
        assert deck.index(design) < deck.index(libs[0])
        assert "design.ngspice" in design
        assert deck[2] == "* temp=-40.0 C  vdd=2.97 V  pdk=gf180mcuD@deadbeef"

    def test_hand_built_subckts_cannot_bypass_the_rules(self, tmp_path):
        directory = write_experiment(tmp_path, manifest(subckts=["../common/bad.spice"]),
                                     subckts={"common/bad.spice": ".temp 27\n"})
        (directory / "tb.json").write_text(json.dumps(manifest()))
        tb = testbench.load(directory)
        tb.subckts = (directory.parent / "common" / "bad.spice",)
        with pytest.raises(ValueError, match="shared subcircuit files must not contain"):
            runner.compose_deck(tb, fake_pdk(tmp_path / "pdk"), corners.PvtPoint(corners.CORNERS["tt"], 27.0, 3.3))


class TestCommittedSmokeExperiment:
    def test_the_manifest_loads_and_names_the_channel_fixture(self):
        tb = testbench.load(SIM_DIR / "smoke-tx-channel")
        assert tb.name == "smoke-tx-channel" and tb.experiment == "smoke-tx-channel"
        assert tb.subckts == (SIM_DIR / "common" / "channel_100basetx.spice",)
        assert tb.corners == ("mos",) and tb.nominal_supply_v == 3.3 and tb.supply_tolerance == 0.1
        assert tb.temperatures_c == (-40.0, 27.0, 125.0)
        assert tb.params == {"chan_len_m": 100}
        assert tb.options == ("method=gear", "abstol=1e-10")
        assert tb.analyses[0].startswith("tran ")
        assert tb.evidence.record_kind == "corner-matrix"
        assert tb.netlist_provenance == "schematic"

    def test_every_measurement_is_defined_and_every_check_has_limits(self):
        tb = testbench.load(SIM_DIR / "smoke-tx-channel")
        vectors = set(re.findall(r"meas tran (\w+)", "\n".join(tb.analyses)))
        plain = set(re.findall(r"^\w+$", "\n".join(tb.measure.values()), re.M))
        assert plain <= vectors, plain - vectors
        assert set(tb.checks) == set(tb.measure)
        assert all("description" in spec and any(k in spec for k in ("min", "max")) for spec in tb.checks.values())
        assert "channel_100basetx" in tb.captured_netlist().decode()
        assert tb.captured_subckts()[0] == (SIM_DIR / "common" / "channel_100basetx.spice").read_bytes()

    def test_discovery_finds_it(self):
        assert SIM_DIR / "smoke-tx-channel" in testbench.discover(SIM_DIR)
