# MK Governance — External client anchor runbook

How an external MCP client (for example Claude Desktop or ChatGPT Desktop) is bound to its
governance client slot by a **process anchor**, and how to recover if the binding is wrong.
Client schema, CLI and `apply-topology` rules: `MK/governance/FACT_SHEET.md` (*Operator CLI*;
*Provisioning: `apply-topology`*). Production entries and the production operator shell:
`tools/release/README.md` (*Golden Path entries*).

## How the binding works

- Every client has bindings in `governance.db` (`client_bindings`). Binding kinds:
  `ip_allowlist` and `process_anchor` (`MK/governance/identity.py`, `BindingKind`).
- Internal clients are resolved by the request IP against their active `ip_allowlist` bindings.
  External clients are resolved by the client id they claim (`ACCESS_CLIENT_ID`) plus the anchor
  their MCP adapter process presents (`ACCESS_ADAPTER_ANCHOR`), compared for equality with the
  client's active `process_anchor` binding value (`EC/file_service/identity_resolver.py`).
- The anchor is an instance binding, not a secret or proof of authentication. It is still
  deployment-local: keep real anchor values in the machine-local topology file and the client's
  config, never in a tracked file.
- Reject order: `INVALID_CLIENT_ID_FORMAT` → `UNKNOWN_CLIENT` → `INACTIVE_CLIENT` →
  `KIND_MISMATCH` / `MISSING_BINDING` → `BINDING_MISMATCH`. Unresolved means deny.
- The resolver reads `governance.db` on every call without a cache, so an applied topology takes
  effect without a service restart. Only the MCP client must restart to pick up changed env.
- Internal clients (`internal_0` for the Workbench on loopback, `internal_2` for the worker on
  `<model-host-ip>`) are bound by `ip_allowlist` and are not touched by an anchor change. They
  stay usable while an external client is being fixed.

## Procedure

Run in the shell that owns the target store. Production: the production operator shell
(`tools/release/README.md`, *Golden Path entries*: `$GP` = `<ProdRoot>\current\.venv\Scripts\python.exe`,
`PYTHONPATH` = `<ProdRoot>\current`, `OS_ORGANISM_INSTANCE_DIR` = `<ProdRoot>\instance`, cwd outside
every worktree; `& $GP -m os_organism.persistence release-identity` must end `production=True`).
Dev lane: `<LaneRoot>\.venv\Scripts\python.exe` with cwd `<LaneRoot>`. `python` below stands for
that interpreter.

1. **Declare the binding** in the machine-local topology file (gitignored):
   productive `<ProdRoot>\instance\client_topology.local.json`, dev lane
   `<LaneRoot>\os_organism\MK\governance\config\client_topology.local.json`. The external client
   entry carries one binding `{"binding_kind": "process_anchor", "binding_value": "<anchor>",
   "status": "active"}`. File format: the tracked
   `MK/governance/config/client_topology.local.template.json`.
2. **Preview** (read-only): `python -m os_organism.MK.governance apply-topology --check`. If it
   reports `LOCAL_TOPOLOGY_TEMPLATE_ONLY`, the live file was not found (wrong instance dir): stop.
3. **Snapshot** the governance store as the restore point:
   `python -m os_organism.persistence snapshot --db governance`. It prints
   `governance: snapshot -> <path> (v<n>, restore-eligible)`; keep `<path>`. It refuses (exit 1)
   unless the store classifies OK.
4. **Apply**: `python -m os_organism.MK.governance apply-topology`. It replaces the bindings of
   each declared client, then applies `authz_manifest.json`; operator grants of occupied slots are
   kept (do not pass `--reset-grants`, which overwrites them).
5. **Configure the MCP client.** In the client's `os-access` server entry set
   `ACCESS_CLIENT_ID` to the slot id (for Claude Desktop `external_1`) and
   `ACCESS_ADAPTER_ANCHOR` to the same `<anchor>`. Reference block and the location of the file
   Claude Desktop actually reads: `EC/file_service/config/claude_desktop_mcp.json.template`
   (production command `<ProdRoot>\os.cmd` with the single argument `mcp`; a dev lane binds
   `<LaneRoot>\bin\os-mcp.cmd` without arguments). The command is an absolute path, never
   relative and never a bare name resolved through `PATH`: the release writer fence can clear a
   running adapter only by the root its command line (or its nearest ancestor's) names, so a
   root-less adapter blocks every release write (`EC/file_service/FACT_SHEET.md` §1).
6. **Restart the MCP client** and run one file-read tool from it.

## Recovery

1. Use the Workbench (`internal_0`) to inspect; it is not affected.
2. Compare the client's `ACCESS_ADAPTER_ANCHOR` with the `process_anchor` value in the topology
   file last applied (the store holds the bindings `apply-topology` wrote); they must be
   identical. `python -m os_organism.MK.governance client show <slot>` confirms that the slot
   named by `ACCESS_CLIENT_ID` exists, is `active` and has `client_kind: external`.
3. A wrong store value: correct the topology file and repeat step 4 (`apply-topology` replaces
   bindings, so a rerun is idempotent). A wrong client value: fix the client config and restart it.
4. Last resort, back to the step-3 snapshot (close the MCP client first: its adapter writes
   `access.db` and is not ended by `os stop`):
   `python -m os_organism.persistence restore --db governance --snapshot <path>`
   (`--dry-run` validates without writing). On production it is refused while a release holds
   `<ProdRoot>\release.lock` (`RECOVERY_UNDER_RELEASE_LOCK`).
