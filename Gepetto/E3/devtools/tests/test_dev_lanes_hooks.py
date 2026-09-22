# ---
# Header_Standard: "V1.4"
# Title: "Dev-Lanes Hook Checkout Matrix"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.DevTools.Tests.DevLanesHooks"
# FilePath: "Gepetto/E3/devtools/tests/test_dev_lanes_hooks.py"
# Layer: "Test"
# Owner: "Mirko Kubin"
# Status: "Active"
# Summary: >
#   Checkout-bytes contract for repository hooks, driven through the shared Lanes harness.
# DocID: "devtools-tests-dev-lanes-hooks-001"
# Visibility: "Visible"
# ---

"""Hook checkout-bytes matrix against disposable git repositories."""

import shutil
import subprocess

import pytest

from Gepetto.E3.devtools.tests.dev_lanes_harness import (
    _HOOKS,
    _PWSH,
    _TOOL,
    EXIT_OK,
    _posix_sh,
    _posix_sh_env,
)

pytestmark = [
    pytest.mark.process,
    pytest.mark.skipif(_PWSH is None, reason="PowerShell 7 (pwsh) not available"),
    pytest.mark.skipif(shutil.which("git") is None, reason="git not available"),
    pytest.mark.skipif(not _TOOL.is_file(), reason="tools/dev-lanes.ps1 missing"),
]


class TestHookCheckoutContract:
    @pytest.mark.parametrize("hook_name", _HOOKS)
    def test_fresh_autocrlf_clone_keeps_posix_hook_bytes(self, lanes, hook_name):
        checkout, cloned = lanes.fresh_autocrlf_checkout()
        assert "LF will be replaced by CRLF" not in cloned.stderr
        hook = checkout / ".githooks" / hook_name
        payload = hook.read_bytes()
        assert b"\r\n" not in payload
        assert payload.splitlines(keepends=True)[0] == b"#!/bin/sh\n"

        shell = _posix_sh()
        assert shell is not None, "Git POSIX sh is required for hook smoke"
        syntax = subprocess.run(
            [shell, "-n", str(hook)], cwd=checkout, env=_posix_sh_env(),
            capture_output=True, text=True,
        )
        assert syntax.returncode == EXIT_OK, syntax.stdout + syntax.stderr
