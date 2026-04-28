-- ============================================================
-- S0 Registry: BL-046 Slice 2 Compact Cleanup (v5)
-- ============================================================
-- Phase 5 cleanup migration. Three structural changes:
--
--   1. DROP column `agent_spec`. The column held the legacy
--      Agent Spec JSON blob which was unpacked into structured
--      columns by pump_agent_spec.py in Phase 1.3. The structured
--      columns (context_*, kv_cache_*) are now the source of
--      truth; the JSON blob is obsolete.
--
--   2. ENFORCE `client_id NOT NULL`. The column was added
--      nullable by Migration 003 and backfilled by
--      pump_client_id.py in Phase 1.1 to all 22 rows
--      (`internal_2`). Charter §3.2 requires every profile to
--      bind to a client slot; NULL is no longer a valid state.
--
--   3. REMOVE FK `model_id REFERENCES models(model_id)`. The
--      `models` table is dropped in Migration 006 because the
--      sedcard fields were denormalized into `runtime_instances`
--      by Migration 003 and pump_sedcard.py.
--
--      `model_id` itself REMAINS as a denormalized model handle
--      (TEXT NOT NULL, no FK). It is the identity axis "which
--      model is this profile?" used by Worker-Routing
--      (`list_instances_for_model`) and UI grouping. Charter
--      §3.2 lists it explicitly as part of the identity tuple
--      (Model x Runtime x Device x Config-Variant).
--
-- Migration runner contract:
--   The Gepetto persistence MigrationRunner owns transactions
--   and FK pragmas. This file therefore contains plain DDL/DML
--   only -- no BEGIN/COMMIT/ROLLBACK, no PRAGMA foreign_keys.
--   See Gepetto/persistence/runner.py docstring "Migration
--   format restrictions".
--
-- SQLite cannot DROP a column or remove a FK in a single
-- ALTER TABLE statement. The standard table-rebuild pattern
-- (CREATE new, INSERT-SELECT, DROP old, RENAME, recreate
-- indices) is used.
--
-- Index recreation:
--   All 5 indices on the old table are recreated on the new
--   table verbatim:
--     idx_ri_model_id, idx_ri_device, idx_ri_runtime,
--     idx_ri_client_id, idx_ri_worker_capable.
--
-- Column count:
--   runtime_instances before 005: 49 columns
--   runtime_instances after  005: 48 columns (agent_spec dropped)
--
-- Pre-conditions verified on live DB 2026-04-28:
--   * client_id IS NULL count: 0/22 (all rows backfilled)
--   * worker_status invalid:   0
--   * created_via invalid:     0
--   * created_at IS NULL:      22/22 -> column stays nullable
--   * inbound FK references:   none
--
-- Concept reference: workspace/BL-046_Slice_2_Compact_Concept.md Section 5 Phase 5
-- ============================================================

-- ------------------------------------------------------------
-- Step 1: Create new table -- 48 columns, no agent_spec,
--         no FK to models, client_id NOT NULL.
-- ------------------------------------------------------------
CREATE TABLE runtime_instances_new (
    runtime_profile_id              TEXT PRIMARY KEY,
    model_id                        TEXT NOT NULL,
    runtime                         TEXT NOT NULL,
    device                          TEXT NOT NULL,
    container_image                 TEXT,
    container_name                  TEXT,
    runtime_version                 TEXT,
    endpoint                        TEXT,
    health_url                      TEXT,
    port                            INTEGER,
    start_script                    TEXT,
    stop_script                     TEXT,
    max_seq_len                     INTEGER,
    capabilities                    TEXT DEFAULT '{}',
    warmup_prompt                   TEXT DEFAULT 'Hi',
    warmup_max_tokens               INTEGER DEFAULT 8,
    warmup_timeout_sec              INTEGER DEFAULT 30,
    runtime_status                  TEXT DEFAULT 'idle',
    last_updated                    TEXT NOT NULL,
    registered_at                   TEXT NOT NULL,

    client_id                       TEXT NOT NULL,
    worker_capable                  BOOLEAN DEFAULT 0,
    fc_parser                       TEXT,

    context_max_technical           INTEGER,
    context_ui_max                  INTEGER,
    kv_cache_budget_max_technical   REAL,
    kv_cache_budget_ui_max          REAL,
    kv_cache_dtype                  TEXT,
    kv_cache_dtype_allowed          TEXT DEFAULT '[]',

    worker_status                   TEXT
        CHECK (worker_status IS NULL OR worker_status IN
            ('recommended', 'supported', 'experimental', 'paused')),
    default_max_tokens              INTEGER,
    default_temperature             REAL,
    worker_context_limit            INTEGER,

    cli_flags                       TEXT DEFAULT '{}',
    quirks                          TEXT DEFAULT '{}',

    model_display_name              TEXT,
    model_family                    TEXT,
    parameter_count                 TEXT,
    quantization                    TEXT,
    training_language               TEXT,
    strengths                       TEXT,
    reasoning_depth                 TEXT,
    notes                           TEXT,
    work_quality                    REAL,
    response_time_avg               REAL,

    created_via                     TEXT NOT NULL DEFAULT 'migration'
        CHECK (created_via IN ('assessment', 'admin_bootstrap', 'admin_hotfix', 'migration')),
    created_by                      TEXT,
    created_at                      TEXT
);

-- ------------------------------------------------------------
-- Step 2: Copy data -- 48 columns, agent_spec excluded.
-- ------------------------------------------------------------
INSERT INTO runtime_instances_new (
    runtime_profile_id, model_id, runtime, device,
    container_image, container_name, runtime_version,
    endpoint, health_url, port,
    start_script, stop_script,
    max_seq_len, capabilities,
    warmup_prompt, warmup_max_tokens, warmup_timeout_sec,
    runtime_status, last_updated, registered_at,
    client_id, worker_capable, fc_parser,
    context_max_technical, context_ui_max,
    kv_cache_budget_max_technical, kv_cache_budget_ui_max,
    kv_cache_dtype, kv_cache_dtype_allowed,
    worker_status, default_max_tokens, default_temperature,
    worker_context_limit,
    cli_flags, quirks,
    model_display_name, model_family, parameter_count, quantization,
    training_language, strengths, reasoning_depth, notes,
    work_quality, response_time_avg,
    created_via, created_by, created_at
)
SELECT
    runtime_profile_id, model_id, runtime, device,
    container_image, container_name, runtime_version,
    endpoint, health_url, port,
    start_script, stop_script,
    max_seq_len, capabilities,
    warmup_prompt, warmup_max_tokens, warmup_timeout_sec,
    runtime_status, last_updated, registered_at,
    client_id, worker_capable, fc_parser,
    context_max_technical, context_ui_max,
    kv_cache_budget_max_technical, kv_cache_budget_ui_max,
    kv_cache_dtype, kv_cache_dtype_allowed,
    worker_status, default_max_tokens, default_temperature,
    worker_context_limit,
    cli_flags, quirks,
    model_display_name, model_family, parameter_count, quantization,
    training_language, strengths, reasoning_depth, notes,
    work_quality, response_time_avg,
    created_via, created_by, created_at
FROM runtime_instances;

-- ------------------------------------------------------------
-- Step 3: Drop old, rename new.
-- ------------------------------------------------------------
DROP TABLE runtime_instances;
ALTER TABLE runtime_instances_new RENAME TO runtime_instances;

-- ------------------------------------------------------------
-- Step 4: Recreate all 5 indices (verbatim from 001 + 003).
-- ------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_ri_model_id ON runtime_instances(model_id);
CREATE INDEX IF NOT EXISTS idx_ri_device ON runtime_instances(device);
CREATE INDEX IF NOT EXISTS idx_ri_runtime ON runtime_instances(runtime);
CREATE INDEX IF NOT EXISTS idx_ri_client_id ON runtime_instances(client_id);
CREATE INDEX IF NOT EXISTS idx_ri_worker_capable ON runtime_instances(worker_capable);
