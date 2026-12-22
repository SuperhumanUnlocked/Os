"""BL-207 AP-1e: package links rebuilt offline. No uv, npm, guest or network runs here.

A wrong link is silent: it names a package nobody asked for, or hides one that
is asked for, in evidence a later graph trusts. So the subject of these tests is
what must *not* be resolved -- a second candidate, a marker of another platform,
a path out of the authorized tree -- beside the paths that must be found.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from os_organism.Epoptis.dependency_reporting import inventory as inv
from os_organism.Epoptis.dependency_reporting import package_links as pl
from os_organism.Epoptis.dependency_reporting import worlds as w

REG = {"registry": "https://pypi.org/simple"}
REVISION = "a" * 40


class _Observer:
    """A world with an environment of a known origin, observed without a child."""

    def __init__(self, origin: str = "dev-checkout") -> None:
        self.origin = origin

    def observe(self, world_id, world_root):
        check = lambda name: w.WorldCheck(name, w.CONFORMS, "ok", "stub")  # noqa: E731
        return w.WorldState(world_id, str(world_root), True, str(world_root / ".venv/python"), [], [], None,
                            check("lock-currency"), check("environment"), check("interpreter-conformity"),
                            {"kind": self.origin, "projection_flags": [], "reason": "stub"})


def _collect(tmp_path, *subjects, rows=(), roots=None, checkout=None):
    scope = {"repository": {"root": str(tmp_path / "repo"), "revision": REVISION}}
    observations = pl.Observations(list(rows), roots or {}, {s["id"]: s for s in subjects}, checkout)
    return pl.collect_package_links(scope, observations, tmp_path / "scratch")


def _edges(answer, layer):
    """``{(from, to)}`` of one layer by native id; ``None`` marks a reference without one target."""
    names = {n["id"]: n["native_id"].split("@")[0] for n in answer["nodes"]}
    return {(names.get(e["from"], e["from"]), names.get(e["to"], e["to"])) for e in answer["links"]
            if e["layer"] == layer and e["kind"] != "package-root"}


def _codes(answer):
    return sorted(g["code"] for g in answer["gaps"])


# ==========================================================================
# uv
# ==========================================================================

LOCK = """\
version = 1

[[package]]
name = "proj"
version = "0.1.0"
source = { virtual = "." }
dependencies = [{ name = "a", extra = ["fast"] }, { name = "b", marker = "sys_platform == 'linux'" }]
[package.dev-dependencies]
dev = [{ name = "b" }]

[[package]]
name = "a"
version = "1.0"
source = { registry = "https://pypi.org/simple" }
dependencies = [{ name = "c" }]
[package.optional-dependencies]
fast = [{ name = "b" }]

[[package]]
name = "b"
version = "2.0"
source = { registry = "https://pypi.org/simple" }

[[package]]
name = "c"
version = "3.0"
source = { registry = "https://pypi.org/simple" }
dependencies = [{ name = "a" }]
"""
PYPROJECT = ('[project]\nname = "proj"\ndependencies = ["a[fast]>=1", "b; sys_platform == \'linux\'"]\n'
             '[dependency-groups]\ndev = ["b"]\n')


def _tree(world: Path, schema="preview") -> dict:
    """uv's answer on Windows: the linux-only edge project -> b is pruned."""
    def node(name, version, *deps, kind="package", source=None):
        return {"name": name, "version": version, "source": source or {"registry": {"url": REG["registry"]}},
                "kind": kind, "dependencies": [{"id": d} for d in deps]}
    own = {"virtual": world.as_posix()}
    return {"schema": {"version": schema}, "roots": [{"id": "proj"}, {"id": "proj:dev"}], "resolution": {
        "proj": node("proj", "0.1.0", "a[fast]", source=own),
        "proj:dev": node("proj", "0.1.0", "b", kind={"group": "dev"}, source=own),
        "a": node("a", "1.0", "c"), "a[fast]": node("a", "1.0", "a", "b", kind={"extra": "fast"}),
        "b": node("b", "2.0"), "c": node("c", "3.0", "a"),
    }}


def _uv_world(tmp_path, monkeypatch, *, lock=LOCK, origin="dev-checkout", schema="preview"):
    world = tmp_path / "repo" / "w"
    world.mkdir(parents=True)
    (world / "uv.lock").write_text(lock, encoding="utf-8")
    (world / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    monkeypatch.setattr(w, "run_uv", lambda argv, timeout=0: (True, "chatter\n" + json.dumps(_tree(world, schema)), 0))
    return inv.uv_world_subject({"id": "uv-world-w", "world_id": "w"}, world, _Observer(origin), None, [])


def test_uv_keeps_possible_lock_edges_apart_from_the_projection(tmp_path, monkeypatch):
    """Catches a pruned edge read as installed, an extra or group flattened away, and a cycle that ends the walk."""
    subject = _uv_world(tmp_path, monkeypatch)
    answer = _collect(tmp_path, subject)
    assert answer["gaps"] == []
    projection, lock = _edges(answer, "projection"), _edges(answer, "lock")
    assert ("proj==0.1.0", "b==2.0") in lock - projection
    shared = {("proj==0.1.0", "a[fast]==1.0"), ("a[fast]==1.0", "b==2.0"), ("a==1.0", "c==3.0"), ("c==3.0", "a==1.0"),
              ("proj:dev==0.1.0", "b==2.0")}
    assert shared <= projection & lock
    pruned = next(e for e in answer["links"] if e["layer"] == "lock" and e["condition"])
    assert (pruned["condition"], pruned["condition_state"]) == ("sys_platform == 'linux'", "conditional")
    declared = {(e["attributes"]["group"], e["attributes"]["specifier"], e["attributes"]["selected"])
                for e in answer["links"] if e["layer"] == "declaration"}
    assert declared == {(None, ">=1", True), (None, "", True), ("dev", "", True)}
    # Both sources describe one package as one node, and equal inputs give equal bytes.
    assert all(n["layers"] == ["lock", "projection"] for n in answer["nodes"])
    assert json.dumps(answer) == json.dumps(_collect(tmp_path, subject))


_SECOND_B = '\n[[package]]\nname = "b"\nversion = "2.1"\nsource = { registry = "https://pypi.org/simple" }\n'


@pytest.mark.parametrize(
    ("change", "codes", "layers"),
    [
        ({"origin": "unknown"}, {"package-projection-unavailable"}, {"lock", "declaration"}),
        ({"schema": "v9"}, {"package-schema-unsupported"}, {"lock", "declaration"}),
        ({"lock": LOCK.replace("version = 1\n", "version = 2\n", 1)}, {"package-schema-unsupported"}, {"projection"}),
        ({"lock": LOCK + _SECOND_B}, {"package-endpoint-ambiguous"}, {"projection", "lock", "declaration"}),
        ({"lock": LOCK.replace('{ name = "c" }', '{ name = "gone" }')}, {"package-endpoint-missing"},
         {"projection", "lock", "declaration"}),
        ({"lock": LOCK.replace('["fast"]', '["slow"]')}, {"package-endpoint-missing"},
         {"projection", "lock", "declaration"}),
    ],
    ids=["unknown-origin", "tree-schema", "lock-schema", "two-candidates", "missing-endpoint", "missing-extra"],
)
def test_an_unreadable_or_unanswered_uv_source_is_a_gap_and_its_peers_stay(tmp_path, monkeypatch, change, codes, layers):
    """Catches a guessed endpoint, and one bad source hiding the other layers."""
    answer = _collect(tmp_path, _uv_world(tmp_path, monkeypatch, **change))
    assert set(_codes(answer)) == codes
    assert {e["layer"] for e in answer["links"]} == layers
    unresolved = [e for e in answer["links"] if e["to"] is None]
    if "package-endpoint-ambiguous" in codes:
        assert unresolved and all(len(e["candidates"]) == 2 and e["resolution"] == "ambiguous" for e in unresolved)
    elif "package-endpoint-missing" in codes:
        assert unresolved and all(e["resolution"] == "missing" and e["reference"] for e in unresolved)


def test_a_world_outside_the_observed_root_and_a_scratch_inside_it_are_not_read(tmp_path, monkeypatch):
    """Catches a junction leading a repository world into another tree, and uv's cache landing in an observed one."""
    subject = _uv_world(tmp_path, monkeypatch)
    monkeypatch.setattr(w, "run_uv", lambda *_a, **_k: pytest.fail("uv was started"))
    outside = {**subject, "consumer": {"world_root": str(tmp_path / "elsewhere")}}
    assert _codes(_collect(tmp_path, outside)) == ["package-world-escape"]
    scope = {"repository": {"root": str(tmp_path / "repo"), "revision": REVISION}}
    inside = pl.collect_package_links(scope, pl.Observations([], {}, {subject["id"]: subject}),
                                      tmp_path / "repo" / "scratch")
    assert _codes(inside) == ["package-scratch-refused"] and not (tmp_path / "repo" / "scratch").exists()


def test_captured_checkout_sources_build_the_same_graph_and_a_malformed_one_costs_only_itself(tmp_path, monkeypatch):
    """Catches owner evidence that crashes the inventory or takes a healthy Product world down with it."""
    product = _uv_world(tmp_path, monkeypatch)
    world = Path(product["consumer"]["world_root"])
    sources = json.loads(json.dumps(pl.read_uv_sources(world, "python", {"kind": "dev-checkout"})))
    checkout = {**product, "id": "devinfra-checkout:world", "environment": "devinfra-checkout@b",
                "consumer": {"root": str(world)}}
    whole = _collect(tmp_path, product, checkout, checkout=sources)
    by_subject = {s: {n["native_id"] for n in whole["nodes"] if n["subject"] == s} for s in (product["id"], checkout["id"])}
    assert whole["gaps"] == [] and by_subject[product["id"]] == by_subject[checkout["id"]]
    sources["tree"]["document"]["resolution"]["a"] = "not a node"
    broken = _collect(tmp_path, product, checkout, checkout=sources)
    assert [(g["code"], g["subject"]) for g in broken["gaps"]] == [("package-evidence-malformed", checkout["id"])]
    assert {n["subject"] for n in broken["nodes"]} == {product["id"]}


# ==========================================================================
# Cargo
# ==========================================================================

CARGO_TOML = """\
[package]
name = "demo"
version = "0.1.0"
[dependencies]
json = { package = "serde_json", version = "1" }
syn = "2"
[target.'cfg(windows)'.dev-dependencies]
util = { path = "../util" }
"""
_CRATES = "registry+https://github.com/rust-lang/crates.io-index"


def _crate(name, version, source=_CRATES, deps=()):
    origin = f'source = "{source}"\nchecksum = "{"a" * 64}"\n' if source else ""
    return f'\n[[package]]\nname = "{name}"\nversion = "{version}"\n{origin}dependencies = {json.dumps(list(deps))}\n'


@pytest.mark.parametrize(
    ("demo", "json_deps", "codes"),
    [
        (["serde_json", "syn 2.0.1", "util"], ["syn 3.0.0"], []),
        (["serde_json", "syn 2.0.1", "syn 3.0.0", "util"], ["syn 3.0.0"], ["package-endpoint-ambiguous"]),
        (["serde_json", "syn 2.0.1", "util"], ["syn"], ["package-endpoint-ambiguous"]),
        (["serde_json", "util"], ["syn 9.9.9"], ["package-endpoint-missing", "package-endpoint-missing"]),
    ],
    ids=["unique", "two-direct-versions", "unversioned-reference", "missing"],
)
def test_cargo_references_resolve_only_uniquely(tmp_path, demo, json_deps, codes):
    """Catches the highest version standing in for the referenced one, and a lost alias or target."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "Cargo.toml").write_text(CARGO_TOML, encoding="utf-8")
    (root / "rust-toolchain.toml").write_text('[toolchain]\nchannel = "1"\n', encoding="utf-8")
    (root / "Cargo.lock").write_text(
        "version = 4\n" + _crate("demo", "0.1.0", None, demo) + _crate("serde_json", "1.0.1", deps=json_deps)
        + _crate("syn", "2.0.1") + _crate("syn", "3.0.0") + _crate("util", "0.2.0", None), encoding="utf-8")
    answer = _collect(tmp_path, inv.cargo_world_subject({"id": "cargo-world-x"}, root, root, []))
    assert _codes(answer) == codes
    declared = {e["reference"]: e for e in answer["links"] if e["layer"] == "declaration"}
    assert (declared["serde_json"]["attributes"]["alias"], declared["serde_json"]["resolution"]) == ("json", "unique")
    assert (declared["util"]["condition"], declared["util"]["attributes"]["dependency_kind"]) == ("cfg(windows)", "dev")
    if not codes:
        assert _edges(answer, "lock") == {("demo", "serde_json"), ("demo", "syn"), ("demo", "util"), ("serde_json", "syn")}
        assert declared["syn"]["to"].split("@")[2] == "2.0.1"
        assert {e["condition_state"] for e in answer["links"] if e["kind"] == "requires"} == {"not-recorded"}


# ==========================================================================
# WSL Python
# ==========================================================================


@pytest.mark.parametrize(
    ("requirement", "environment", "state", "target", "gap"),
    [
        ("dep>=1", {}, "unconditional", "oracle:dist:dep", None),
        ("dep; sys_platform == 'linux'", {"sys_platform": "linux"}, "applies", "oracle:dist:dep", None),
        ("dep; sys_platform == 'win32'", {"sys_platform": "linux"}, "excluded", "oracle:dist:dep", None),
        ("dep; sys_platform == 'win32'", {}, "conditional", "oracle:dist:dep", None),
        ("dep; extra == 'fast'", {}, "conditional", "oracle:dist:dep", None),
        ("dep; extra == 'fast' and sys_platform == 'win32'", {"sys_platform": "linux"}, "excluded", "oracle:dist:dep",
         None),
        ("gone; extra == 'fast'", {}, "conditional", None, None),
        ("gone", {}, "unconditional", None, "package-endpoint-missing"),
        ("not a requirement", {}, "conditional", None, "package-requirement-unreadable"),
    ],
)
def test_guest_markers_are_judged_by_the_guest_alone(tmp_path, requirement, environment, state, target, gap):
    """Catches ``packaging`` filling a missing guest value from this Windows interpreter."""
    def dist(name, *requires):
        return {"id": f"oracle:dist:{name}", "kind": "oracle-distribution", "applicability": "applicable",
                "declaration": None, "evidence": {"payload_sha256": "d"},
                "installation": {"status": "present", "version": "0.5", "requires_dist": list(requires)}}
    interpreter = {"id": "oracle:interpreter", "kind": "oracle-interpreter", "environment": "oracle:u:p",
                   "applicability": "applicable",
                   "installation": {"status": "present", "identity": {"marker_environment": environment}}}
    answer = _collect(tmp_path, interpreter, dist("top", requirement), dist("dep"))
    (link,) = answer["links"]
    assert (link["condition_state"], link["to"], _codes(answer)) == (state, target, [gap] if gap else [])
    if requirement == "dep>=1":
        assert link["attributes"]["satisfied"] is False  # stated, not a gap
    if state == "conditional" and "extra" in requirement:
        assert link["attributes"]["activating_extras"] == ["fast"]


# ==========================================================================
# host npm
# ==========================================================================

ROW = {"id": "srv", "acquisition_kind": "npm-global", "latest_source": "npm:@s/srv", "install_location": "%NPM%"}


def _package(modules: Path, name: str, version: str = "1.0.0", at: str | None = None, **fields) -> Path:
    directory = modules / (at or name)
    directory.mkdir(parents=True)
    (directory / "package.json").write_text(json.dumps({"name": name, "version": version, **fields}), encoding="utf-8")
    return directory


def _npm(tmp_path, *, version="1.0.0", roots=None):
    subject = {"id": "row:srv", "kind": "manifest-row", "applicability": "applicable",
               "installation": {"status": "present", "version": version}}
    return _collect(tmp_path, subject, rows=[ROW], roots={"%NPM%": str(tmp_path / "npm")} if roots is None else roots)


def test_npm_links_follow_the_installed_tree_and_stop_at_its_edge(tmp_path):
    """Catches a hoisted copy read for a nested one, an endless cycle, and any read outside the authorized root."""
    import _winapi

    modules = tmp_path / "npm" / "node_modules"
    server = _package(modules, "@s/srv", dependencies={
        "a": "^1", "out": "^1", "a/../b": "*", "z": "npm:real@^1", "twice": "1"},
        optionalDependencies={"twice": "1", "fsevents": "*"}, peerDependencies={"peer": "*"},
        peerDependenciesMeta={"peer": {"optional": True}}, bundleDependencies=["a"])
    nested = server / "node_modules"
    _package(modules, "b", "9.0.0")
    _package(nested, "a", dependencies={"b": "^1"})
    _package(nested, "b", dependencies={"a": "^1"})
    _package(nested, "real", at="z")
    _winapi.CreateJunction(str(_package(tmp_path / "foreign", "out", dependencies={"deep": "*"})), str(nested / "out"))
    answer = _npm(tmp_path)
    links = {e["reference"]: e for e in answer["links"]}
    assert links["b@^1"]["to"].endswith("@s/srv/node_modules/b")
    assert links["a@^1"]["to"] and links["z@npm:real@^1"]["attributes"]["alias"] == "z"
    assert {n["name"] for n in answer["nodes"]} == {"@s/srv", "a", "b", "real"}
    assert _codes(answer) == ["npm-path-escape", "npm-path-escape"]
    assert [links[r]["resolution"] for r in ("out@^1", "a/../b@*")] == ["refused", "refused"]
    # A package that is optional and absent is a result; the optional entry wins over the plain one.
    assert [(links[r]["resolution"], links[r]["condition"]) for r in ("fsevents@*", "peer@*", "twice@1")] \
        == [("missing", "optional")] * 3


@pytest.mark.parametrize(
    ("version", "roots", "code"),
    [("1.0.0", {}, "npm-root-unauthorized"), ("2.0.0", None, "npm-root-contradicted")],
    ids=["unbound", "npm-lists-another"],
)
def test_an_npm_tree_the_row_does_not_bind_is_not_read_as_the_installation(tmp_path, version, roots, code):
    """Catches a directory taken for npm's global installation when npm itself lists something else."""
    _package(tmp_path / "npm" / "node_modules", "@s/srv")
    answer = _npm(tmp_path, version=version, roots=roots)
    assert (_codes(answer), answer["nodes"], answer["links"]) == ([code], [], [])
