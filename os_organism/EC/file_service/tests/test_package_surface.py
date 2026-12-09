"""The S1 package surface, asserted where its consumers meet it.

`m2.package_surface` is the precedent: a partition proof needs every tracked
path under the prefix claimed, and a package marker or a re-export module is a
path nothing else would claim. What these files promise is small, so the proof
is small -- but it is a proof of that promise, not merely of existence.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.os_organism_proof("s1.package_surface.oracle")

S1_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = S1_ROOT.parents[2]


class TestPublicImports:
    @pytest.mark.tier_b
    def test_ui_dtos_are_re_exported_exactly(self):
        """`dtos.ui.__all__` is the published UI contract: exactly these four,
        each the very class its defining module holds, not a copy."""
        from os_organism.EC.file_service.dtos import ui
        from os_organism.EC.file_service.dtos.ui import governance, sessions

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
        saying is the stable production address -- the ProdRoot forwarder with
        the `mcp` verb and nothing else (BL-162 OD6; BL-085 kept the binding
        free of interpreter, module spec and PYTHONPATH) -- and the forwarder
        template and the release entry it calls must exist. Since BL-205 that
        is the M1 forwarder `os.cmd` and the release-level `bin/os-mcp.cmd`."""
        template = json.loads(
            (S1_ROOT / "config" / "claude_desktop_mcp.json.template").read_text(encoding="utf-8")
        )
        server = template["mcpServers"]["gepetto-access"]
        assert server["command"].endswith("\\os.cmd")
        assert server["args"] == ["mcp"]
        assert set(server) == {"command", "args", "env"}
        assert set(server["env"]) == {"ACCESS_CLIENT_ID", "ACCESS_ADAPTER_ANCHOR"}
        assert (REPO_ROOT / "tools" / "release" / "os.cmd").is_file()
        assert (REPO_ROOT / "bin" / "os-mcp.cmd").is_file()
