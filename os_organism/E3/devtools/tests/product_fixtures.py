"""Product test temp isolation, including fresh child interpreters.

Each test owns a sibling temp directory so fixtures inspecting tmp_path do not
see isolation scaffolding. Opting into real_temp_root preserves location oracles.
"""
from __future__ import annotations

import tempfile

import pytest

REAL_TEMP_ROOT = tempfile.gettempdir()
_TEMPDIR_VARIABLES = ("TMPDIR", "TEMP", "TMP")


@pytest.fixture
def real_temp_root() -> str:
    """Opt out when the absolute unredirected location is the protected property."""
    return REAL_TEMP_ROOT


@pytest.fixture(autouse=True)
def isolated_temp_root(request, tmp_path_factory, monkeypatch):
    """Keep parent and fresh-child temp derivations inside this test's own root."""
    if "real_temp_root" in request.fixturenames:
        return None
    root = tmp_path_factory.mktemp("systemp")
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    for variable in _TEMPDIR_VARIABLES:
        monkeypatch.setenv(variable, str(root))
    return root
