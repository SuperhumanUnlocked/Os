"""Liveness facts, capped rows, and the output contract.

Everything here runs offline against captured payload shapes. The states worth
testing — a project the index has marked archived, a yanked release above what
is installed, an index that dates nothing — are states pypi.org will not hold on
demand, and a suite that waited for one would never run.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from os_organism.Epoptis.dependency_reporting import adapters as ad
from os_organism.Epoptis.dependency_reporting import declarations as dec

from . import host_observation_cache

REAL_MANIFEST = Path(__file__).resolve().parent.parent / "dependency_manifest.yaml"
REPO_ROOT = Path(__file__).resolve().parents[4]
@pytest.fixture(autouse=True)
def _observe_host_once(monkeypatch):
    """Take the repository scan and the host probes once per process (D23).

    The tests in this module assert on how an observation is processed, so
    replaying the first real one costs them nothing and saves ~9 s each. See
    `host_observation_cache` for why this is a cache and not a fake.
    """
    host_observation_cache.install(monkeypatch)


def _payload(versions, files=(), status="active"):
    return {
        "name": "sample",
        "versions": list(versions),
        "files": [{"filename": f, "yanked": y, "upload-time": t} for f, y, t in files],
        "project-status": {"status": status},
        "meta": {"api-version": "1.4"},
    }


def _wheel(version, yanked=False, uploaded=None):
    return (f"sample-{version}-py3-none-any.whl", yanked, uploaded or f"20{version[0]}0-01-01T00:00:00Z")


# --------------------------------------------------------------------------
# MUST 6 — declaration-capped rows
# --------------------------------------------------------------------------


def _observation(**over):
    base = {
        "name": "sample",
        "comparison_upstream": "behind",
        "installed_version": "1.0.0",
        "latest_observed_version": "2.0.0",
        "declared_specifier": "<2.0,>=1.0",
    }
    base.update(over)
    return base


# --------------------------------------------------------------------------
# MUST 8 / 9 / 10 — two artifacts, atomic, and nothing ever deleted
# --------------------------------------------------------------------------


def test_a_partially_written_view_is_never_observable(tmp_path):
    """The old bytes stay whole until the new ones are complete."""
    from os_organism.Epoptis.dependency_reporting.report import _replace_atomically

    target = tmp_path / "latest.json"
    target.write_text('{"generation": 1}', encoding="utf-8")

    real_write = Path.write_text

    def explode(self, text, **kwargs):
        real_write(self, text, **kwargs)
        if self.name.endswith(".tmp"):
            raise OSError("disk full half way through")

    Path.write_text = explode
    try:
        with pytest.raises(OSError):
            _replace_atomically(target, '{"generation": 2}')
    finally:
        Path.write_text = real_write

    # The reader still sees generation 1, whole.
    assert json.loads(target.read_text(encoding="utf-8")) == {"generation": 1}


# ---------------------------------------------------------------------------
# BL-162 WO-1-R2: module-local output defaults, explicit dirs from the launcher,
# and no persistence/config import (PL ruling b)
# ---------------------------------------------------------------------------


class TestOutputDirs:
    @pytest.mark.parametrize("flag", ["--reports-dir"])
    def test_an_output_dir_inside_a_release_is_refused_before_anything_runs(
        self, monkeypatch, tmp_path, capsys, flag
    ):
        """BL-168 AP-3: a release is observed, never written into."""
        from os_organism.Epoptis.dependency_reporting import report as report_mod

        release = tmp_path / "releases" / "v9"
        release.mkdir(parents=True)
        (release / "release.json").write_text("{}", encoding="utf-8")
        target = release / "os_organism" / "out"

        def never(**_k):
            raise AssertionError("generate_report ran although the output dir was refused")

        monkeypatch.setattr(report_mod, "generate_report", never)
        assert report_mod.main([flag, str(target)]) == report_mod.EXIT_OUTPUT_INSIDE_RELEASE
        assert not target.exists()
        err = capsys.readouterr().err
        assert "OUTPUT INSIDE A RELEASE" in err and "(given)" in err and str(release) in err

# --- rule tables ------------------------------------------------------------


def _rule_a_yank_at_or_above_installed_carries_the_publishers_own_reason():
    slim = ad.slim_simple_payload(
        _payload(
            ["1.0", "1.1", "1.2"],
            files=[
                _wheel("1.0"),
                ("sample-1.1-py3-none-any.whl", "fatal regression when combined with pytest-cov", "2021-01-01T00:00:00Z"),
                _wheel("1.2"),
            ],
        )
    )
    signals = ad.liveness_facts(slim, installed="1.0")["deprecation_signals"]
    assert len(signals) == 1
    assert signals[0]["kind"] == "yanked-release"
    assert signals[0]["version"] == "1.1"
    assert signals[0]["detail"] == "fatal regression when combined with pytest-cov"


def _rule_a_yank_below_installed_is_archaeology_and_is_scoped_out():
    """inspect-ai yanked 0.0.1 years ago. Nobody on 0.3.258 needs to hear it."""
    slim = ad.slim_simple_payload(
        _payload(
            ["0.0.1", "1.0"],
            files=[("sample-0.0.1-py3-none-any.whl", "not a valid version", "2019-01-01T00:00:00Z"), _wheel("1.0")],
        )
    )
    assert ad.liveness_facts(slim, installed="1.0")["deprecation_signals"] == []
    # ... and the same payload DOES signal for someone still on the old version.
    assert len(ad.liveness_facts(slim, installed="0.0.1")["deprecation_signals"]) == 1


def _rule_a_non_active_project_status_is_a_signal():
    slim = ad.slim_simple_payload(_payload(["1.0"], files=[_wheel("1.0")], status="archived"))
    signals = ad.liveness_facts(slim, installed="1.0")["deprecation_signals"]
    assert [s["kind"] for s in signals] == ["project-status"]
    assert "archived" in signals[0]["detail"]


def _rule_an_unconstrained_or_unreadable_declaration_is_cannot_tell_not_no():
    assert dec.declaration_is_ceiling(_observation(declared_specifier="(unconstrained)")) is None
    assert dec.declaration_is_ceiling(_observation(declared_specifier="not a specifier")) is None
    assert dec.declaration_is_ceiling(_observation(latest_observed_version=None)) is None


def _rule_dates_come_from_the_pep_691_response_itself():
    """MUST 3 — no second endpoint is needed; PEP 700 upload-time is on the same body."""
    slim = ad.slim_simple_payload(
        _payload(
            ["1.0", "1.1"],
            files=[_wheel("1.0", uploaded="2020-01-01T00:00:00Z"), _wheel("1.1", uploaded="2021-06-02T09:00:00Z")],
        )
    )
    facts = ad.liveness_facts(slim, installed="1.0")
    assert facts["latest_release_date"] == "2021-06-02T09:00:00Z"
    assert facts["recent_release_dates"][0] == {"version": "1.1", "released": "2021-06-02T09:00:00Z"}


def _rule_prereleases_and_yanked_releases_are_not_in_the_recent_list():
    slim = ad.slim_simple_payload(
        _payload(
            ["1.0", "1.1rc1", "1.2"],
            files=[_wheel("1.0"), _wheel("1.1rc1"), ("sample-1.2-py3-none-any.whl", "bad", "2022-01-01T00:00:00Z")],
        )
    )
    facts = ad.liveness_facts(slim, installed="1.0")
    assert [e["version"] for e in facts["recent_release_dates"]] == ["1.0"]
    assert facts["latest_release_date"] == facts["recent_release_dates"][0]["released"]


def _rule_recent_releases_are_newest_first_and_capped():
    versions = [f"1.{n}" for n in range(12)]
    slim = ad.slim_simple_payload(_payload(versions, files=[_wheel(v) for v in versions]))
    facts = ad.liveness_facts(slim, installed="1.0")
    assert len(facts["recent_release_dates"]) == ad.RECENT_RELEASE_COUNT
    assert [e["version"] for e in facts["recent_release_dates"]] == ["1.11", "1.10", "1.9", "1.8", "1.7"]


@pytest.mark.tier_b
@pytest.mark.parametrize("rule", [
    _rule_a_yank_at_or_above_installed_carries_the_publishers_own_reason,
    _rule_a_yank_below_installed_is_archaeology_and_is_scoped_out,
    _rule_a_non_active_project_status_is_a_signal,
    _rule_an_unconstrained_or_unreadable_declaration_is_cannot_tell_not_no,
    _rule_dates_come_from_the_pep_691_response_itself,
    _rule_prereleases_and_yanked_releases_are_not_in_the_recent_list,
    _rule_recent_releases_are_newest_first_and_capped,
], ids=[
    'a_yank_at_or_above_installed_carries_the_publishers_own_reason',
    'a_yank_below_installed_is_archaeology_and_is_scoped_out',
    'a_non_active_project_status_is_a_signal',
    'an_unconstrained_or_unreadable_declaration_is_cannot_tell_not_no',
    'dates_come_from_the_pep_691_response_itself',
    'prereleases_and_yanked_releases_are_not_in_the_recent_list',
    'recent_releases_are_newest_first_and_capped',
])
def test_liveness_rules(rule, run_rule):
    run_rule(rule)


def _rule_a_row_that_is_not_behind_is_never_capped():
    assert dec.declaration_is_ceiling(_observation(comparison_upstream="equal")) is False
    assert dec.declaration_is_ceiling(_observation(comparison_upstream="unknown")) is False


def _rule_the_mcp_case_is_capped_by_its_own_declaration():
    """installed 1.28.1, published 2.0.0, declared <2.0 — the ceiling is local."""
    assert dec.declaration_is_ceiling(
        _observation(name="mcp", installed_version="1.28.1", latest_observed_version="2.0.0",
                     declared_specifier="<2.0,>=1.28")
    ) is True


def _rule_the_ruff_case_is_behind_and_conforming_but_not_capped():
    """Behind + conforming is NOT sufficient — 0.16.3 satisfies `>=0.16.1`.

    This is the case that makes the containment check necessary rather than
    decorative: without it, every behind-and-conforming row would be labelled
    capped and the label would mean nothing.
    """
    assert dec.declaration_is_ceiling(
        _observation(name="ruff", installed_version="0.16.2", latest_observed_version="0.16.3",
                     declared_specifier=">=0.16.1")
    ) is False


@pytest.mark.tier_b
@pytest.mark.parametrize("rule", [
    _rule_a_row_that_is_not_behind_is_never_capped,
    _rule_the_mcp_case_is_capped_by_its_own_declaration,
    _rule_the_ruff_case_is_behind_and_conforming_but_not_capped,
], ids=[
    'a_row_that_is_not_behind_is_never_capped',
    'the_mcp_case_is_capped_by_its_own_declaration',
    'the_ruff_case_is_behind_and_conforming_but_not_capped',
])
def test_cap_rules(rule, run_rule):
    run_rule(rule)
