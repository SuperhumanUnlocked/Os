"""Architecture guard for the retired Worker launch shadow source.

Tests marked `tier_b` protect shape/format only; the marker is inert until the gates declare it (then they run at integration only).
"""

from pathlib import Path

import pytest

pytestmark = pytest.mark.tier_b

WORKER = Path(__file__).resolve().parents[1]


def test_execution_profile_source_is_absent():
    assert not (WORKER / "execution_profiles.py").exists()
    assert not (WORKER / "profiles" / "execution_profiles.yaml").exists()


def test_productive_worker_has_no_execution_profile_or_static_launch_flag():
    matches = []
    for path in WORKER.rglob("*.py"):
        if "tests" in path.parts or "__pycache__" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        if "execution_profiles" in text or "--max-model-len" in text:
            matches.append(path.relative_to(WORKER).as_posix())
    assert matches == []


def test_context_budget_has_one_productive_resolver():
    definitions = []
    for path in WORKER.rglob("*.py"):
        if "tests" in path.parts or "__pycache__" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        if "def resolve_context_budget(" in text:
            definitions.append(path.relative_to(WORKER).as_posix())
    assert definitions == ["result_envelope.py"]
