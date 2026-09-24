# ---
# Header_Standard: "V1.4"
# Title: "S1 Package Surface Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests.PackageSurface"
# FilePath: "Gepetto/EC/file_service/tests/test_package_surface.py"
# Layer: "Test"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Oracle of `s1.package_surface` (BL-147 AP-2): the S1 surfaces that carry no
#   behaviour of their own -- package markers, the UI DTO re-exports, the
#   access-service fact sheet and the MCP client config template -- still
#   resolve to what their callers and readers depend on.
# Version: "0.1.0"
# DocID: "test-bl147-ap2-s1-package-surface-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pytest"
# ---

"""The S1 package surface, asserted where its consumers meet it.

`m2.package_surface` is the precedent: a partition proof needs every tracked
path under the prefix claimed, and a package marker or a re-export module is a
path nothing else would claim. What these files promise is small, so the proof
is small -- but it is a proof of that promise, not merely of existence.
"""

from __future__ import annotations

import importlib
import json
from pathlib import Path

import pytest

S1_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = S1_ROOT.parents[2]

PACKAGES = (
    "Gepetto.EC.file_service",
    "Gepetto.EC.file_service.adapters",
    "Gepetto.EC.file_service.contracts",
    "Gepetto.EC.file_service.dtos",
    "Gepetto.EC.file_service.dtos.ui",
    "Gepetto.EC.file_service.tests",
)


class TestPublicImports:
    @pytest.mark.parametrize("name", PACKAGES)
    def test_every_s1_package_marker_imports_as_a_package(self, name):
        module = importlib.import_module(name)
        assert hasattr(module, "__path__"), f"{name} is not a package"

    def test_ui_dtos_are_re_exported_exactly(self):
        """`dtos.ui.__all__` is the published UI contract: exactly these four,
        each the very class its defining module holds, not a copy."""
        from Gepetto.EC.file_service.dtos import ui
        from Gepetto.EC.file_service.dtos.ui import governance, sessions

        assert set(ui.__all__) == {
            "ActiveSessionDTO",
            "GovernanceClientDTO",
            "PendingRequestDTO",
            "WorkspaceRootChangePreviewDTO",
        }
        assert ui.GovernanceClientDTO is governance.GovernanceClientDTO
        assert ui.WorkspaceRootChangePreviewDTO is governance.WorkspaceRootChangePreviewDTO
        assert ui.ActiveSessionDTO is sessions.ActiveSessionDTO
        assert ui.PendingRequestDTO is sessions.PendingRequestDTO


class TestDeclaredDocuments:
    def test_the_mcp_client_template_binds_the_stable_wrapper(self):
        """The template is copied into Claude Desktop by hand; what it must keep
        saying is the BL-085 binding -- the wrapper address and nothing else --
        and that wrapper must exist."""
        template = json.loads(
            (S1_ROOT / "config" / "claude_desktop_mcp.json.template").read_text(encoding="utf-8")
        )
        server = template["mcpServers"]["gepetto-access"]
        assert server["command"].endswith("\\Gepetto\\bin\\gepetto-mcp.cmd")
        assert set(server) == {"command", "env"}
        assert set(server["env"]) == {"ACCESS_CLIENT_ID", "ACCESS_ADAPTER_ANCHOR"}
        assert (REPO_ROOT / "Gepetto" / "bin" / "gepetto-mcp.cmd").is_file()

    def test_the_fact_sheet_names_its_component(self):
        text = (S1_ROOT / "access-service-factsheet.md").read_text(encoding="utf-8")
        assert text.startswith("# Access Service - Fact Sheet")
        assert "**Component:** Gepetto.EC.FileService" in text
