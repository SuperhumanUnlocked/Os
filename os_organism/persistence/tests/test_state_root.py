"""Productive-State-Root — the tests that hold the single derivation in place.

The defect this replaces: `EC/registry/store` and `persistence/db_registry`
each derived the registry database path from their own `__file__`, so the two
could disagree and neither could be pointed anywhere but inside the source
tree. `test_both_former_derivations_agree` is the one that would have failed.
"""
from __future__ import annotations

import ast
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from os_organism.persistence import state_root as sr
from os_organism.persistence import store_generation


@pytest.fixture(autouse=True)
def _clean_cache(tmp_path):
    """The resolver memoizes per process; every test starts and leaves empty.

    Teardown matters as much as setup: a test that resolved a scratch bundle
    must not leave that answer visible to the next test in the session.

    The *ambient* answer (no ``bundle_root``) is pre-seeded with a tmp
    directory, so no test here resolves the operator's real config: on a
    productive host that is a live state root, and a proof about path
    derivation must not depend on -- or point at -- it.
    """
    sr.reset_state_root_cache()
    _set_ambient(tmp_path / "ambient-state")
    yield
    sr.reset_state_root_cache()


def _set_ambient(root: Path) -> None:
    """Make ``root`` what an ambient ``resolve_state_root()`` returns."""
    sr._CACHE[None] = root


# The bundle's setup script (BL-162 AP-3 WO-3-C2): its dev layout is pinned below.
_SETUP = Path(__file__).resolve().parents[2] / "setup.ps1"


def _scratch_bundle(tmp_path: Path, data_dir: str) -> Path:
    """A minimal-but-real BundleRoot whose `paths.data_dir` is `data_dir`.

    Built from the committed `runtime.json` rather than a hand-written literal,
    so the fixture cannot drift out of the config contract: a new required
    domain breaks this the same day it lands, not later and elsewhere.
    """
    source = Path(__file__).resolve().parents[2] / "config" / "runtime.json"
    doc = json.loads(source.read_text(encoding="utf-8"))
    doc["paths"]["data_dir"] = data_dir

    bundle = tmp_path / "bundle"
    (bundle / "config").mkdir(parents=True)
    (bundle / "config" / "runtime.json").write_text(
        json.dumps(doc), encoding="utf-8"
    )
    return bundle


class TestResolution:
    @pytest.mark.tier_b
    def test_a_relative_data_dir_resolves_under_the_bundle_root(self, tmp_path):
        bundle = _scratch_bundle(tmp_path, "var/data")
        assert sr.resolve_state_root(bundle_root=bundle) == bundle / "var" / "data"

    @pytest.mark.tier_b
    def test_an_absolute_data_dir_is_taken_as_given(self, tmp_path):
        """The productive shape: a root outside every worktree, used verbatim."""
        external = tmp_path / "productive" / "state"
        bundle = _scratch_bundle(tmp_path, external.as_posix())
        assert sr.resolve_state_root(bundle_root=bundle) == external

    @pytest.mark.tier_b
    def test_the_root_need_not_exist_to_resolve(self, tmp_path):
        """Resolution is a path computation, not a probe — first boot resolves
        the root it is about to create."""
        bundle = _scratch_bundle(tmp_path, "var/data")
        root = sr.resolve_state_root(bundle_root=bundle)
        assert not root.exists()

    def test_an_unresolvable_config_raises_rather_than_defaulting(self, tmp_path):
        """No silent fallback: the only fallback available would be the
        code-relative location this module exists to remove, and taking it
        would put live state back in the source tree without saying so.

        The config layer's own named error is asserted, so a future change that
        swallows it into something generic is a failure here."""
        from os_organism.config.errors import ConfigSourceError

        with pytest.raises(ConfigSourceError):
            sr.resolve_state_root(bundle_root=tmp_path / "no-bundle-here")


@pytest.mark.tier_b
class TestMemoization:
    def test_the_config_is_read_once_per_key(self, tmp_path, monkeypatch):
        """`RegistryStore()` is constructed at 11 sites; re-reading runtime.json
        per construction would make config I/O a per-store cost."""
        bundle = _scratch_bundle(tmp_path, "var/data")
        from os_organism.config import loader

        calls = []
        real = loader.load_config

        def counting(*args, **kwargs):
            calls.append(kwargs.get("bundle_root"))
            return real(*args, **kwargs)

        monkeypatch.setattr(loader, "load_config", counting)

        first = sr.resolve_state_root(bundle_root=bundle)
        second = sr.resolve_state_root(bundle_root=bundle)
        assert first == second
        assert len(calls) == 1

    def test_reset_makes_the_next_call_read_config_again(self, tmp_path, monkeypatch):
        bundle = _scratch_bundle(tmp_path, "var/data")
        from os_organism.config import loader

        calls = []
        real = loader.load_config
        monkeypatch.setattr(
            loader, "load_config",
            lambda *a, **k: (calls.append(1), real(*a, **k))[1],
        )

        sr.resolve_state_root(bundle_root=bundle)
        sr.reset_state_root_cache()
        sr.resolve_state_root(bundle_root=bundle)
        assert len(calls) == 2

    def test_an_explicit_bundle_root_neither_reads_nor_poisons_the_ambient_answer(
        self, tmp_path
    ):
        """Separate cache keys. A test resolving a scratch bundle must not hand
        its answer to production code that asked for the ambient one."""
        scratch = _scratch_bundle(tmp_path, "var/data")
        scratch_root = sr.resolve_state_root(bundle_root=scratch)
        ambient = sr.resolve_state_root()
        assert scratch_root != ambient
        assert sr.resolve_state_root(bundle_root=scratch) == scratch_root


@pytest.mark.tier_b
class TestDerivedLayout:
    def test_every_path_hangs_off_the_one_root(self, tmp_path):
        bundle = _scratch_bundle(tmp_path, "var/data")
        root = sr.resolve_state_root(bundle_root=bundle)
        kw = {"bundle_root": bundle}

        assert sr.registry_dir(**kw) == root / "registry"
        assert sr.registry_db_path(**kw) == root / "registry" / "registry.db"
        assert sr.registry_backups_dir(**kw) == root / "registry" / "backups"
        assert sr.registry_snapshots_dir(**kw) == root / "registry" / "snapshots"
        assert sr.deployment_binding_path(**kw) == root / "deployment_targets.yaml"
        assert sr.logs_dir(**kw) == root / "log"
        assert sr.epoptis_dir(**kw) == root / "epoptis"
        assert sr.dist_dir(**kw) == root / "dist"

    def test_setup_creates_exactly_the_store_roles_for_dev(self):
        """BL-162 AP-3 WO-3-C2: setup.ps1's dev layout is this module's role set."""
        text = _SETUP.read_text(encoding="utf-8")
        declared = re.search(r"^\$DevStoreRoles = @\(([^)]*)\)", text, re.MULTILINE)
        assert declared, "setup.ps1 declares no $DevStoreRoles"
        assert set(re.findall(r"'([^']+)'", declared.group(1))) == set(sr.STORE_ROLES)

    @pytest.mark.tier_b
    @pytest.mark.skipif(sys.platform != "win32", reason="setup.ps1 is a Windows script")
    def test_setup_config_only_creates_the_dev_layout_idempotently(self, tmp_path):
        """Run in a sandbox bundle, twice: every `var/data/<role>` exists after
        the first run and the second run is a no-op that still succeeds.
        `-ConfigOnly` skips every prerequisite and sync step; a placeholder
        Caddy binary keeps step 13 from offering a winget install."""
        bundle = tmp_path / "sandbox" / "os_organism"
        (bundle / "config").mkdir(parents=True)
        (bundle / "setup.ps1").write_bytes(_SETUP.read_bytes())
        (bundle / "config" / "runtime.json").write_bytes(
            (_SETUP.parent / "config" / "runtime.json").read_bytes())
        (bundle / "EC" / "caddy" / "runtime").mkdir(parents=True)
        (bundle / "EC" / "caddy" / "runtime" / "caddy.exe").write_bytes(b"placeholder")
        (bundle / "EC" / "caddy" / "Caddyfile").write_text("# placeholder\n", encoding="utf-8")
        for _ in range(2):
            result = subprocess.run(
                ["pwsh", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                 "-File", str(bundle / "setup.ps1"), "-ConfigOnly"],
                capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            # 1 = warnings only (the sandbox has no config templates).
            assert result.returncode in (0, 1), result.stdout + result.stderr
            assert "var/data/<role>/ exist" in result.stdout
            for role in sr.STORE_ROLES:
                assert (bundle / "var" / "data" / role).is_dir(), role
        assert sorted(p.name for p in (bundle / "var" / "data").iterdir()) == sorted(sr.STORE_ROLES)
        assert sorted(p.name for p in tmp_path.iterdir()) == ["sandbox"]

    @pytest.mark.parametrize("role", ["governance"])
    def test_a_store_dir_in_dev_lands_under_the_bundle_var_data(self, tmp_path, role):
        """`data_dir` left at the committed default: `<bundle>/var/data/<role>`."""
        bundle = _scratch_bundle(tmp_path, "var/data")
        assert sr.store_dir(role, bundle_root=bundle) == bundle / "var" / "data" / role

    @pytest.mark.parametrize("role", ["governance"])
    def test_a_store_dir_follows_a_configured_data_dir(self, tmp_path, role):
        external = tmp_path / "productive" / "state"
        bundle = _scratch_bundle(tmp_path, external.as_posix())
        assert sr.store_dir(role, bundle_root=bundle) == external / role
        assert not (external / role).exists()       # a join, never a mkdir

    def test_the_role_set_is_closed(self, tmp_path):
        assert sr.STORE_ROLES == {
            "registry", "governance", "access", "assessment",
            "log", "epoptis", "dist", "deploy-locks",
        }
        bundle = _scratch_bundle(tmp_path, "var/data")
        with pytest.raises(ValueError, match="unknown store role"):
            sr.store_dir("registy", bundle_root=bundle)

    def test_the_registry_dir_is_its_store_dir(self, tmp_path):
        bundle = _scratch_bundle(tmp_path, "var/data")
        assert sr.registry_dir(bundle_root=bundle) == sr.store_dir(
            "registry", bundle_root=bundle)

    def test_the_backups_and_snapshots_sit_beside_the_database(self, tmp_path):
        """The property `tooling` and `snapshot_producer` rely on: both derive
        their directory as `db_path.parent / <name>`, so this equality is what
        makes that derivation land on the configured root rather than merely
        near it."""
        bundle = _scratch_bundle(tmp_path, "var/data")
        kw = {"bundle_root": bundle}
        db_parent = sr.registry_db_path(**kw).parent
        assert sr.registry_backups_dir(**kw) == db_parent / "backups"
        assert sr.registry_snapshots_dir(**kw) == db_parent / "snapshots"

    def test_the_live_tooling_derivation_lands_on_the_declared_backups_dir(self):
        """`tooling._backup_dir` is the real function, asserted rather than
        re-implemented. It deliberately derives from the store it was handed
        (BL-138 AP-X-3-FIX) so a test on a tmp_path DB isolates itself; that
        stays true, and for a store on the configured database it must land
        exactly on `registry_backups_dir()`.

        A stub carrying only `db_path`, because that is all `_backup_dir`
        reads — constructing a real `RegistryStore` on the live path would
        create the database and its WAL as a side effect of a proof about
        directory naming.
        """
        from types import SimpleNamespace

        from os_organism.EC.registry import tooling

        store = SimpleNamespace(db_path=sr.registry_db_path())
        assert tooling._backup_dir(store) == sr.registry_backups_dir()


@pytest.mark.tier_b
class TestSingleDerivation:
    """BL-050 AP-3's whole point: one answer, not two that happen to match."""

    def test_both_former_derivations_agree(self):
        from os_organism.EC.registry.store import RegistryStore
        from os_organism.persistence.db_registry import DEFAULT_DB_REGISTRY

        expected = sr.registry_db_path()
        assert DEFAULT_DB_REGISTRY["registry"].db_path == expected

        # The store's default, read the way `RegistryStore()` reads it — through
        # the override slot, which is None outside a redirecting fixture.
        import os_organism.EC.registry.store as store_mod
        assert store_mod._DEFAULT_DB_PATH is None
        assert RegistryStore.__init__.__globals__["registry_db_path"]() == expected

    def test_the_store_default_slot_still_redirects(self, tmp_path, monkeypatch):
        """The slot the registry conftest and two Router modules patch. If this
        stopped working those suites would silently write to the operator's
        live database instead of failing."""
        from os_organism.EC.registry.store import RegistryStore

        redirect = tmp_path / "redirected" / "registry.db"
        monkeypatch.setattr(
            "os_organism.EC.registry.store._DEFAULT_DB_PATH", redirect
        )
        with RegistryStore(create=True) as store:
            assert store.db_path == redirect

    def test_the_registry_spec_carries_code_relative_members_unchanged(self):
        """Only `db_path` is live state. `migrations_dir`, `manifest_path` and
        `baseline_path` are source artifacts and must still travel with the
        checkout, not with the state root."""
        from os_organism.persistence.db_registry import DEFAULT_DB_REGISTRY

        spec = DEFAULT_DB_REGISTRY["registry"]
        repo_root = Path(__file__).resolve().parents[3]
        for member in (spec.migrations_dir, spec.manifest_path, spec.baseline_path):
            assert member is not None
            assert repo_root in member.parents

    def test_the_registry_mapping_still_behaves_like_the_dict_it_replaced(self):
        from os_organism.persistence.db_registry import DEFAULT_DB_REGISTRY as reg

        assert sorted(reg) == ["access", "assessment", "governance", "registry"]
        assert len(reg) == 4
        assert "registry" in reg and "nope" not in reg
        for name in reg:                               # cached, so replace() is stable
            assert reg[name] is reg[name]
        assert {name for name, _ in reg.items()} == set(reg)
        with pytest.raises(KeyError):
            reg["nope"]


_STATE_ROOT_DBS = ("registry", "governance", "access", "assessment")


class TestEveryDbOnTheStateRoot:
    """BL-162 WO-1a-A: every managed DB path is `store_dir(role)/<role>.db`."""

    @pytest.mark.parametrize("name", _STATE_ROOT_DBS)
    def test_dev_default_puts_the_db_under_bundle_var_data(self, tmp_path, name):
        from os_organism.persistence.db_registry import DEFAULT_DB_REGISTRY

        bundle = _scratch_bundle(tmp_path, "var/data")
        _set_ambient(sr.resolve_state_root(bundle_root=bundle))
        expected = bundle / "var" / "data" / name / f"{name}.db"
        assert DEFAULT_DB_REGISTRY[name].db_path == expected
        assert not expected.parent.exists()            # resolving creates nothing

    @pytest.mark.parametrize("name", _STATE_ROOT_DBS)
    def test_a_configured_data_dir_moves_the_db(self, tmp_path, name):
        from os_organism.persistence.db_registry import DEFAULT_DB_REGISTRY

        external = tmp_path / "productive" / "state"
        bundle = _scratch_bundle(tmp_path, external.as_posix())
        _set_ambient(sr.resolve_state_root(bundle_root=bundle))
        assert DEFAULT_DB_REGISTRY[name].db_path == external / name / f"{name}.db"
        assert DEFAULT_DB_REGISTRY[name].db_path.parent == sr.store_dir(name)

    @pytest.mark.parametrize("name", _STATE_ROOT_DBS)
    def test_the_spec_follows_a_moved_root(self, tmp_path, name):
        """Evaluated on access: a reset that moves the root is followed, not
        frozen at the first answer."""
        from os_organism.persistence.db_registry import DEFAULT_DB_REGISTRY

        first = DEFAULT_DB_REGISTRY[name].db_path
        sr.reset_state_root_cache()
        _set_ambient(tmp_path / "moved")
        assert DEFAULT_DB_REGISTRY[name].db_path == tmp_path / "moved" / name / f"{name}.db"
        assert DEFAULT_DB_REGISTRY[name].db_path != first

    @pytest.mark.parametrize("name", _STATE_ROOT_DBS)
    def test_code_relative_members_stay_in_the_checkout(self, name):
        from os_organism.persistence.db_registry import DEFAULT_DB_REGISTRY

        spec = DEFAULT_DB_REGISTRY[name]
        repo_root = Path(__file__).resolve().parents[3]
        members = [spec.migrations_dir, spec.seeds_dir, spec.manifest_path,
                   spec.baseline_path]
        for member in (m for m in members if m is not None):
            assert repo_root in member.parents
        assert repo_root not in spec.db_path.parents

    def test_assessment_is_registered_but_never_a_boot_gate(self):
        from os_organism.persistence.db_registry import (
            DEFAULT_DB_REGISTRY,
            expected_version,
        )

        spec = DEFAULT_DB_REGISTRY["assessment"]
        repo_root = Path(__file__).resolve().parents[3]
        assert spec.boot_gate is False
        assert (spec.db_role, spec.schema_owner) == ("assessment", "E3")
        assert spec.migrations_dir == repo_root / "os_organism" / "E3" / "assessment" / "migrations"
        assert (spec.seeds_dir, spec.manifest_path, spec.baseline_path) == (None, None, None)
        assert expected_version(spec) >= 7
        for name in ("registry", "governance", "access"):
            assert DEFAULT_DB_REGISTRY[name].boot_gate is True

    @pytest.mark.parametrize("name", ["access", "assessment"])
    def test_the_auto_snapshot_lands_beside_the_relocated_db(self, tmp_path, name):
        """The snapshot directory is path-derived (`db_path.parent/snapshots`),
        so relocating the DB relocates its restore points with it -- reached
        through the registry's own hook, assessment included."""
        from os_organism.persistence.db_registry import (
            DEFAULT_DB_REGISTRY,
            make_auto_snapshot_hook,
        )
        from os_organism.persistence.identity import stamp_identity
        from os_organism.persistence.runner import MigrationRunner

        root = tmp_path / "relocated-state"
        _set_ambient(root)
        spec = DEFAULT_DB_REGISTRY[name]
        spec.db_path.parent.mkdir(parents=True)
        MigrationRunner(spec.db_path, spec.migrations_dir).migrate_up()
        stamp_identity(spec.db_path, db_role=spec.db_role,
                       schema_owner=spec.schema_owner)

        make_auto_snapshot_hook(name, spec.db_path)("test_write")

        snapshots = sorted((root / name / "snapshots").glob("*.snapshot.db"))
        assert len(snapshots) == 1
        assert snapshots[0].name.startswith(f"{name}.")


class TestImportDiscipline:
    """`db_registry` is the import-light seam every EC/MK domain pulls in, and
    `store` is imported by Router and M². Neither may turn `import` into a
    config read — the resolution is lazy precisely so it can be redirected."""

    MODULES = (
        "os_organism.persistence.db_registry",
        "os_organism.EC.registry.store",
        # BL-162 WO-1a-B: imported by the persistence semantic checks; its
        # governance DbSpec is resolved at call time, not at import.
        "os_organism.MK.governance.reconstruction_oracle",
        # BL-162 WO-1-R: the instance dir is resolved when the topology is
        # loaded; importing the module (oracle's own import) reads nothing.
        # Joined from parts so the consumer-map generator does not read the
        # literal as an import edge of this test.
        ".".join(("os_organism", "MK", "governance", "topology_local")),
    )

    @pytest.mark.tier_b
    def test_importing_the_modules_does_not_import_config(self):
        # A subprocess, because the config loader is certainly already imported
        # in this one -- an in-process check would be vacuous. The modules are
        # imported in turn; the first one that pulls the loader in is named.
        code = (
            "import importlib, sys\n"
            f"for name in {self.MODULES!r}:\n"
            "    importlib.import_module(name)\n"
            "    if 'os_organism.config.loader' in sys.modules:\n"
            "        print(name)\n"
            "        break\n"
            "else:\n"
            "    print('none')\n"
        )
        completed = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True, text=True,
            cwd=str(Path(__file__).resolve().parents[3]),
            timeout=120,
        )
        assert completed.returncode == 0, completed.stderr
        assert completed.stdout.strip() == "none", (
            f"{completed.stdout.strip()} pulled the config loader in at import time"
        )


def _digest(char: str) -> str:
    return "sha256:" + char * 64


_COMMIT = "4942fdf6" + "0" * 32


def manifest_doc(**overrides) -> dict:
    """A structurally valid manifest v1 (concept v1.3 §3.2), not a rehearsal."""
    doc = {
        "schema_version": 1,
        "tag": "v2026.10.13",
        "commit": _COMMIT,
        "source_digest": _digest("a"),
        "tree_digest": _digest("b"),
        "lock_digest": _digest("c"),
        "python": "3.12.7",
        "uv_version": "0.9.0",
        "materializer_version": "1",
        "caddy": {"version": "2.8.4", "sha256": "d" * 64},
        "venv_digest": _digest("e"),
        "rehearsal": False,
        "materialized_at": "2026-10-13T00:00:00Z",
    }
    doc.update(overrides)
    return doc


def _release_root(base: Path, doc: object = None, *, raw: str | None = None) -> Path:
    """A scratch release root: ``base/release.json`` and nothing else.

    Asserts its own precondition: every "production" answer below depends on
    no ``.git`` sitting above the pytest temp dir, and a basetemp moved under a
    checkout must fail here by name rather than as a wrong verdict.
    """
    base.mkdir(parents=True, exist_ok=True)
    assert not sr._inside_vcs_tree(base.resolve()), f"basetemp under a VCS tree: {base}"
    text = raw if raw is not None else json.dumps(manifest_doc() if doc is None else doc)
    (base / "release.json").write_text(text, encoding="utf-8")
    return base


def junction(link: Path, target: Path) -> None:
    """A real NTFS junction, as `mklink /J` makes it (the target must exist)."""
    import _winapi

    _winapi.CreateJunction(str(target), str(link))


def active_release(prod: Path, doc: object = None, *, release_id: str = "r1") -> Path:
    """The materialized layout: ``prod/releases/<id>`` and ``prod/current`` on it."""
    root = _release_root(prod / "releases" / release_id, doc)
    junction(prod / "current", root)
    return root


class TestReleaseIdentity:
    """`release_identity()`: a manifest beside the code, read as v1 or refused."""

    def test_a_valid_manifest_is_the_identity(self, tmp_path):
        root = _release_root(tmp_path / "rel")
        ident = sr.release_identity(root=root)
        assert ident == sr.ReleaseIdentity(
            root=root.resolve(), tag="v2026.10.13", commit=_COMMIT,
            source_digest=_digest("a"), tree_digest=_digest("b"),
            lock_digest=_digest("c"), rehearsal=False,
        )

    def test_no_manifest_is_a_dev_checkout(self, tmp_path):
        (tmp_path / "rel").mkdir()
        assert sr.release_identity(root=tmp_path / "rel") is None

    def test_invalid_json_raises(self, tmp_path):
        root = _release_root(tmp_path / "rel", raw="{not json")
        with pytest.raises(sr.ReleaseManifestError, match="not valid JSON"):
            sr.release_identity(root=root)

    def test_a_json_value_that_is_not_an_object_raises(self, tmp_path):
        root = _release_root(tmp_path / "rel", raw="[]")
        with pytest.raises(sr.ReleaseManifestError, match="not a JSON object"):
            sr.release_identity(root=root)

    def test_a_missing_key_raises_and_names_it(self, tmp_path):
        doc = manifest_doc()
        del doc["lock_digest"]
        root = _release_root(tmp_path / "rel", doc)
        with pytest.raises(sr.ReleaseManifestError, match="lock_digest"):
            sr.release_identity(root=root)

    def test_an_extra_key_is_a_schema_mismatch(self, tmp_path):
        """v1 is a closed key set; a new key comes with a new schema_version."""
        root = _release_root(tmp_path / "rel", manifest_doc(channel="beta"))
        with pytest.raises(sr.ReleaseManifestError, match="unknown keys .*channel"):
            sr.release_identity(root=root)

    @pytest.mark.parametrize("value", [""])
    def test_an_empty_identity_field_raises(self, tmp_path, value):
        root = _release_root(tmp_path / "rel", manifest_doc(commit=value))
        with pytest.raises(sr.ReleaseManifestError, match="commit"):
            sr.release_identity(root=root)

    def test_an_unreadable_manifest_raises(self, tmp_path):
        """A directory named release.json exists and cannot be read: a damaged
        release, never the dev answer."""
        (tmp_path / "rel" / "release.json").mkdir(parents=True)
        with pytest.raises(sr.ReleaseManifestError, match="unreadable"):
            sr.release_identity(root=tmp_path / "rel")

    def test_the_default_root_is_the_executing_code(self):
        """Anchored on this package's own location: `<root>/os_organism/persistence`,
        fixed once at import (a process stays the release it started as)."""
        assert sr._code_root() == Path(sr.__file__).resolve().parents[2]
        assert sr._code_root() is sr._CODE_ROOT


# Manifest v1 field rules: one row per field, each format class at least once
# (empty, blank, wrong type, prefix, case, length, trailing newline). `None` =
# the manifest is accepted and its identity carries the value.
_MANIFEST_FIELDS = [
    pytest.param({"tag": "  "}, "tag", id="tag-blank"),
    pytest.param({"python": ""}, "python", id="python-empty"),
    pytest.param({"uv_version": 1}, "uv_version", id="uv_version-int"),
    pytest.param({"materializer_version": ["x"]}, "materializer_version", id="materializer_version-list"),
    pytest.param({"source_digest": "sha256:aa"}, "source_digest", id="source_digest-short"),
    pytest.param({"tree_digest": "sha256:" + "A" * 64}, "tree_digest", id="tree_digest-uppercase"),
    pytest.param({"lock_digest": "sha512:" + "a" * 64}, "lock_digest", id="lock_digest-algorithm"),
    pytest.param({"venv_digest": "a" * 64}, "venv_digest", id="venv_digest-no-prefix"),
    pytest.param({"source_digest": "sha256:" + "a" * 64 + "\n"}, "source_digest", id="source_digest-newline"),
    pytest.param({"tree_digest": None}, "tree_digest", id="tree_digest-none"),
    # The materializer writes the tag's full commit sha (PL, WO-3-B1).
    pytest.param({"commit": "4942fdf6"}, "commit must be 40 lowercase hex", id="commit-abbreviated"),
    pytest.param({"commit": "4942FDF6" + "0" * 32}, "commit must be 40 lowercase hex", id="commit-uppercase"),
    pytest.param({"commit": _COMMIT + "\n"}, "commit must be 40 lowercase hex", id="commit-newline"),
    pytest.param({"rehearsal": "true"}, "rehearsal", id="rehearsal-string"),
    pytest.param({"rehearsal": 1}, "rehearsal", id="rehearsal-int"),
    pytest.param({"caddy": "2.8.4"}, "caddy", id="caddy-not-an-object"),
    pytest.param({"caddy": {"version": "2.8.4"}}, "caddy", id="caddy-missing-sha256"),
    pytest.param({"caddy": {"version": "2.8.4", "sha256": "d" * 64, "url": "x"}}, "caddy", id="caddy-extra-key"),
    pytest.param({"caddy": {"version": "2.8.4", "sha256": "d" * 63}}, "caddy", id="caddy-sha256-short"),
    pytest.param({"materialized_at": "yesterday"}, "materialized_at", id="materialized_at-not-iso"),
    pytest.param({"materialized_at": 1760000000}, "materialized_at", id="materialized_at-epoch"),
    pytest.param({"materialized_at": "2026-10-13T00:00:00+02:00"}, None, id="materialized_at-offset-accepted"),
    pytest.param({"materialized_at": "2026-10-13T00:00:00.123456Z"}, None, id="materialized_at-fraction-accepted"),
    pytest.param({"rehearsal": True}, None, id="rehearsal-identity-accepted"),
]


# Schema and layout rules (BL-205, `release_manifest`): v1 is layout Gepetto;
# v2 adds a required `package` from the layout table, confirmed by the
# release's own file listing. `listing` = the package `__init__.py` entries of
# release.files.sha256 (None: no listing). Expected: a (package, env prefix)
# pair, or the refusal text naming the offending field and value.
_V2 = {"schema_version": 2}
_LAYOUT_RULES = [
    pytest.param({}, None, ("Gepetto", "GEPETTO_"), id="v1-layout-gepetto"),
    pytest.param(_V2 | {"package": "Gepetto"}, ["Gepetto"], ("Gepetto", "GEPETTO_"), id="v2-gepetto"),
    pytest.param(_V2 | {"package": "os_organism"}, ["os_organism"], ("os_organism", "OS_ORGANISM_"),
                 id="v2-os_organism"),
    pytest.param({"schema_version": 3}, None, "schema_version 3, expected one of", id="unknown-version"),
    pytest.param({"schema_version": "1"}, None, "schema_version '1', expected", id="version-string"),
    pytest.param({"schema_version": True}, None, "schema_version True, expected", id="version-bool"),
    pytest.param("drop:schema_version", None, r"missing keys \['schema_version'\]", id="version-missing"),
    pytest.param(_V2, ["Gepetto"], r"schema_version 2: missing keys \['package'\]", id="v2-without-package"),
    pytest.param(_V2 | {"package": "Other"}, ["Other"], "package 'Other' is not a known layout",
                 id="v2-unknown-package"),
    pytest.param(_V2 | {"package": 1}, None, "package 1 is not a known layout", id="v2-package-int"),
    pytest.param({"package": "Gepetto"}, ["Gepetto"], r"schema_version 1: unknown keys \['package'\]",
                 id="v1-with-package"),
    pytest.param(_V2 | {"package": "Gepetto", "channel": "beta"}, ["Gepetto"],
                 r"schema_version 2: unknown keys \['channel'\]", id="v2-extra-key"),
    pytest.param(_V2 | {"package": "os_organism"}, ["Gepetto"],
                 "'os_organism': os_organism/__init__.py is not listed", id="v2-package-not-listed"),
    pytest.param(_V2 | {"package": "Gepetto"}, None, "'Gepetto': release.files.sha256 unreadable",
                 id="v2-no-listing"),
]


class TestManifestStructure:
    """Manifest v1 is validated in full; one field rule per row."""

    @pytest.mark.parametrize(("change", "listing", "expected"), _LAYOUT_RULES)
    def test_schema_and_layout_rules(self, tmp_path, change, listing, expected):
        doc = manifest_doc()
        if isinstance(change, str):
            doc.pop(change.removeprefix("drop:"))
        else:
            doc |= change
        root = _release_root(tmp_path / "rel", doc)
        if listing is not None:
            (root / "release.files.sha256").write_text(
                "".join(f"{'0' * 64}  {package}/__init__.py\n" for package in listing), encoding="utf-8")
        if isinstance(expected, tuple):
            ident = sr.release_identity(root=root)
            assert (ident.layout.package, ident.layout.env_prefix) == expected
            assert ident.tag == doc["tag"] and ident.commit == doc["commit"]
        else:
            with pytest.raises(sr.ReleaseManifestError, match=expected):
                sr.release_identity(root=root)

    @pytest.mark.tier_b
    @pytest.mark.parametrize(("overrides", "refusal"), _MANIFEST_FIELDS)
    def test_a_manifest_field_is_judged_by_its_rule(self, tmp_path, overrides, refusal):
        root = _release_root(tmp_path / "rel", manifest_doc(**overrides))
        if refusal is None:
            ident = sr.release_identity(root=root)
            assert ident is not None
            for key, value in overrides.items():
                if hasattr(ident, key):
                    assert getattr(ident, key) == value
        else:
            with pytest.raises(sr.ReleaseManifestError, match=refusal):
                sr.release_identity(root=root)


@pytest.mark.tier_b
class TestDevCheckoutAuthority:
    """F162-25: "may this root write into its source tree?" -- its own question,
    answered yes only for a provable development checkout."""

    def test_a_plain_git_checkout_may_write(self, tmp_path):
        (tmp_path / "wt" / ".git").mkdir(parents=True)
        assert sr.dev_checkout_refusal(root=tmp_path / "wt") is None

    def test_a_git_less_root_refuses_and_names_it(self, tmp_path):
        (tmp_path / "plain").mkdir()
        reason = sr.dev_checkout_refusal(root=tmp_path / "plain")
        assert reason is not None
        assert str((tmp_path / "plain").resolve()) in reason
        assert "no .git" in reason

    @pytest.mark.parametrize("text", [None, "{", ""])
    def test_any_manifest_beside_a_git_checkout_refuses(self, tmp_path, text):
        """Valid, damaged or empty -- a manifest marks a release root."""
        root = tmp_path / "wt"
        (root / ".git").mkdir(parents=True)
        body = json.dumps(manifest_doc()) if text is None else text
        (root / "release.json").write_text(body, encoding="utf-8")
        reason = sr.dev_checkout_refusal(root=root)
        assert reason is not None and "release.json" in reason

    def test_this_checkout_is_a_dev_checkout(self):
        """The default root: the Lane checkout the suite runs from."""
        assert sr.dev_checkout_refusal() is None


class TestOwnRelease:
    """F205-48: `own_release()` is the one own-code classification; `release_label()`
    is the version string every MainHost app reports. Only isolated roots are read
    (`_code_root` seam): no configuration, state, `current` or admission."""

    @pytest.fixture
    def own(self, tmp_path, monkeypatch):
        root = tmp_path / "own"
        root.mkdir()
        assert not sr._inside_vcs_tree(root.resolve()), f"basetemp under a VCS tree: {root}"
        monkeypatch.setattr(sr, "_code_root", lambda: root)

        def forbidden(*args, **kwargs):
            raise AssertionError("own_release must not read configuration, state or admission")

        for name in ("resolve_state_root", "production_identity", "is_production_root",
                     "admit_state_path", "generation_id"):
            monkeypatch.setattr(sr, name, forbidden)
        return root

    @staticmethod
    def _write(root: Path, doc: object) -> Path:
        path = root / "release.json"
        path.write_text(json.dumps(doc), encoding="utf-8")
        return path

    @pytest.mark.parametrize("rehearsal", [False, True])
    def test_a_release_is_its_exact_tag(self, own, rehearsal):
        tag = " custom-release+exact "
        self._write(own, manifest_doc(tag=tag, rehearsal=rehearsal))
        assert sr.own_release() == sr.OwnRelease(kind="release", tag=tag, rehearsal=rehearsal)
        assert sr.release_label() == tag  # verbatim: no strip, no SemVer inference

    def test_every_call_reads_the_manifest_again(self, own):
        path = self._write(own, manifest_doc(tag="first"))
        assert sr.release_label() == "first"
        path.write_text(json.dumps(manifest_doc(tag="second")), encoding="utf-8")
        assert sr.release_label() == "second"

    def test_a_proven_checkout_is_development(self, own):
        (own / ".git").write_text("gitdir: isolated-test", encoding="utf-8")
        assert sr.own_release() == sr.OwnRelease(kind="development", tag=None, rehearsal=None)
        assert sr.release_label() == "development"

    def test_no_manifest_without_checkout_proof_is_unknown(self, own):
        assert sr.own_release() == sr.OwnRelease(kind="unknown", tag=None, rehearsal=None)
        assert sr.release_label() == "unknown"

    @pytest.mark.parametrize("damage", ["json", "schema", "unreadable", "encoding"])
    def test_a_damaged_manifest_is_unknown_even_in_a_checkout(self, own, damage):
        (own / ".git").mkdir()
        path = own / "release.json"
        if damage == "unreadable":
            path.mkdir()  # a real OS read failure, without platform-dependent ACLs
        elif damage == "encoding":
            path.write_bytes(b"\xff")
        else:
            path.write_text("{" if damage == "json" else json.dumps({"tag": "incomplete"}),
                            encoding="utf-8")
        assert sr.release_label() == "unknown"

    @pytest.mark.parametrize("tag", ["", "  ", "a" * 129, "bad\nline", "bad\x00tag",
                                     "bad\x7f", "bad\x85", "bad\u202etag"])
    def test_a_display_unsafe_tag_is_unknown(self, own, tag):
        self._write(own, manifest_doc(tag=tag))
        assert sr.own_release().kind == "unknown"
        assert sr.release_label() == "unknown"

    def test_the_longest_safe_tag_is_kept(self, own):
        self._write(own, manifest_doc(tag="x" * 128))
        assert sr.release_label() == "x" * 128

    def test_a_foreign_configured_root_is_not_consulted(self, own, tmp_path, monkeypatch):
        foreign = tmp_path / "foreign"
        foreign.mkdir()
        (foreign / "release.json").write_text(json.dumps(manifest_doc(tag="foreign")),
                                              encoding="utf-8")
        monkeypatch.setenv("OS_ORGANISM_ROOT", str(foreign))
        self._write(own, manifest_doc(tag="own"))
        assert sr.release_label() == "own"

    @pytest.mark.parametrize("helper", ["release_identity", "dev_checkout_refusal"])
    def test_an_expected_filesystem_failure_is_unknown(self, own, monkeypatch, helper):
        def unreadable(**kwargs):
            raise PermissionError("private path must not escape")

        monkeypatch.setattr(sr, helper, unreadable)
        assert sr.own_release() == sr.OwnRelease(kind="unknown", tag=None, rehearsal=None)

    def test_a_programming_error_propagates(self, own, monkeypatch):
        def broken(**kwargs):
            raise RuntimeError("programming defect")

        monkeypatch.setattr(sr, "release_identity", broken)
        with pytest.raises(RuntimeError, match="programming defect"):
            sr.release_label()

    def test_this_checkout_is_development(self):
        """The real default root: the Lane checkout the suite runs from."""
        assert sr.release_label() == "development"


class TestProductionPredicate:
    """`is_production_root()`: manifest ∧ no `.git` at or above ∧ the active
    release of its ProdRoot (D1) ∧ state outside.

    Every case runs on a scratch root; none treats this checkout as production.
    The ambient state root is the autouse tmp seed unless a case moves it. A
    negative case builds the full active layout and breaks exactly one leg, so
    it cannot pass for want of the others.
    """

    def test_a_release_root_with_its_state_outside_is_production(self, tmp_path):
        root = active_release(tmp_path / "prod")
        _set_ambient(tmp_path / "state")
        assert sr.is_production_root(root=root) is True
        assert sr.production_identity(root=root).root == root.resolve()

    def test_reached_through_current_it_is_the_same_production_root(self, tmp_path):
        """The runtime spelling: the code runs from `<ProdRoot>/current`."""
        root = active_release(tmp_path / "prod")
        _set_ambient(tmp_path / "state")
        assert sr.production_identity(root=tmp_path / "prod" / "current").root == root.resolve()

    # -- D1: only the release `current` names (BL-168 AC6) -------------------

    def test_an_inactive_release_is_not_production(self, tmp_path):
        """Materialized beside the active one, but `current` names the other."""
        active_release(tmp_path / "prod", release_id="r1")
        other = _release_root(tmp_path / "prod" / "releases" / "r2")
        _set_ambient(tmp_path / "state")
        assert sr.release_identity(root=other).rehearsal is False
        assert sr.is_production_root(root=other) is False

    def test_a_release_without_current_is_not_production(self, tmp_path):
        root = _release_root(tmp_path / "prod" / "releases" / "r1")
        _set_ambient(tmp_path / "state")
        assert sr.is_production_root(root=root) is False

    def test_a_current_whose_target_is_gone_is_not_production(self, tmp_path):
        prod = tmp_path / "prod"
        root = _release_root(prod / "releases" / "r1")
        (prod / "releases" / "gone").mkdir()
        junction(prod / "current", prod / "releases" / "gone")
        (prod / "releases" / "gone").rmdir()
        _set_ambient(tmp_path / "state")
        assert sr.is_production_root(root=root) is False

    def test_a_current_in_a_reparse_loop_is_not_production(self, tmp_path):
        prod = tmp_path / "prod"
        root = _release_root(prod / "releases" / "r1")
        (prod / "loop").mkdir()
        junction(prod / "current", prod / "loop")
        (prod / "loop").rmdir()
        junction(prod / "loop", prod / "current")
        _set_ambient(tmp_path / "state")
        assert sr.is_production_root(root=root) is False

    def test_a_current_that_is_a_copy_not_a_pointer_is_not_production(self, tmp_path):
        """A directory named `current` is another tree, not the active pointer."""
        prod = tmp_path / "prod"
        root = _release_root(prod / "releases" / "r1")
        _release_root(prod / "current")
        _set_ambient(tmp_path / "state")
        assert sr.is_production_root(root=root) is False

    def test_this_dev_lane_is_not_production(self):
        """The default root: this checkout, no manifest, `.git` above it."""
        assert sr.release_identity() is None
        assert sr.is_production_root() is False

    # -- the other legs -------------------------------------------------------

    def test_a_rehearsal_release_is_never_production(self, tmp_path):
        root = active_release(tmp_path / "prod", manifest_doc(rehearsal=True))
        _set_ambient(tmp_path / "state")
        assert sr.release_identity(root=root) is not None
        assert sr.is_production_root(root=root) is False

    def test_no_manifest_is_not_production(self, tmp_path):
        (tmp_path / "rel").mkdir()
        assert sr.is_production_root(root=tmp_path / "rel") is False

    def test_an_invalid_manifest_is_not_production_and_does_not_raise(self, tmp_path):
        """Fail-closed at the gate; the boot is where it stops the host (R-3)."""
        root = active_release(tmp_path / "prod")
        (root / "release.json").write_text("{", encoding="utf-8")
        assert sr.is_production_root(root=root) is False

    def test_a_manifest_copied_into_a_git_worktree_is_not_production(self, tmp_path):
        root = active_release(tmp_path / "prod")
        (root / ".git").mkdir()
        _set_ambient(tmp_path / "state")
        assert sr.is_production_root(root=root) is False

    def test_a_git_file_in_an_ancestor_is_not_production(self, tmp_path):
        """A linked worktree or submodule marks itself with a `.git` FILE."""
        outer = tmp_path / "outer"
        root = active_release(outer / "inner" / "prod")
        (outer / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
        _set_ambient(tmp_path / "state")
        assert sr.is_production_root(root=root) is False

    def test_a_forged_os_organism_root_at_a_manifest_dir_grants_nothing(
        self, tmp_path, monkeypatch
    ):
        """ENV never grants authority: OS_ORGANISM_ROOT may point the config loader
        at a directory carrying a manifest, and the predicate still reads the
        executing code's own root -- this checkout, which has none."""
        forged = _release_root(tmp_path / "forged")
        (forged / "config").mkdir()
        (forged / "config" / "runtime.json").write_text("{}", encoding="utf-8")
        monkeypatch.setenv("OS_ORGANISM_ROOT", str(forged))
        assert sr.release_identity() is None
        assert sr.is_production_root() is False

    def test_a_state_root_inside_the_release_root_is_not_production(self, tmp_path):
        root = active_release(tmp_path / "prod")
        _set_ambient(root / "var" / "data")
        assert sr.is_production_root(root=root) is False

    def test_a_state_root_equal_to_the_release_root_is_not_production(self, tmp_path):
        root = active_release(tmp_path / "prod")
        _set_ambient(root)
        assert sr.is_production_root(root=root) is False

    def test_an_unresolvable_state_root_is_not_production(self, tmp_path):
        root = active_release(tmp_path / "prod")
        assert sr.is_production_root(root=root, bundle_root=tmp_path / "absent") is False

    def test_the_state_root_comes_from_the_selected_config(self, tmp_path):
        root = active_release(tmp_path / "prod")
        outside = tmp_path / "productive-state"
        outside.mkdir()
        bundle = _scratch_bundle(tmp_path, outside.as_posix())
        assert sr.is_production_root(root=root, bundle_root=bundle) is True
        inside = _scratch_bundle(tmp_path / "b2", (root / "data").as_posix())
        assert sr.is_production_root(root=root, bundle_root=inside) is False


@pytest.mark.tier_b
class TestNoGitOnTheProductionPath:
    """BL-162 AP-2: the git-based predicate is gone, and with it every git
    subprocess in this package."""

    def test_no_persistence_module_names_git(self):
        package = Path(sr.__file__).resolve().parent
        offenders = []
        for path in sorted(package.rglob("*.py")):
            if "tests" in path.relative_to(package).parts:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            offenders += [
                f"{path.name}:{node.lineno}"
                for node in ast.walk(tree)
                if isinstance(node, ast.Constant) and node.value == "git"
            ]
        assert offenders == []

    def test_state_root_spawns_no_process(self):
        tree = ast.parse(Path(sr.__file__).read_text(encoding="utf-8"))
        imported = {
            alias.name for node in ast.walk(tree)
            if isinstance(node, ast.Import) for alias in node.names
        } | {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
        assert "subprocess" not in imported


@pytest.mark.tier_b
class TestStorePathOracle:
    """BL-162 AC4: no production module outside `db_registry.py` constructs a
    path to the governance, access or assessment store or to `pending_payloads`
    (`store_generation.py` names the payload directory only in the
    base-store list it refuses).

    AST, not grep: a string constant that IS such a path component (optionally
    with leading directories) is a construction; prose that merely names the
    store in a docstring or message is not. Tests and fixtures under `tests/`
    build their own scratch files and are out of scope; the SQL migrations are
    not Python.
    """

    _NAMES = re.compile(
        r"(?:.*[/\\])?(?:(?:governance|access|assessment)\.db|pending_payloads)"
    )
    _EXCLUDED_PARTS = frozenset(
        {"tests", "venv", ".venv", "Z_Archiv", "Spark", "__pycache__"})

    def _production_files(self):
        package_dir = Path(__file__).resolve().parents[2]
        for path in sorted(package_dir.rglob("*.py")):
            if self._EXCLUDED_PARTS & set(path.parts):
                continue
            if path.name.startswith("test_") or path.name == "conftest.py":
                continue
            if path == package_dir / "persistence" / "db_registry.py":
                continue                                # the one allowed holder
            if path == package_dir / "persistence" / "store_generation.py":
                # The base-store list names the payload directory to REFUSE it;
                # its agreement with db_registry is pinned in TestBaseStoreNames.
                continue
            yield package_dir, path

    def test_only_the_registry_constructs_store_paths(self):
        offenders = []
        for package_dir, path in self._production_files():
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                        and self._NAMES.fullmatch(node.value)):
                    offenders.append(
                        f"{path.relative_to(package_dir).as_posix()}:{node.lineno} "
                        f"{node.value!r}")
        assert offenders == [], offenders

    def test_the_registry_is_where_the_names_live(self):
        from os_organism.persistence import db_registry

        assert db_registry.db_file_name("access") == "access.db"
        assert db_registry.ACCESS_PAYLOAD_DIR_NAME == "pending_payloads"
        assert db_registry.access_payload_dir(Path("x")) == Path("x") / "pending_payloads"


# ==========================================================================
# Productive-state-root marker and the registry open guard (BL-168 X2/Y1)
# ==========================================================================

VALID_MARKER = json.dumps({"kind": "gepetto.productive-state-root", "schema_version": 1})


def mark_state_root(root: Path, raw: str = VALID_MARKER) -> Path:
    """Place the productive-state-root marker at ``root`` (scratch roots only)."""
    root.mkdir(parents=True, exist_ok=True)
    marker = root / sr.PRODUCTIVE_MARKER_NAME
    marker.write_text(raw, encoding="utf-8")
    return marker


def _tree(root: Path) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*"))


class TestProductiveMarker:
    """`productive_marker()`: classification by walking up from a path."""

    def test_no_marker_above_is_none(self, tmp_path):
        assert sr.productive_marker(tmp_path / "state" / "registry" / "registry.db") is None

    def test_a_marker_above_a_missing_path_is_found(self, tmp_path):
        marker = mark_state_root(tmp_path / "state")
        found = sr.productive_marker(tmp_path / "state" / "registry" / "registry.db")
        assert found == sr.ProductiveMarker(marker.resolve(), True, "valid")

    def test_a_junction_alias_is_classified_by_its_target(self, tmp_path):
        marker = mark_state_root(tmp_path / "state")
        junction(tmp_path / "alias", tmp_path / "state")
        found = sr.productive_marker(tmp_path / "alias" / "registry" / "registry.db")
        assert found is not None and found.path == marker.resolve()

    @pytest.mark.parametrize("raw", [
        "",
        "{not json",
        json.dumps({"kind": "gepetto.productive-state-root", "schema_version": 2}),
    ])
    def test_an_invalid_marker_still_marks(self, tmp_path, raw):
        mark_state_root(tmp_path / "state", raw)
        found = sr.productive_marker(tmp_path / "state" / "registry.db")
        assert found is not None and found.valid is False and found.detail != "valid"

    def test_an_unreadable_marker_still_marks(self, tmp_path):
        """A directory where the file belongs exists but cannot be read."""
        (tmp_path / "state" / sr.PRODUCTIVE_MARKER_NAME).mkdir(parents=True)
        found = sr.productive_marker(tmp_path / "state" / "registry.db")
        assert found is not None and found.valid is False

    def test_no_cache_a_later_marker_counts_at_once(self, tmp_path):
        target = tmp_path / "state" / "registry.db"
        assert sr.productive_marker(target) is None
        mark_state_root(tmp_path / "state")
        assert sr.productive_marker(target) is not None

    def test_classification_creates_nothing(self, tmp_path):
        mark_state_root(tmp_path / "state")
        before = _tree(tmp_path)
        sr.productive_marker(tmp_path / "state" / "a" / "b" / "registry.db")
        sr.productive_marker(tmp_path / "elsewhere" / "registry.db")
        assert _tree(tmp_path) == before

    def test_no_production_code_creates_a_marker(self):
        """Operator-placed only: the name appears in no production module but
        the one that defines it and the assessment world's deliberately local
        reader (kept local to add no import edge; its classification is
        pinned to `productive_marker` in `test_assessment_db.py`)."""
        holders = [
            path.relative_to(package_dir).as_posix()
            for package_dir, path in TestStorePathOracle()._production_files()
            if "PRODUCTIVE_MARKER_NAME" in (text := path.read_text(encoding="utf-8"))
            or "gepetto-productive-state-root" in text
        ]
        assert holders == [
            "E3/assessment/provenance_snapshot.py",
            "persistence/state_root.py",
        ]


class TestRegistryOpenGuard:
    """X2 matrix: non-production code never opens a registry under a marked
    state root -- not via the configured default, an explicit path or a
    junction alias -- while its own and scratch registries stay open to it.
    Every root is scratch; none depends on the marker of the productive state root.

    "Which code runs" is the real D1 predicate pointed at a scratch release
    (`state_root.is_production_root`, rebound per case), so the
    inactive/active legs are the production predicate, not a stub."""

    @pytest.fixture(autouse=True)
    def _store(self, monkeypatch):
        import os_organism.EC.registry.store as store_mod

        monkeypatch.setattr(store_mod, "_DEFAULT_DB_PATH", None)
        self.store_mod = store_mod

    def _db(self, path: Path) -> Path:
        """An existing registry file, so only the guard can refuse it."""
        import sqlite3

        path.parent.mkdir(parents=True, exist_ok=True)
        sqlite3.connect(str(path)).close()
        return path

    def _run_as(self, monkeypatch, root: Path) -> None:
        real = sr.is_production_root
        monkeypatch.setattr(sr, "is_production_root", lambda: real(root=root))

    def _refused(self, target, *, create=False):
        """Assert the productive refusal, with no SQLite connection made."""
        parent = Path(sr.registry_db_path() if target is None else target).parent
        before = _tree(parent) if parent.exists() else None
        with pytest.raises(self.store_mod.ProductiveRegistryRefused) as exc:
            self.store_mod.RegistryStore(target, create=create)
        assert exc.value.code == "NOT_PRODUCTION_ROOT"
        assert (_tree(parent) if parent.exists() else None) == before
        return exc.value

    @pytest.mark.parametrize("present", [False, True], ids=["absent", "unmarked"])
    def test_the_active_release_is_refused_its_unmarked_state_root(
        self, tmp_path, monkeypatch, present
    ):
        """BL-203 F203-08: the default registry of the active release on an
        absent or unmarked state root is refused with its own code, and nothing
        is created (`create=True` included)."""
        state = tmp_path / "prod-state"
        if present:
            state.mkdir()
        _set_ambient(state)
        prod = tmp_path / "prod"
        active_release(prod)
        monkeypatch.setattr(sr, "_code_root", lambda: prod / "current")
        for create in (False, True):
            with pytest.raises(sr.UnmarkedProductionRoot) as exc:
                self.store_mod.RegistryStore(create=create)
            assert exc.value.code == sr.UNMARKED_PRODUCTION_ROOT
            assert isinstance(exc.value, self.store_mod.OPEN_REFUSALS)
        assert (_tree(state) == []) if present else not state.exists()

    def test_dev_opens_its_own_registry(self, tmp_path):
        _set_ambient(tmp_path / "state")
        db = self._db(sr.registry_db_path())
        with self.store_mod.RegistryStore() as store:
            assert store.db_path == db

    def test_dev_opens_a_scratch_registry(self, tmp_path):
        db = self._db(tmp_path / "scratch" / "registry.db")
        with self.store_mod.RegistryStore(db) as store:
            assert store.db_path == db

    def test_dev_is_refused_the_marked_root_its_instance_config_names(
        self, tmp_path, monkeypatch
    ):
        """OD9's bridge: an instance configuration (`OS_ORGANISM_INSTANCE_DIR`) that
        names the productive state root as `paths.data_dir`."""
        marked = tmp_path / "prod-state"
        mark_state_root(marked)
        db = self._db(marked / "registry" / "registry.db")
        instance = tmp_path / "instance"
        instance.mkdir()
        (instance / "runtime.local.json").write_text(
            json.dumps({"paths": {"data_dir": marked.as_posix()}}), encoding="utf-8")
        monkeypatch.setenv("OS_ORGANISM_INSTANCE_DIR", str(instance))
        bundle = _scratch_bundle(tmp_path, "var/data")
        _set_ambient(sr.resolve_state_root(bundle_root=bundle))
        assert sr.registry_db_path() == db
        refusal = self._refused(None)
        assert refusal.db_path == db and str(marked) in str(refusal)

    def test_dev_is_refused_an_explicit_path_under_a_marked_root(self, tmp_path):
        mark_state_root(tmp_path / "prod-state")
        self._refused(self._db(tmp_path / "prod-state" / "registry" / "registry.db"))
        self._refused(self._db(tmp_path / "prod-state" / "a" / "b" / "copy.db"))

    def test_dev_is_refused_a_junction_alias_of_a_marked_root(self, tmp_path):
        mark_state_root(tmp_path / "prod-state")
        self._db(tmp_path / "prod-state" / "registry" / "registry.db")
        junction(tmp_path / "alias", tmp_path / "prod-state")
        self._refused(tmp_path / "alias" / "registry" / "registry.db")

    @pytest.mark.parametrize("raw", ["{not json"])
    def test_dev_is_refused_under_an_invalid_marker(self, tmp_path, raw):
        mark_state_root(tmp_path / "prod-state", raw)
        refusal = self._refused(self._db(tmp_path / "prod-state" / "registry.db"))
        assert "marker (" in refusal.detail

    def test_create_intent_never_bypasses_the_guard(self, tmp_path):
        mark_state_root(tmp_path / "prod-state")
        target = tmp_path / "prod-state" / "registry" / "registry.db"
        self._refused(target, create=True)
        assert not target.parent.exists()

    def test_the_guard_runs_before_any_connection(self, tmp_path, monkeypatch):
        mark_state_root(tmp_path / "prod-state")
        db = self._db(tmp_path / "prod-state" / "registry.db")

        def tripwire(*args, **kwargs):
            raise AssertionError("sqlite3.connect reached past the guard")

        monkeypatch.setattr(self.store_mod.sqlite3, "connect", tripwire)
        self._refused(db)

    def test_an_inactive_release_is_refused(self, tmp_path, monkeypatch):
        active_release(tmp_path / "prod", release_id="r1")
        inactive = _release_root(tmp_path / "prod" / "releases" / "r2")
        marked = tmp_path / "prod-state"
        mark_state_root(marked)
        _set_ambient(marked)
        self._run_as(monkeypatch, inactive)
        self._refused(self._db(sr.registry_db_path()))

    def test_the_active_current_opens_the_marked_registry(self, tmp_path, monkeypatch):
        active_release(tmp_path / "prod")
        marked = tmp_path / "prod-state"
        mark_state_root(marked)
        _set_ambient(marked)
        db = self._db(sr.registry_db_path())
        self._run_as(monkeypatch, tmp_path / "prod" / "current")
        with self.store_mod.RegistryStore() as store:
            assert store.db_path == db

    def test_the_active_current_is_still_refused_a_missing_registry(
        self, tmp_path, monkeypatch
    ):
        """Production authority does not lift R4: a lost productive registry
        is refused, not recreated empty."""
        active_release(tmp_path / "prod")
        marked = tmp_path / "prod-state"
        mark_state_root(marked)
        _set_ambient(marked)
        self._run_as(monkeypatch, tmp_path / "prod" / "current")
        with pytest.raises(self.store_mod.RegistryMissingError):
            self.store_mod.RegistryStore()
        assert _tree(marked) == [sr.PRODUCTIVE_MARKER_NAME]

    def test_a_generation_refusal_keeps_its_own_code(self, tmp_path, monkeypatch):
        """The registry does not flatten a generation refusal to
        NOT_PRODUCTION_ROOT -- a capable active release asked for the base
        registry is told FOREIGN_GENERATION, and its default open lands on its
        own complete generation."""
        prod = tmp_path / "prod"
        capable_release(prod)
        monkeypatch.setattr(sr, "_code_root", lambda: prod / "current")
        marked = tmp_path / "prod-state"
        mark_state_root(marked)
        _set_ambient(marked)
        base = self._db(marked / "registry" / "registry.db")
        with pytest.raises(sr.GenerationRefused) as caught:
            self.store_mod.RegistryStore(base)
        assert caught.value.code == sr.FOREIGN_GENERATION
        assert isinstance(caught.value, self.store_mod.OPEN_REFUSALS)
        build_generation(marked)
        with self.store_mod.RegistryStore() as store:
            assert store.db_path == marked / "generations" / "r1" / "registry" / "registry.db"


# ==========================================================================
# Store generations: capability-gated resolution
# ==========================================================================


def capable_release(prod: Path, doc: object = None, *, release_id: str = "r1") -> Path:
    """``active_release`` whose tree carries the store-generation capability file."""
    root = active_release(prod, doc, release_id=release_id)
    capability = root / store_generation.CAPABILITY_FILE
    capability.parent.mkdir(parents=True, exist_ok=True)
    capability.write_text("", encoding="utf-8")
    return root


def generation_doc(release_id: str = "r1", **overrides) -> dict:
    """A valid, COMPLETE generation.json v1 for ``manifest_doc()``'s commit."""
    doc = {
        "kind": "gepetto.store-generation",
        "schema_version": 1,
        "release_id": release_id,
        "commit": _COMMIT,
        "built_from": "base",
        "attempt_id": "20261125T000000Z-0a1b2c3d",
        "state": "COMPLETE",
        "completed_at": "2026-11-25T00:00:00Z",
        "files": [],
    }
    doc.update(overrides)
    return doc


def build_generation(state: Path, release_id: str = "r1", doc: object = None,
                     *, raw: str | None = None, roles=None) -> Path:
    """``<state>/generations/<id>``: the record plus an empty file per role store."""
    directory = state / "generations" / release_id
    for role in sorted(store_generation.GENERATION_ROLES if roles is None else roles):
        (directory / role).mkdir(parents=True, exist_ok=True)
        (directory / role / f"{role}.db").write_bytes(b"")
    directory.mkdir(parents=True, exist_ok=True)
    text = raw if raw is not None else json.dumps(generation_doc(release_id) if doc is None else doc)
    (directory / "generation.json").write_text(text, encoding="utf-8")
    return directory


class TestGenerationResolver:
    """`store_dir` / `generation_id`: a generation only for a capable,
    non-rehearsal release on a marked root; everything else as before."""

    def _as_release(self, monkeypatch, tmp_path, *, capable=True, rehearsal=False,
                    marked=True) -> Path:
        prod = tmp_path / "prod"
        make = capable_release if capable else active_release
        make(prod, manifest_doc(rehearsal=rehearsal))
        monkeypatch.setattr(sr, "_code_root", lambda: prod / "current")
        state = tmp_path / "state"
        state.mkdir()
        if marked:
            mark_state_root(state)
        _set_ambient(state)
        return state

    @pytest.mark.parametrize("capable, rehearsal, marked, expected", [
        pytest.param(True, False, True, "r1", id="capable-marked"),
        pytest.param(False, False, True, None, id="not-capable"),
        pytest.param(True, False, False, None, id="unmarked"),
        pytest.param(True, True, True, None, id="rehearsal"),
    ])
    def test_the_generation_id_needs_capability_identity_and_marker(
        self, tmp_path, monkeypatch, capable, rehearsal, marked, expected
    ):
        state = self._as_release(monkeypatch, tmp_path, capable=capable,
                                 rehearsal=rehearsal, marked=marked)
        assert sr.generation_id() == expected
        home = state / "generations" / "r1" if expected else state
        from os_organism.persistence import db_registry

        for role in sorted(sr.STORE_ROLES):
            target = home if role in store_generation.GENERATION_ROLES else state
            assert sr.store_dir(role) == target / role
        assert sr.registry_db_path() == home / "registry" / "registry.db"
        assert db_registry.DEFAULT_DB_REGISTRY["access"].db_path == home / "access" / "access.db"
        assert sr.deployment_binding_path() == state / "deployment_targets.yaml"

    def test_a_dev_checkout_or_a_damaged_manifest_has_no_generation(self, tmp_path, monkeypatch):
        state = tmp_path / "state"
        mark_state_root(state)
        _set_ambient(state)
        checkout = tmp_path / "checkout"
        (checkout / store_generation.CAPABILITY_FILE).parent.mkdir(parents=True)
        (checkout / store_generation.CAPABILITY_FILE).write_text("", encoding="utf-8")
        monkeypatch.setattr(sr, "_code_root", lambda: checkout)
        assert sr.generation_id() is None
        (checkout / "release.json").write_text("{broken", encoding="utf-8")
        assert sr.generation_id() is None
        assert sr.store_dir("registry") == state / "registry"

    def test_an_uninspectable_capability_file_is_capable(self, tmp_path, monkeypatch):
        """Fail closed: a capability entry that cannot be inspected counts."""
        state = self._as_release(monkeypatch, tmp_path, capable=False)
        real = store_generation.os.lstat

        def denied(path, *args, **kwargs):
            if Path(path).name == store_generation.CAPABILITY_FILE.name:
                raise PermissionError(13, "denied", str(path))
            return real(path, *args, **kwargs)

        monkeypatch.setattr(store_generation.os, "lstat", denied)
        assert sr.store_dir("governance") == state / "generations" / "r1" / "governance"

    @pytest.mark.parametrize("bad", ["", ".", "..", "a/b", "a\\b", "c:x", 7])
    def test_a_generation_dir_is_one_name_below_generations(self, bad):
        assert sr.generation_dir("v1.8.0") == sr.resolve_state_root() / "generations" / "v1.8.0"
        with pytest.raises(ValueError):
            sr.generation_dir(bad)


class TestBaseStoreNames:
    """The base-store list names what other modules create beside a store;
    if a producer renames its file, a pre-generation store file would stop
    being refused and a capable release could write into it."""

    def test_the_base_store_list_names_the_producers_files(self, tmp_path):
        from os_organism.persistence import db_registry, recovery

        _set_ambient(tmp_path / "state")
        produced = {
            "access": [db_registry.db_file_name("access"), db_registry.ACCESS_PAYLOAD_DIR_NAME],
            "registry": [sr.registry_db_path().name, sr.registry_backups_dir().name,
                         sr.registry_snapshots_dir().name],
        }
        for role in sorted(store_generation.GENERATION_ROLES):
            db = tmp_path / "state" / role / db_registry.db_file_name(role)
            produced.setdefault(role, []).extend([
                db.name, db.name + "-wal", db.name + "-shm", db.name + "-journal",
                recovery._breaker_path(db, role).name, recovery._panic_path(db, role).name,
            ])
        for role, names in produced.items():
            for name in names:
                assert store_generation.is_base_store(role, [name, "x"]), (role, name)
        assert not store_generation.is_base_store("registry", ["notes.txt"])
        assert not store_generation.is_base_store("registry", [])
        assert not store_generation.is_base_store("log", ["registry.db"])


def freeze_doc(**overrides) -> dict:
    """A valid, complete freeze record v1 of the base layout."""
    doc = {
        "kind": "gepetto.generation-freeze", "schema_version": 1, "generation": "base",
        "operation": {"kind": "release", "id": "20261126T000000Z-0a1b2c3d"},
        "frozen_at": "2026-11-26T00:00:00Z", "complete": True,
        "files": [{"role": "registry", "name": "registry.db", "bytes": 4096, "sha256": "a" * 64},
                  {"role": "access", "name": "pending_payloads/p-1.json", "bytes": 0, "sha256": "b" * 64}],
    }
    doc.update(overrides)
    return doc


def _entry(**overrides) -> dict:
    entry = {"role": "registry", "name": "registry.db", "bytes": 1, "sha256": "c" * 64}
    entry.update(overrides)
    return entry


class TestFreezeRecord:
    """The freeze-record format v1: what a reader of its content requires
    (presence alone stays the freeze verdict, `freeze_problem`)."""

    def test_a_complete_record_reads_with_its_files(self, tmp_path):
        path = tmp_path / "base.json"
        path.write_text(json.dumps(freeze_doc()), encoding="utf-8")
        record = store_generation.read_freeze_record(path)
        assert (record.generation, record.operation_kind, record.complete) == ("base", "release", True)
        assert record.files[1] == store_generation.FileRecord("access", "pending_payloads/p-1.json", 0, "b" * 64)
        assert store_generation.file_sha256(path) == hashlib.sha256(path.read_bytes()).hexdigest()

    def test_the_first_write_is_incomplete_and_lists_no_files(self):
        record = store_generation.parse_freeze_record(
            freeze_doc(generation="r1", complete=False, files=[], operation={"kind": "cutover", "id": "c1"}))
        assert (record.generation, record.complete, record.files) == ("r1", False, ())

    @pytest.mark.parametrize("doc,text", [
        pytest.param(freeze_doc(extra=1), "unknown keys ['extra']", id="extra-key"),
        pytest.param({k: v for k, v in freeze_doc().items() if k != "frozen_at"}, "missing keys", id="missing-key"),
        pytest.param(freeze_doc(kind="gepetto.store-generation"), "kind", id="kind"),
        pytest.param(freeze_doc(schema_version=True), "schema_version", id="version-bool"),
        pytest.param(freeze_doc(generation="a/b"), "neither a release id", id="generation"),
        pytest.param(freeze_doc(operation={"kind": "release"}), "operation must be", id="operation-keys"),
        pytest.param(freeze_doc(operation={"kind": "switch", "id": "x"}), "operation kind", id="operation-kind"),
        pytest.param(freeze_doc(frozen_at="yesterday"), "ISO-8601", id="frozen-at"),
        pytest.param(freeze_doc(complete=1), "complete must be a boolean", id="complete"),
        pytest.param(freeze_doc(complete=False), "an incomplete record lists no files", id="incomplete-with-files"),
        pytest.param(freeze_doc(files=[_entry(), _entry(name="REGISTRY.db")]), "twice", id="duplicate"),
        pytest.param(freeze_doc(files=[_entry(role="log")]), "not a generation role", id="role"),
        pytest.param(freeze_doc(files=[_entry(name="snapshots\\x.db")]), "forward slashes", id="backslash"),
        pytest.param(freeze_doc(files=[_entry(name="../registry.db")]), "'..'", id="escape"),
        pytest.param(freeze_doc(files=[_entry(name="/registry.db")]), "forward slashes", id="absolute"),
        pytest.param(freeze_doc(files=[_entry(bytes=True)]), "bytes", id="bytes-bool"),
        pytest.param(freeze_doc(files=[_entry(sha256="C" * 64)]), "lowercase hex", id="sha-case"),
        pytest.param(freeze_doc(files=[_entry(extra=1)]), "file entry keys", id="entry-keys"),
    ])
    def test_a_record_that_is_not_v1_is_refused_by_name(self, doc, text):
        with pytest.raises(store_generation.FreezeRecordError) as caught:
            store_generation.parse_freeze_record(doc)
        assert text in str(caught.value), str(caught.value)

    def test_an_unreadable_record_is_refused_with_its_path(self, tmp_path):
        path = tmp_path / "r1.json"
        path.write_bytes(b"{not json")
        with pytest.raises(store_generation.FreezeRecordError, match="not valid JSON"):
            store_generation.read_freeze_record(path)

    def test_base_is_reserved_as_a_release_id(self):
        """`base.json` is the base layout's freeze record: a release named
        `base` would freeze into the same file, so it has no generation."""
        for name in ("base", "BASE"):
            assert "reserved" in store_generation.release_id_problem(name)
        with pytest.raises(ValueError, match="reserved"):
            sr.generation_dir("base")
