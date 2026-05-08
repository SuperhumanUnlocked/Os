-- ============================================================
-- S0 Registry: BL-051 AP-2 — Runtime UI-Values + Lifecycle Columns
-- ============================================================
-- Phase 1 additive migration. Adds seven NULL-tolerant columns to
-- runtime_instances and canonicalises the runtime_status value set
-- to uppercase {OFF, LOADING, RUNNING, ERROR}.
--
-- Background:
--   BL-051 splits the governance/runtime data model into two clean
--   ownership domains: MK Governance (clients) owns Trust + Boundary
--   state, EC Registry (runtime_instances) owns Profile-Definition
--   and Runtime-Lifecycle per profile. AP-1 added per-Client
--   workspace_root in governance.db. AP-2 (this migration) adds the
--   per-Profile UI-value and lifecycle-timestamp columns in
--   registry.db, plus canonicalises the runtime_status value set.
--
--   Concept v0.8.4 reference: workspace/BL-051_Governance_Workspace
--   _and_Run_Developmentconcept.md, §AP-2 + §2.2 + §2.5.
--
-- New columns on runtime_instances (all NULL, NULL-tolerant):
--   * kv_cache_budget_ui_value   REAL  -- UI-chosen value, ≤ kv_cache_budget_ui_max
--   * kv_cache_budget_ui_min     REAL  -- UI slider lower bound
--   * kv_cache_dtype_ui_value    TEXT  -- UI-chosen value, ∈ kv_cache_dtype_allowed JSON
--   * max_context_ui_value       INTEGER  -- UI-chosen value, ≤ context_ui_max
--   * max_context_ui_min         INTEGER  -- UI slider lower bound
--   * worker_context_ui_value    INTEGER  -- UI-chosen value, ≤ worker_context_limit (cap)
--   * runtime_status_since       TEXT  -- ISO timestamp of last lifecycle transition
--
--   REAL types for kv_cache_budget_* are deliberate: matches the
--   existing kv_cache_budget_max_technical REAL and
--   kv_cache_budget_ui_max REAL columns. Concept wording said
--   "INTEGER"; live schema check 2026-05-03 confirmed REAL.
--
--   worker_context_limit (existing) remains the authoritative cap.
--   worker_context_ui_value is the UI-chosen value bounded by it.
--
-- Canonical runtime_status mapping:
--   The runtime_status column already exists (TEXT, default 'idle').
--   This migration extends its value set to the canonical lifecycle
--   set {OFF, LOADING, RUNNING, ERROR} and migrates existing data:
--
--     idle    → OFF
--     loading → LOADING
--     NULL    → OFF
--
--   No ALTER COLUMN is needed (TEXT stays TEXT). Pre-migration data
--   verified live 2026-05-03:
--     idle:    21 rows
--     loading:  1 row
--     other:    0 rows
--   Post-migration expectation:
--     OFF:     21 rows
--     LOADING:  1 row
--     RUNNING:  0 rows
--     ERROR:    0 rows
--     (lowercase): 0 rows
--
--   AFTER THIS MIGRATION the runtime_status value set is CLOSED to
--   {OFF, LOADING, RUNNING, ERROR}. Lowercase values are forbidden;
--   tests in Gepetto/EC/registry/tests/test_migration_007.py enforce
--   this. The dataclass default in Gepetto/EC/registry/models.py is
--   updated to "OFF" in the same AP-2 commit.
--
-- Migration runner contract:
--   The Gepetto persistence MigrationRunner owns transactions and
--   FK pragmas. This file therefore contains plain DDL/DML only --
--   no BEGIN/COMMIT/ROLLBACK, no PRAGMA foreign_keys. See
--   Gepetto/persistence/runner.py docstring "Migration format
--   restrictions".
--
-- Pre-conditions verified on live DB 2026-05-03:
--   * runtime_instances row count:    22
--   * runtime_status distribution:    [('idle', 21), ('loading', 1)]
--   * Migration slot 007:             free
--   * None of the seven new columns exist on runtime_instances
--
-- Concept reference: workspace/BL-051_Governance_Workspace_and_Run_Developmentconcept.md §AP-2
-- ============================================================

ALTER TABLE runtime_instances ADD COLUMN kv_cache_budget_ui_value REAL;
ALTER TABLE runtime_instances ADD COLUMN kv_cache_budget_ui_min   REAL;
ALTER TABLE runtime_instances ADD COLUMN kv_cache_dtype_ui_value  TEXT;
ALTER TABLE runtime_instances ADD COLUMN max_context_ui_value     INTEGER;
ALTER TABLE runtime_instances ADD COLUMN max_context_ui_min       INTEGER;
ALTER TABLE runtime_instances ADD COLUMN worker_context_ui_value  INTEGER;
ALTER TABLE runtime_instances ADD COLUMN runtime_status_since     TEXT;

UPDATE runtime_instances
   SET runtime_status = 'OFF'
 WHERE runtime_status = 'idle' OR runtime_status IS NULL;

UPDATE runtime_instances
   SET runtime_status = 'LOADING'
 WHERE runtime_status = 'loading';
