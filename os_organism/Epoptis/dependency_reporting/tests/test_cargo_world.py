"""Cargo world declarations.

The synthetic world below carries every declaration shape the observer must
keep apart: a renamed dependency, a target-specific one, dev and build kinds,
git and path sources, and a lock in which one name appears in two versions and
from two sources. A first-match merge or a dropped table would make a dependency
disappear from the report without any error, so those shapes are the subject.

The two tracked projects are read only for facts that survive a lock change
(BL-192 will re-lock the Observer): the lock digest is the file's own digest,
every direct registry dependency is locked under its name, and nothing on disk
moves while it is read.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from os_organism.Epoptis.dependency_reporting import cargo_world as cw

REPO_ROOT = Path(__file__).resolve().parents[4]
TRACKED_WORLDS = ("os_organism/Epoptis/observer", "tools/rust/seed")
ORIGIN = cw.CargoOrigin("dev-checkout", {"marker": ".git"})

MANIFEST = """\
[package]
name = "demo"
version = "0.1.0"
edition = "2024"

[dependencies]
serde = "1.0.229"
tokio = { version = "1.54.1", default-features = false, features = ["rt", "net"] }
json = { package = "serde_json", version = "1.0.154", optional = true }
local-util = { path = "../util" }
forked = { git = "https://example.invalid/forked.git", rev = "abc123", version = "0.3" }

[dev-dependencies]
tempfile = "3.27.0"

[build-dependencies]
cc = "1.2"

[target.'cfg(windows)'.dependencies]
windows-sys = { version = "0.61.2", features = ["Win32_Foundation"] }

[target.'cfg(windows)'.dev-dependencies]
serde = { version = "1.0.229", features = ["derive"] }
"""

REG = "registry+https://github.com/rust-lang/crates.io-index"
LOCK = f"""\
version = 4

[[package]]
name = "demo"
version = "0.1.0"
dependencies = ["serde", "syn 2.0.119", "syn 3.0.10"]

[[package]]
name = "local-util"
version = "0.2.0"

[[package]]
name = "syn"
version = "2.0.119"
source = "{REG}"
checksum = "{'a' * 64}"

[[package]]
name = "syn"
version = "3.0.10"
source = "{REG}"
checksum = "{'b' * 64}"

[[package]]
name = "toml"
version = "1.2.1+spec-1.1.0"
source = "{REG}"
checksum = "{'c' * 64}"

[[package]]
name = "toml"
version = "1.2.1+spec-1.1.0"
source = "sparse+https://mirror.invalid/index/"
checksum = "{'d' * 64}"

[[package]]
name = "forked"
version = "0.3.1"
source = "git+https://example.invalid/forked.git?rev=abc123#abc123"
"""

TOOLCHAIN = """\
[toolchain]
channel = "1.100.0"
profile = "minimal"
components = ["rustfmt", "clippy"]
targets = ["x86_64-pc-windows-msvc"]
"""


def _world(tmp_path: Path, **overrides: str | bytes | None) -> Path:
    files = {cw.CARGO_MANIFEST: MANIFEST, cw.CARGO_LOCK: LOCK, cw.RUST_TOOLCHAIN: TOOLCHAIN}
    files.update(overrides)
    for name, content in files.items():
        if content is None:
            continue
        data = content.encode("utf-8") if isinstance(content, str) else content
        (tmp_path / name).write_bytes(data)
    return tmp_path


def _snapshot(root: Path) -> dict[str, tuple[str, int]]:
    out = {}
    for name in (cw.CARGO_MANIFEST, cw.CARGO_LOCK, cw.RUST_TOOLCHAIN):
        path = root / name
        out[name] = (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
    return out


def test_direct_declarations_keep_every_shape_apart(tmp_path):
    state = cw.observe(_world(tmp_path), ORIGIN)
    rows = {(d.alias or d.name, d.kind, d.target): d for d in state.direct}

    assert len(state.direct) == 9
    assert rows[("serde", "normal", None)].requirement == "1.0.229"
    assert rows[("serde", "dev", "cfg(windows)")].features == ("derive",)
    tokio = rows[("tokio", "normal", None)]
    assert (tokio.default_features, tokio.features) == (False, ("rt", "net"))
    renamed = rows[("json", "normal", None)]
    assert (renamed.name, renamed.alias, renamed.optional) == ("serde_json", "json", True)
    path = rows[("local-util", "normal", None)]
    assert (path.source_kind, path.source_location, path.requirement) == ("path", "../util", None)
    git = rows[("forked", "normal", None)]
    assert (git.source_kind, git.git_reference, git.requirement) == ("git", (("rev", "abc123"),), "0.3")
    assert rows[("tempfile", "dev", None)].kind == "dev"
    assert rows[("cc", "build", None)].kind == "build"
    win = rows[("windows-sys", "normal", "cfg(windows)")]
    assert (win.target, win.default_features, win.source_kind) == ("cfg(windows)", True, "registry")


def test_locked_identity_is_the_whole_tuple(tmp_path):
    state = cw.observe(_world(tmp_path), ORIGIN)
    identities = [p.identity for p in state.locked]

    assert state.lock_version == 4
    assert len(identities) == len(set(identities)) == 7
    assert [p.version for p in state.locked if p.name == "syn"] == ["2.0.119", "3.0.10"]
    tomls = [p for p in state.locked if p.name == "toml"]
    assert {p.version for p in tomls} == {"1.2.1+spec-1.1.0"}
    assert [p.source_kind for p in tomls] == ["registry", "registry"]
    assert len({p.source for p in tomls}) == 2
    local = {p.name: p for p in state.locked if p.source_kind == "local"}
    assert set(local) == {"demo", "local-util"}
    assert all(p.source is None and p.checksum is None for p in local.values())
    forked = next(p for p in state.locked if p.name == "forked")
    assert (forked.source_kind, forked.checksum) == ("git", None)


def test_state_carries_origin_toolchain_and_digests_and_leaves_files_unchanged(tmp_path):
    root = _world(tmp_path)
    before = _snapshot(root)
    state = cw.observe(root, ORIGIN)

    assert _snapshot(root) == before
    assert state.origin.kind == "dev-checkout" and state.origin.evidence["marker"] == ".git"
    assert state.toolchain_declared == cw.ToolchainDeclaration(
        "1.100.0", "minimal", ("rustfmt", "clippy"), ("x86_64-pc-windows-msvc",)
    )
    assert state.manifest_sha256 == before[cw.CARGO_MANIFEST][0]
    assert state.lock_sha256 == before[cw.CARGO_LOCK][0]
    with pytest.raises(TypeError):
        state.origin.evidence["marker"] = "changed"
    assert state.to_dict()["locked"][4]["version"] == "1.2.1+spec-1.1.0"


@pytest.mark.parametrize(
    ("overrides", "file", "reason"),
    [
        ({cw.CARGO_MANIFEST: None}, cw.CARGO_MANIFEST, "file not found"),
        ({cw.CARGO_LOCK: None}, cw.CARGO_LOCK, "file not found"),
        ({cw.RUST_TOOLCHAIN: None}, cw.RUST_TOOLCHAIN, "file not found"),
        ({cw.CARGO_LOCK: "version = 4\n[[package]\n"}, cw.CARGO_LOCK, "invalid TOML"),
        ({cw.CARGO_MANIFEST: b"\xff\xfe[package]\n"}, cw.CARGO_MANIFEST, "not UTF-8"),
        ({cw.CARGO_MANIFEST: '[dependencies]\nserde = "1"\n'}, cw.CARGO_MANIFEST, "no [package] table"),
        ({cw.CARGO_MANIFEST: '[package]\nname = "d"\n[dependencies]\nx = { features = ["a"] }\n'},
         cw.CARGO_MANIFEST, "registry dependency without version"),
        ({cw.CARGO_MANIFEST: '[package]\nname = "d"\n[dependencies]\nx = { version = "1", features = "a" }\n'},
         cw.CARGO_MANIFEST, "features must be an array of strings"),
        ({cw.CARGO_MANIFEST: '[package]\nname = "d"\n[dependencies]\nx = 1\n'},
         cw.CARGO_MANIFEST, "must be a version string or a table"),
        ({cw.CARGO_LOCK: '[[package]]\nname = "a"\nversion = "1"\n'}, cw.CARGO_LOCK, "version must be an integer"),
        ({cw.CARGO_LOCK: 'version = 4\n[[package]]\nname = "a"\nversion = 1\n'},
         cw.CARGO_LOCK, "version must be a non-empty string"),
        ({cw.CARGO_LOCK: f'version = 4\n[[package]]\nname = "a"\nversion = "1"\nchecksum = "{"e" * 64}"\n'},
         cw.CARGO_LOCK, "checksum without source"),
        ({cw.CARGO_LOCK: "version = 4\n" + '[[package]]\nname = "a"\nversion = "1"\n' * 2},
         cw.CARGO_LOCK, "duplicate package entry"),
        ({cw.RUST_TOOLCHAIN: 'channel = "1.100.0"\n'}, cw.RUST_TOOLCHAIN, "no [toolchain] table"),
        ({cw.RUST_TOOLCHAIN: '[toolchain]\ncomponents = "rustfmt"\n'},
         cw.RUST_TOOLCHAIN, "components must be an array of strings"),
    ],
)
def test_broken_world_is_a_named_fault_never_an_empty_world(tmp_path, overrides, file, reason):
    with pytest.raises(cw.CargoWorldError) as caught:
        cw.observe(_world(tmp_path, **overrides), ORIGIN)
    assert caught.value.file == file
    assert reason in caught.value.reason


@pytest.mark.parametrize("relative", TRACKED_WORLDS)
def test_tracked_worlds_read_whole_and_unchanged(relative):
    root = REPO_ROOT / relative
    before = _snapshot(root)
    state = cw.observe(root, ORIGIN)

    assert _snapshot(root) == before
    assert state.lock_sha256 == before[cw.CARGO_LOCK][0]
    assert state.lock_version == 4
    assert state.toolchain_declared.targets == ("x86_64-pc-windows-msvc",)
    locked_names = {p.name for p in state.locked if p.source_kind == "registry"}
    registry = [d for d in state.direct if d.source_kind == "registry"]
    assert registry and {d.name for d in registry} <= locked_names
    root_entries = [p for p in state.locked if p.source_kind == "local"]
    assert [p.name for p in root_entries] == [state.package_name]
