"""EC.UI external consumer ledger: every product file that reads UI bytes is named.

A file outside `os_organism/EC/ui/` that reads UI bytes -- a path literal, the UI
root variable, a spec file name -- consumes the UI without importing it, so no
import map sees it and no UI change would select its tests. This ledger is where
each such file is declared and judged. A new hit outside the ledger is red until
it is added here with a disposition and a reason; a row the scan no longer finds
is red until it is removed (the check is two-way).

Adopted from DevInfra's `test_ui_catalog.py::TestBoundaryProof` (BL-163 AP-5,
F163-11); the scan and the ledger are unchanged. The ledger's DevInfra-only
entries (catalog modules, harnesses, their tests) left with the move: they do
not live in this tree, so this scan can never find them.
"""

import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.os_organism_proof("ec_ui.ledger.wiring")

ROOT = Path(__file__).resolve().parents[4]
UI_PREFIX = "os_organism/EC/ui/"
# BL-185 AP-4c-2: the served entry and the served Runtime view are named too.
# AP-9a: the retired renderer left the scan with its file; its served
# equivalent, runtime-view.js, was already named (candidate set unchanged, 25).
# Both layouts' names of the UI-root variable: a v1 (Gepetto) release reads
# GEPETTO_UI_ROOT, and a file naming it consumes the UI root (BL-205).
UI_REFERENCE = (r'(OS_ORGANISM|GEPETTO)_UI_ROOT|EC[/\\]ui|runtime-view.js|app/entry.js'
                r'|runtime_specs.v0.json|/ "ui"')
DISPOSITIONS = {"WIRING", "ORACLE", "KEEP", "NOT_MATERIAL"}

# Terminal external ledger. No directory member or consumer-root trigger is added.
CONSUMERS = {
    "os_organism/EC/router/tests/test_runtime_launch_contract.py": ("WIRING", "Reads 11 served UI files as text (BL-185 AP-9b-2 audit): index.html, config/runtime_specs.v0.json, css/runtime-launch.css, css/chat.css, js/app/factories.js, js/views/runtime/runtime-view.js, js/views/chat/chat-view.js, js/services/{runtime-status-store,runtime-client,heavy-client}.js, js/panels/runtime-control-gating.js; exact file retained beside runtime and behavior Node oracles."),
    "os_organism/EC/caddy/Caddyfile": ("KEEP", "Opaque static file server, no UI semantic transformation; exact trigger of ec_ui.runtime (BL-160 F160-02) because the runtime Node suite reads its cache-revalidation header."),
    "os_organism/EC/bootstrap/facts.py": ("KEEP", "Passes configured absolute UI root through Caddy environment; UI byte changes do not change bootstrap facts."),
    "os_organism/config/env_registry.py": ("KEEP", "Declares absolute-only UI-root override; does not read UI files."),
    "os_organism/config/runtime.json": ("KEEP", "Names static UI root, no behavior dependency on its bytes."),
    "tools/check-gitattributes.py": ("KEEP", "Checks attribute policy on representative icon/logo names, explicitly independent of file existence/content."),
    **{path: ("NOT_MATERIAL", "Prose reference, not executable UI consumption.") for path in (
        "os_organism/config/FACT_SHEET.md", "os_organism/EC/caddy/README.md", "os_organism/EC/bootstrap/FACT_SHEET.md")},
    **{path: ("NOT_MATERIAL", "Synthetic path/environment fixture; does not read owned UI bytes.") for path in (
        "os_organism/EC/bootstrap/tests/support.py", "os_organism/EC/bootstrap/tests/test_campaign.py",
        "os_organism/EC/bootstrap/tests/test_facts.py", "os_organism/EC/bootstrap/tests/test_preflight.py",
        "os_organism/EC/router/tests/test_config_loader.py", "os_organism/EC/router/tests/test_s2_registry.py",
        "os_organism/EC/workerbee/tests/test_config_resolution.py", "os_organism/M2/tests/test_service_config.py",
        "os_organism/config/tests/test_contract.py", "os_organism/config/tests/test_loader.py",
        )},
    "os_organism/EC/registry/tests/test_migration_011.py": ("NOT_MATERIAL", "Reads M2 DTO source, not owned EC/UI files; ui path token is a different tree."),
    # BL-163 AP-5 WO-5-B. The generated import map names this ledger module by
    # path (its own, importer-less row); it is data about imports, not a reader.
    "os_organism/E3/quality/catalog_consumers.json": ("NOT_MATERIAL", "Generated consumer map; names this test module's path as an import-map row, reads no UI bytes."),
    # BL-152 AP-4 (F152-09 #9-10), PL certification 2026-09-20. Neither file
    # reads a byte under `os_organism/EC/ui/`. `test_client_deploy.py` matches on
    # `TESTS.parent / "dtos" / "ui"`, the Router's own DTO package; the ledger
    # scan's `/ "ui"` alternative cannot tell those two path expressions apart.
    # `test_deploy_state.py` matches on the literal `"ui_root": "EC/ui"` inside
    # a config-key fixture it asserts the Router does NOT consult.
    **{path: ("NOT_MATERIAL", "false-positive textual match in test fixture; no UI production dependency") for path in (
        "os_organism/EC/router/tests/test_client_deploy.py",
        "os_organism/EC/router/tests/test_deploy_state.py",
        )},
    # BL-157 AP-5 (WO-5-A). Both match on the prose token `EC/ui`: the
    # assessment sheet cites `EC/ui/js/panels/chat-view.js:582-583` as the
    # evidence for the chat dropdown's max_tokens default, and the M2 sheet
    # points the reader at the `EC/ui` FACT_SHEET. Neither reads UI bytes.
    **{path: ("NOT_MATERIAL", "Prose citation of UI source as evidence; documentation, not UI consumption.") for path in (
        "os_organism/E3/assessment/FACT_SHEET.md",
        "os_organism/M2/FACT_SHEET.md",
        )},
}


def ui_readers(root: Path = ROOT) -> set[str]:
    """Tracked and non-ignored files outside the UI tree that name UI bytes."""
    try:
        result = subprocess.run(
            ["git", "grep", "-l", "--untracked", "--exclude-standard", "-I", "-E", UI_REFERENCE,
             "--", "os_organism", "tools"],
            cwd=root, text=True, capture_output=True, check=True,
        )
    except subprocess.CalledProcessError as error:
        # Preserve the original failure and its decisive diagnostic, not the
        # unrelated environment or captured matching file list.
        error.add_note(f"git grep stderr:\n{error.stderr}")
        raise
    return {path for path in result.stdout.splitlines() if not path.startswith(UI_PREFIX)}


def test_external_consumer_ledger_is_terminal():
    candidates = ui_readers()
    assert candidates <= CONSUMERS.keys(), sorted(candidates - CONSUMERS.keys())
    # Two-way (F185-36, BL-185 X-1): a row the scan no longer finds is stale,
    # so the ledger names exactly the files that read UI bytes, no more.
    stale = CONSUMERS.keys() - candidates
    assert not stale, sorted(stale)
    for path, (disposition, reason) in CONSUMERS.items():
        assert (ROOT / path).is_file() and reason, path
        assert disposition in DISPOSITIONS
