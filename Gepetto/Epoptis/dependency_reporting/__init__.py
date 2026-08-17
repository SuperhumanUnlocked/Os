# ---
# Header_Standard: "V1.4"
# Title: "Dependency Reporting Package"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.Epoptis.DependencyReporting"
# FilePath: "Gepetto/Epoptis/dependency_reporting/__init__.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Package root for the BL-121 dependency reporter: manifest loader, typed probes, upstream adapters and the two rendered views."
# DocID: "0cc3de194f6fc89d0b787db41cdf9dd0"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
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
