"""Bundle source provenance and the dist output convention (state root, BL-162)."""

import datetime
import json
import tarfile
from pathlib import Path

import pytest

from Gepetto.EC.device_agents.deploy import build
from Gepetto.EC.device_agents.deploy.manifests import ReleaseManifest, SourceProvenance

from ._release_fixture import CLIENT_ID, write_release

FIXED_DAY = datetime.date(2026, 7, 11)


class _Build:
    """Holder for the per-test release path (set by the autouse fixture)."""

    release = None


@pytest.fixture(autouse=True)
def _release(tmp_path_factory, monkeypatch):
    """Every build in this module needs a profile release; none of these tests
    is about its contents, so one synthetic release serves them all."""
    monkeypatch.setattr(
        _Build, "release", write_release(tmp_path_factory.mktemp("release")),
        raising=False,
    )
FIXED_NOW = datetime.datetime(2026, 7, 11, 9, 30, tzinfo=datetime.timezone.utc)
SHA = "9f8e7d6c5b4a39281706f5e4d3c2b1a098765432"


def fake_git(branch="feature/bl-119-parallel-topology", commit=SHA, dirty=False, fail=False):
    """Git runner returning canned provenance; records every invocation."""
    calls = []

    def _run(args):
        calls.append(list(args))
        if fail:
            raise build.GitError("git unavailable (fake)")
        if args[:2] == ["rev-parse", "--abbrev-ref"]:
            return branch + "\n"
        if args[:1] == ["rev-parse"]:
            return commit + "\n"
        if args[:1] == ["status"]:
            return " M Gepetto/M2/service.py\n" if dirty else "\n"
        raise AssertionError(f"unexpected git call: {args}")

    _run.calls = calls
    return _run


def _release_manifest(bundle_path, tmp_path):
    dest = tmp_path / "extracted"
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(bundle_path, "r:gz") as tar:
        tar.extractall(dest)
    return json.loads((dest / "agent" / "release-manifest.json").read_text(encoding="utf-8"))


class TestSourceProvenanceFunction:
    def test_records_branch_commit_and_clean_flag(self):
        src = build.source_provenance(fake_git(), now=FIXED_NOW)
        assert src.branch == "feature/bl-119-parallel-topology"
        assert src.commit == SHA
        assert src.dirty is False
        assert src.built_at == FIXED_NOW.isoformat()

    def test_dirty_worktree_sets_the_flag(self):
        assert build.source_provenance(fake_git(dirty=True), now=FIXED_NOW).dirty is True

    def test_full_sha_is_kept_not_abbreviated(self):
        assert build.source_provenance(fake_git(), now=FIXED_NOW).commit == SHA

    def test_outside_a_checkout_returns_none(self):
        assert build.source_provenance(fake_git(fail=True)) is None

    def test_only_read_only_git_commands_are_issued(self):
        runner = fake_git()
        build.source_provenance(runner, now=FIXED_NOW)
        assert [c[0] for c in runner.calls] == ["rev-parse", "rev-parse", "status"]

    def test_built_at_is_utc(self):
        assert build.source_provenance(fake_git(), now=FIXED_NOW).built_at.endswith("+00:00")


class TestManifestCarriesSource:
    def test_source_block_lands_in_the_manifest(self, tmp_path):
        out = tmp_path / "b.tar.gz"
        build.build_bundle("dgx_spark", out, profiles_dir=_Build.release, client_id=CLIENT_ID, today=FIXED_DAY, git_runner=fake_git())
        source = _release_manifest(out, tmp_path)["source"]
        assert source["branch"] == "feature/bl-119-parallel-topology"
        assert source["commit"] == SHA
        assert source["dirty"] is False

    def test_dirty_build_is_allowed_and_flagged(self, tmp_path, capsys):
        out = tmp_path / "b.tar.gz"
        build.build_bundle("dgx_spark", out, profiles_dir=_Build.release, client_id=CLIENT_ID, today=FIXED_DAY, git_runner=fake_git(dirty=True))
        assert _release_manifest(out, tmp_path)["source"]["dirty"] is True
        assert "DIRTY" in capsys.readouterr().out

    def test_no_git_yields_null_source_and_warns(self, tmp_path, capsys):
        out = tmp_path / "b.tar.gz"
        build.build_bundle("dgx_spark", out, profiles_dir=_Build.release, client_id=CLIENT_ID, today=FIXED_DAY, git_runner=fake_git(fail=True))
        assert _release_manifest(out, tmp_path)["source"] is None
        assert "no git provenance" in capsys.readouterr().out

    def test_summary_echoes_the_source_block(self, tmp_path):
        summary = build.build_bundle(
            "dgx_spark", tmp_path / "b.tar.gz", profiles_dir=_Build.release, client_id=CLIENT_ID, today=FIXED_DAY, git_runner=fake_git()
        )
        assert summary["source"]["commit"] == SHA

    def test_source_is_not_part_of_file_hashing(self, tmp_path):
        """The manifest excludes itself from its own file list — hashes must not move."""
        a = tmp_path / "a.tar.gz"
        b = tmp_path / "b.tar.gz"
        build.build_bundle("dgx_spark", a, profiles_dir=_Build.release, client_id=CLIENT_ID, today=FIXED_DAY, git_runner=fake_git())
        build.build_bundle("dgx_spark", b, profiles_dir=_Build.release, client_id=CLIENT_ID, today=FIXED_DAY, git_runner=fake_git(dirty=True, commit="0" * 40))
        files_a = _release_manifest(a, tmp_path / "xa")["files"]
        files_b = _release_manifest(b, tmp_path / "xb")["files"]
        assert files_a == files_b


class TestAdditiveCompatibility:
    def test_pre_ap6_manifest_without_source_still_parses(self):
        legacy = {
            "release_id": "agent-1.0.1_profiles-2026.07.11.5",
            "agent": {"version": "1.0.1", "platform": "linux", "target_type": "dgx_spark"},
            "files": [{"path": "app/main.py", "sha256": "ab" * 32}],
        }
        assert ReleaseManifest(**legacy).source is None

    def test_unknown_future_fields_are_ignored_not_rejected(self):
        """Extra keys must never make an old device reject a new bundle."""
        manifest = {
            "release_id": "r", "agent": {"version": "1.0.0", "platform": "linux",
            "target_type": "dgx_spark"}, "files": [], "some_future_field": 42,
        }
        assert ReleaseManifest(**manifest).release_id == "r"

    def test_explicit_null_source_parses(self):
        manifest = {
            "release_id": "r", "agent": {"version": "1.0.0", "platform": "linux",
            "target_type": "dgx_spark"}, "files": [], "source": None,
        }
        assert ReleaseManifest(**manifest).source is None

    def test_source_round_trips(self):
        src = SourceProvenance(branch="master", commit=SHA, dirty=False, built_at="2026-07-11T09:30:00+00:00")
        assert SourceProvenance(**src.model_dump()) == src


class TestOutputConvention:
    """BL-162 WO-1b: the default destination is `dist_dir()` on the state root.
    Each test seeds the ambient root to tmp, so none reads the operator's config."""

    @pytest.fixture
    def state(self, tmp_path, monkeypatch):
        from Gepetto.persistence import state_root

        root = tmp_path / "state-root"
        monkeypatch.setitem(state_root._CACHE, None, root)
        return root

    def test_default_path_is_the_state_root_dist_dir(self, state):
        path = build.default_output_path("agent-1.0.2_profiles-2026.07.14.1")
        assert path.parent == state / "dist"
        assert path.name == "bundle-agent-1.0.2_profiles-2026.07.14.1.tar.gz"

    def test_the_default_is_never_inside_the_checkout(self, state):
        checkout = Path(build.__file__).resolve().parents[3]
        assert checkout not in build.default_output_path("r").parents
        assert checkout not in build.default_profiles_output_path("c", "a" * 64).parents

    def test_the_profiles_default_shares_the_dist_dir(self, state):
        assert build.default_profiles_output_path("c", "a" * 64).parent == state / "dist"

    def test_explicit_output_still_wins(self, tmp_path):
        out = tmp_path / "custom" / "mine.tar.gz"
        summary = build.build_bundle("dgx_spark", out, profiles_dir=_Build.release, client_id=CLIENT_ID, today=FIXED_DAY, git_runner=fake_git())
        assert summary["bundle_path"] == str(out)
        assert out.is_file()

    def test_omitted_output_resolves_to_the_default(self, tmp_path, monkeypatch):
        monkeypatch.setattr(build, "_DIST_DIR", tmp_path / "var" / "dist")
        summary = build.build_bundle("dgx_spark", profiles_dir=_Build.release, client_id=CLIENT_ID, today=FIXED_DAY, git_runner=fake_git())
        expected = tmp_path / "var" / "dist" / f"bundle-{summary['release_id']}.tar.gz"
        assert summary["bundle_path"] == str(expected)
        assert expected.is_file()


class TestNoRemoteIO:
    def test_build_module_imports_no_network_client(self):
        import inspect

        source = inspect.getsource(build)
        for forbidden in ("httpx", "requests", "urllib.request", "socket", "subprocess"):
            assert forbidden not in source, f"build.py must stay pure-local ({forbidden})"


@pytest.mark.parametrize("dirty", [True, False])
def test_manifest_is_valid_json_either_way(tmp_path, dirty):
    out = tmp_path / "b.tar.gz"
    build.build_bundle("dgx_spark", out, profiles_dir=_Build.release, client_id=CLIENT_ID, today=FIXED_DAY, git_runner=fake_git(dirty=dirty))
    assert ReleaseManifest(**_release_manifest(out, tmp_path)).source.dirty is dirty
