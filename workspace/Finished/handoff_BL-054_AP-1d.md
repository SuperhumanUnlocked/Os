# Handoff — BL-054 (Phase-1 net + AP-4 done; before merge / AP-5+)

## State
- Branch `feature/bl-054`, AP-4 pushed (6d2a0cb). Test baseline **2203 green**.
- Commit gate = full suite green. Mirko commits himself: Claude delivers ready
  `git add` + `git commit --no-verify -m "type(scope): ..."` (single line) + `git push`.
- Full suite:
  `.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests -v --basetemp=C:\Temp\pytest-gepetto`
- Module runs need `$env:PYTHONPATH = "D:\Lab"`. All D:\Lab file ops via `gepetto-access`.

## Done — Phase-1 minimal net (L0 + AP-1a..c)
- **L0** — `persistence/identity.py`: `_sys_metadata` stamp, `stamp_identity` /
  `verify_identity` (OK/UNSTAMPED/DIVERGENT, refuse-overwrite). `DbSpec` got
  `db_role`+`schema_owner`. CLI `stamp`; `status` verifies (only DIVERGENT fails);
  `adopt` post-stamps.
- **AP-1a** — `persistence/resilience_policy.py`: typed loader + hardcoded fail-closed
  fallback, `PolicyLoadResult(source/faults)`, same validation path for file+fallback.
  `MK/policies/resilience_policy.yaml` (severity_gradient, circuit_breaker,
  classification_vocabulary). CLI `resilience-policy-check` (exit 0 file / 3 fallback;
  2=argparse, 1=bug).
- **AP-1b** — `persistence/classification.py`: manifest contract + parser + enforcement
  engine. **Vocabulary-agnostic** — class names are strings validated against the MK
  policy vocab (no TableClass/ColumnClass enums). Structured `ClassificationFault` codes;
  order identity→vocabulary→coverage→staleness. Framework tables excluded narrowly
  (`sqlite_*`/`_schema_version`/`_sys_metadata`).
- **AP-1c** — `persistence/baseline.py`: read-only, manifest-validated `export_baseline`
  (self-protecting: runs full enforcement first; emits only requested classes of
  durable-curated tables). `load_manifest` in classification.py.
  `EC/registry/classification_manifest.yaml` (55 cols: 44 seedable-public / 6 seedable-local /
  5 runtime-never-seed / 0 secret). `DbSpec` got `manifest_path`+`baseline_path`. CLI
  `export-baseline --db registry`. Generated `EC/registry/seeds/registry_baseline.json`
  (git-tracked, 16 rows, public-only).

## Live-DB state (operational; *.db gitignored)
- `registry.db`: legacy `_schema_meta` DROPPED (adopted-DB residue; migration 002 never ran
  on it; confirmed dead repo-wide). Stamped role=registry owner=EC. Backup at
  `EC/registry/data/registry.db.bak-pre-schemameta-drop`.
- Live registry schema = **only** `runtime_instances` (55 cols), all `cli_flags = {}`.

## Side fix (own commit, pre-AP-1c)
`_instance_to_dict` + `InstanceWriteModel` (tooling.py) were missing 7 migration-007 cols
(`max_context_ui_value/min`, `kv_cache_budget_ui_value/min`, `kv_cache_dtype_ui_value`,
`worker_context_ui_value`, `runtime_status_since`) → backup recovery gap. Fixed symmetrically
(both surfaces). Store was never drifted (`_INSTANCE_COLUMNS` has all 55). Guard tests in
`EC/registry/tests/test_instance_serialization.py` (completeness vs SSOT + per-column value
fidelity). models.py column-count comments corrected to 55.

## Done: AP-1d — baseline import / restore (DONE, pushed)
- New `import-baseline` command in `EC/registry/cli.py` (EC-side; persistence stays read-only).
- Pre-restore guards (all before any write): (1) envelope/format counter-check
  (`_check_baseline_envelope`: db_role==registry, schema_owner==EC, only `runtime_instances`,
  only seedable-public cols via the manifest); (2) live L0 identity (`verify_identity`);
  (3) schema present + exact `schema_version` match (refuse "migrate up first" if no
  `_schema_version`; hard refuse on mismatch, no `--force`).
- `last_updated`/`registered_at` synthesized with one UTC value per run (required dataclass
  fields, runtime-never-seed, absent from the baseline). Restore via
  `tooling.import_instances(clear_first=True)` behind a fail-closed `_auto_export` pre-backup.
- Tests: `EC/registry/tests/test_import_baseline.py` (3 roundtrip + 8 guards). autouse fixture
  monkeypatches `tooling._BACKUP_DIR` → tmp (else _auto_export pollutes real data/backups).
- Deliberate deviation from a Gemini suggestion: empty-DB version gate validates against the
  **live** `_schema_version` (refuse "migrate first" if absent), NOT a code-expected target —
  a seed restores into an existing migrated schema, it does not bootstrap one.

## Done: AP-3 — pre-migration snapshot (DONE, pushed)
- **NEW** `persistence/snapshot.py`: `snapshot_database(db_path, dest_dir, *, tag,
  schema_version, keep=10) -> Path | None`. Binary `VACUUM INTO` full-state copy, verified
  (`PRAGMA integrity_check`), name-based retention (keep-last-N; embedded UTC ts, NOT mtime).
  Missing/0-byte DB → `None`; non-SQLite non-empty file or failed VACUUM/integrity →
  `SnapshotError` (fail-closed).
- Wiring (Gemini's variant over ChatGPT's wrapper): `MigrationRunner` got an optional
  `pre_migration_hook: Callable[[], None]` fired **inside** `migrate_up` after the
  pending/dry_run guard, before the apply loop → in-engine, unbypassable. `cmd_migrate_up`
  injects a closure that snapshots `spec.db_path` to `<db>.parent/snapshots/` and prints the
  path; `SnapshotError` → exit 1, no migration. Snapshots gitignored via global `*.db`.
- Tests: `persistence/tests/test_snapshot.py` (12: primitive, runner hook fire/skip/fail-closed,
  CLI fresh-vs-existing + dry-run).

## Phase-1 minimal net = COMPLETE (L0 + AP-1a/b/c/d + AP-3)
Identity, policy, classification, curated public seed roundtrip, binary pre-migration snapshot —
all live-verified. AP-2 was folded (no separate AP). 

## Done: AP-4 — governance baseline export (DONE, pushed)
- **NEW** `MK/governance/classification_manifest.yaml`: governance.db `clients` (single domain
  table, migrated 001-005, 18 cols). Partition **14 seedable-public** (config + permission matrix)
  / **1 seedable-local** (`workspace_root`, per-client machine path) / **3 runtime-never-seed**
  (`created_at`/`updated_at`/`updated_by` audit triple) / 0 secret.
- governance `DbSpec` got `manifest_path` + `baseline_path` (→ `MK/governance/seeds/governance_baseline.json`).
  Reuses AP-1c export path; no new infra. Generated baseline = 7 slot rows, committed.
- Test `MK/governance/tests/test_baseline_export.py` (4): the key one runs export against a real
  migrate+seed DB (`make_test_governance_db`) → a passing export proves the manifest matches the
  live schema. Export-only (no governance import).
- Classification lesson (now memory #26): `workspace_root` + `updated_by` were first called public
  on a secrets axis; corrected — the real axis is portability/machine-specificity and
  stale-mutable-audit. Don't soften a correct classification because the consequence is dormant.

## Next — decision pending (unchanged)
1. **Close the Sammel-Branch**: consolidated live-smoke on all 3 DBs (stamp + export-baseline
   [registry+governance] + import-baseline + a real migrate-with-snapshot), then one `--no-ff`
   merge to main.
2. **Keep building in-branch**:
   - **AP-5** — startup integrity check that wires the resilience policy at boot; per-`failure_class`
     handling (also the BL-026 ~4-min out-of-boundary read-burn fix lands here per memory).
   - **AP-6** — recovery decision tree: snapshot-first → seed-fallback orchestration (consumes
     snapshot.py + import-baseline). The two restore halves get an orchestrator here.
   - (access.db has no manifest/baseline — only registry+governance are seedable per concept §1.)

## Concept doc
`workspace/BL-054_Database_Resilience_and_Reconst.md` — amended v0.5→v0.6 (§1 scope: identity
covers all 3 managed DBs, seed/snapshot stays 2 for v1; §9 file list updated through AP-3).
Triangle (ChatGPT/Gemini) approved: vocabulary-only-in-MK-policy, dedicated CLI commands,
AP split (export AP-1c / import AP-1d), AP-3 hook-injection wiring. Mirko relays Claude chat
responses directly to Triangle.
