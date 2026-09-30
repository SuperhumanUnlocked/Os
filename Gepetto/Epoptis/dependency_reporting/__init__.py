"""Dependency observation reporting (BL-121 AP-4b).

Reports are append-only observations. Nothing in this package writes back into
``dependency_manifest.yaml``, and nothing in it decides that a dependency ought
to change: the manifest is input, the report is output, and the arrow never
reverses.
"""

from __future__ import annotations

MANIFEST_FILENAME = "dependency_manifest.yaml"
REPORTS_DIRNAME = "reports"
CACHE_DIRNAME = ".upstream_cache"

__all__ = ["MANIFEST_FILENAME", "REPORTS_DIRNAME", "CACHE_DIRNAME"]
