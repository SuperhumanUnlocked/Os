"""EC.UI external consumer ledger: every product file that reads UI bytes is named.

A file outside `Gepetto/EC/ui/` that reads UI bytes -- a path literal, the UI
root variable, a spec file name -- consumes the UI without importing it, so no
import map sees it and no UI change would select its tests. This ledger is where
each such file is declared and judged. A new hit outside the ledger is red until
it is added here with a disposition and a reason.

Adopted from DevInfra's `test_ui_catalog.py::TestBoundaryProof` (BL-163 AP-5,
F163-11); the scan and the ledger are unchanged. The ledger's DevInfra-only
entries (catalog modules, harnesses, their tests) left with the move: they do
not live in this tree, so this scan can never find them.
"""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
UI_PREFIX = "Gepetto/EC/ui/"
UI_REFERENCE = r'GEPETTO_UI_ROOT|EC[/\\]ui|runtime-launch-renderer.js|runtime_specs.v0.json|/ "ui"'
DISPOSITIONS = {"WIRING", "ORACLE", "KEEP", "NOT_MATERIAL"}

# Terminal external ledger. No directory member or consumer-root trigger is added.
CONSUMERS = {
    "Gepetto/EC/router/tests/test_runtime_launch_contract.py": ("WIRING", "Reads current UI transport/status/markup sources; exact file retained beside runtime and behavior Node oracles."),
    "Gepetto/EC/caddy/Caddyfile": ("KEEP", "Opaque static file server, no UI semantic transformation; exact trigger of ec_ui.runtime (BL-160 F160-02) because the runtime Node suite reads its cache-revalidation header."),
    "Gepetto/EC/bootstrap/facts.py": ("KEEP", "Passes configured absolute UI root through Caddy environment; UI byte changes do not change bootstrap facts."),
    "Gepetto/config/env_registry.py": ("KEEP", "Declares absolute-only UI-root override; does not read UI files."),
    "Gepetto/config/models.py": ("KEEP", "Path field only, no UI content consumer."),
    "Gepetto/config/runtime.json": ("KEEP", "Names static UI root, no behavior dependency on its bytes."),
    "tools/check-gitattributes.py": ("KEEP", "Checks attribute policy on representative icon/logo names, explicitly independent of file existence/content."),
    **{path: ("NOT_MATERIAL", "Prose reference, not executable UI consumption.") for path in (
        "Gepetto/config/FACT_SHEET.md", "Gepetto/EC/caddy/README.md", "Gepetto/EC/bootstrap/FACT_SHEET.md")},
    **{path: ("NOT_MATERIAL", "Synthetic path/environment fixture; does not read owned UI bytes.") for path in (
        "Gepetto/EC/bootstrap/tests/support.py", "Gepetto/EC/bootstrap/tests/test_campaign.py",
        "Gepetto/EC/bootstrap/tests/test_facts.py", "Gepetto/EC/bootstrap/tests/test_preflight.py",
        "Gepetto/EC/router/tests/test_config_loader.py", "Gepetto/EC/router/tests/test_s2_registry.py",
        "Gepetto/EC/workerbee/tests/test_config_resolution.py", "Gepetto/M2/tests/test_service_config.py",
        "Gepetto/config/tests/test_contract.py", "Gepetto/config/tests/test_loader.py",
        )},
    "Gepetto/EC/registry/tests/test_migration_011.py": ("NOT_MATERIAL", "Reads M2 DTO source, not owned EC/UI files; ui path token is a different tree."),
    # BL-163 AP-5 WO-5-B. The generated import map names this ledger module by
    # path (its own, importer-less row); it is data about imports, not a reader.
    "Gepetto/E3/quality/catalog_consumers.json": ("NOT_MATERIAL", "Generated consumer map; names this test module's path as an import-map row, reads no UI bytes."),
    # BL-152 AP-4 (F152-09 #9-10), PL certification 2026-09-20. Neither file
    # reads a byte under `Gepetto/EC/ui/`. `test_client_deploy.py` matches on
    # `TESTS.parent / "dtos" / "ui"`, the Router's own DTO package; the ledger
    # scan's `/ "ui"` alternative cannot tell those two path expressions apart.
    # `test_deploy_state.py` matches on the literal `"ui_root": "EC/ui"` inside
    # a config-key fixture it asserts the Router does NOT consult.
    **{path: ("NOT_MATERIAL", "false-positive textual match in test fixture; no UI production dependency") for path in (
        "Gepetto/EC/router/tests/test_client_deploy.py",
        "Gepetto/EC/router/tests/test_deploy_state.py",
        )},
    # BL-157 AP-5 (WO-5-A). Both match on the prose token `EC/ui`: the
    # assessment sheet cites `EC/ui/js/panels/chat-view.js:582-583` as the
    # evidence for the chat dropdown's max_tokens default, and the M2 sheet
    # points the reader at the `EC/ui` FACT_SHEET. Neither reads UI bytes.
    **{path: ("NOT_MATERIAL", "Prose citation of UI source as evidence; documentation, not UI consumption.") for path in (
        "Gepetto/E3/assessment/FACT_SHEET.md",
        "Gepetto/M2/FACT_SHEET.md",
        )},
    # Amendment v0.3 proof registers. The root register names the EC.UI Node
    # suites as proof evidence; its validator checks that those suites exist and
    # declare test cases, and reads this ledger's proof row as data. A renamed
    # UI suite turns the validator red at its next run; no UI behaviour depends
    # on either file.
    "Gepetto/EC/contracts/proof_register_root.py": ("NOT_MATERIAL", "Names EC.UI Node test paths as proof evidence; reads no UI bytes."),
    "Gepetto/EC/contracts/tests/test_proof_registers.py": ("KEEP", "Resolves the proof registers' EC.UI test paths (existence, declared cases) and reads this ledger's proof row; no UI semantic dependency."),
}

# Product proof record (Amendment v0.3) for the property this ledger proves, in
# the shape `EC/contracts/proof_records.py` loads; read as data by the root
# proof-register validator.
PROOFS = (
    {"proof_id": "EC.ui.external_consumers",
     "property": "Every product file outside the UI tree that reads UI bytes is declared in this ledger with a "
                 "disposition and a reason.",
     "owner": "EC.UI", "world": "root", "proposed_roles": ("ORACLE",),
     "evidence_associations": ("Gepetto/EC/ui/tests/test_ui_external_consumer_ledger.py::test_external_consumer_ledger_is_terminal",)},
)


def ui_readers(root: Path = ROOT) -> set[str]:
    """Tracked and non-ignored files outside the UI tree that name UI bytes."""
    result = subprocess.run(
        ["git", "grep", "-l", "--untracked", "--exclude-standard", "-I", "-E", UI_REFERENCE,
         "--", "Gepetto", "tools"],
        cwd=root, text=True, capture_output=True, check=True,
    )
    return {path for path in result.stdout.splitlines() if not path.startswith(UI_PREFIX)}


def test_external_consumer_ledger_is_terminal():
    candidates = ui_readers()
    assert candidates <= CONSUMERS.keys(), sorted(candidates - CONSUMERS.keys())
    for path, (disposition, reason) in CONSUMERS.items():
        assert (ROOT / path).is_file() and reason, path
        assert disposition in DISPOSITIONS
