"""Product dependency declarations and lock parity across the root/Assessment worlds."""

import tomllib
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

pytestmark = pytest.mark.os_organism_proof("cross.world_lock_parity.oracle")

REPO_ROOT = Path(__file__).resolve().parents[4]
ROOT_PROJECT = REPO_ROOT / "pyproject.toml"
ROOT_LOCK = REPO_ROOT / "uv.lock"
ASSESSMENT_PROJECT = REPO_ROOT / "os_organism" / "E3" / "assessment" / "pyproject.toml"
ASSESSMENT_LOCK = REPO_ROOT / "os_organism" / "E3" / "assessment" / "uv.lock"


def locked_versions(lock: dict) -> dict[str, str]:
    """name -> version for every registry/git package; the project itself excluded."""
    return {
        canonicalize_name(package["name"]): package["version"]
        for package in lock["package"]
        if not {"virtual", "editable"} & set(package.get("source", {}))
    }


def parity_divergence(root_lock: dict, world_lock: dict) -> dict[str, tuple[str, str]]:
    root, world = locked_versions(root_lock), locked_versions(world_lock)
    return {
        name: (root[name], world[name])
        for name in sorted(set(root) & set(world))
        if root[name] != world[name]
    }


def declared(project: dict) -> dict[str, tuple[frozenset[str], str, str | None]]:
    return {
        canonicalize_name(req.name): (
            frozenset(req.extras), str(req.specifier), str(req.marker) if req.marker else None,
        )
        for req in (Requirement(text) for text in project["project"]["dependencies"])
    }


def _load(path: Path) -> dict:
    return tomllib.loads(path.read_text(encoding="utf-8"))


class TestWorldLockParity:
    def test_shared_packages_resolve_to_one_version(self):
        divergent = parity_divergence(_load(ROOT_LOCK), _load(ASSESSMENT_LOCK))
        assert divergent == {}, (
            "root and Assessment locks resolve shared packages differently "
            "(root, assessment); re-lock the Assessment world against the root one: "
            f"{divergent}"
        )

    def test_the_parity_is_not_vacuous(self):
        shared = set(locked_versions(_load(ROOT_LOCK))) & set(
            locked_versions(_load(ASSESSMENT_LOCK))
        )
        # Measured 83 at BL-147 AP-1b; this guards the proof, not the count.
        assert len(shared) >= 40
        assert {"fastapi", "pydantic", "uvicorn", "pyyaml"} <= shared

    def test_root_runtime_dependencies_are_declared_verbatim_in_the_assessment_world(self):
        root, world = declared(_load(ROOT_PROJECT)), declared(_load(ASSESSMENT_PROJECT))
        mismatched = {
            name: (spec, world.get(name)) for name, spec in root.items()
            if world.get(name) != spec
        }
        assert mismatched == {}, (
            "every root runtime dependency must appear in the Assessment world with "
            f"identical extras, specifier and marker: {mismatched}"
        )

    @pytest.mark.tier_b
    def test_a_divergent_version_is_caught(self):
        """The red half: one moved version is a named divergence."""
        root, world = _load(ROOT_LOCK), _load(ASSESSMENT_LOCK)
        target = next(
            p for p in world["package"] if canonicalize_name(p["name"]) == "pydantic"
        )
        target["version"] = "0.0.0"
        assert "pydantic" in parity_divergence(root, world)

    @pytest.mark.tier_b
    def test_the_mx_edge_survives_the_guard_exemption(self, tmp_path):
        """BL-147 AP-X WO-X-B (MUST d). An Assessment-lock edit that moves a package
        the root also depends on no longer needs the Maintenance token, and this
        tripwire is what still turns it red. Moved in the lock's TEXT, on a copy,
        exactly as a re-lock would write it - not in the parsed dict."""
        import re

        root_deps = set(declared(_load(ROOT_PROJECT)))
        shared = sorted(root_deps & set(locked_versions(_load(ASSESSMENT_LOCK))))
        assert shared, "no root runtime dependency is locked in the Assessment world"
        name = shared[0]
        text = ASSESSMENT_LOCK.read_text(encoding="utf-8")
        pattern = re.compile(
            r'(\[\[package\]\]\nname = "' + re.escape(name) + r'"\nversion = ")([^"]+)(")',
            re.IGNORECASE,
        )
        moved, count = pattern.subn(r"\g<1>0.0.0.post999\g<3>", text)
        assert count == 1, f"{name} not found once in the Assessment lock"
        copy = tmp_path / "uv.lock"
        copy.write_text(moved, encoding="utf-8")

        assert parity_divergence(_load(ROOT_LOCK), _load(copy)) == {
            name: (locked_versions(_load(ROOT_LOCK))[name], "0.0.0.post999")
        }

    def test_the_root_world_no_longer_declares_assessment_packages(self):
        project = _load(ROOT_PROJECT)
        assert "assessment" not in project.get("dependency-groups", {})
        assert project["tool"]["uv"]["default-groups"] == ["dev"]
        assert "sources" not in project["tool"]["uv"]
        names = set(locked_versions(_load(ROOT_LOCK)))
        assert not {"inspect-ai", "inspect-evals", "openai"} & names
