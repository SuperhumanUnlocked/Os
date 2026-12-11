-- ============================================================
-- S0 Registry: BL-046 Slice 2 Schema Consolidation (v3)
-- ============================================================
-- Extends `runtime_instances` per Charter §3.2 v0.7.5 to make it
-- the operative Profile table:
--
--   * Provider binding (cross-DB FK on MK/governance.db.clients)
--   * Capability flags (worker_capable, fc_parser, quirks)
--   * KV-cache and Profile-start parameters with the
--     *_max_technical / *_ui_max pattern
--   * Worker governance fields (worker_governance.yaml retired
--     in E-1 once consumers are cut over in C-3)
--   * Runtime-specific extras (cli_flags, quirks) as JSON
--   * Denormalized model sedcard (10 columns mirrored from
--     `models` table; `models` retired in E-1 if gate passes)
--   * Provenance triple (created_via, created_by, created_at)
--
-- Concept reference: workspace/BL-046_Slice_2_Concept.md §3.1
-- Charter reference: workspace/BL-046_Charter.md §3.2
--
-- Cross-DB FK note:
--   `client_id` references `clients.client_id` in MK/governance.db.
--   No SQL FOREIGN KEY is declared (cross-DB not supported in
--   SQLite). Validation is enforced by RegistryTooling at write
--   time (Slice 2 AP A-5).
--
-- Backfill note:
--   This migration only adds columns. All new columns are
--   nullable or have defaults so existing rows stay valid.
--   Backfill of values from `models`, `worker_governance.yaml`,
--   `agent_spec` JSON, and Spec YAMLs is performed in Phase B
--   (B-2a..B-2e) by dedicated mappers.
-- ============================================================

-- ------------------------------------------------------------
-- Group 1: Provider binding (Charter §3.2)
-- ------------------------------------------------------------
ALTER TABLE runtime_instances ADD COLUMN client_id TEXT;

-- ------------------------------------------------------------
-- Group 2: Capability flags
-- ------------------------------------------------------------
ALTER TABLE runtime_instances ADD COLUMN worker_capable BOOLEAN DEFAULT 0;
ALTER TABLE runtime_instances ADD COLUMN fc_parser TEXT;

-- ------------------------------------------------------------
-- Group 3: KV-cache and Profile-start parameters
--   Pattern: *_max_technical (hardware ceiling, observed in
--   spike) + *_ui_max (active value, set via UI through
--   RegistryTooling).
--   Resolver builds script argv from *_ui_max directly.
--   Constraint at write time (A-5): value <= max_technical.
-- ------------------------------------------------------------
ALTER TABLE runtime_instances ADD COLUMN context_max_technical INTEGER;
ALTER TABLE runtime_instances ADD COLUMN context_ui_max INTEGER;
ALTER TABLE runtime_instances ADD COLUMN kv_cache_budget_max_technical REAL;
ALTER TABLE runtime_instances ADD COLUMN kv_cache_budget_ui_max REAL;
ALTER TABLE runtime_instances ADD COLUMN kv_cache_dtype TEXT;
ALTER TABLE runtime_instances ADD COLUMN kv_cache_dtype_allowed TEXT DEFAULT '[]';

-- ------------------------------------------------------------
-- Group 4: Worker governance (replaces worker_governance.yaml,
--   retired in E-1 if gate passes)
--   Invariant (validated in RegistryTooling A-5):
--     worker_context_limit <= context_ui_max
-- ------------------------------------------------------------
ALTER TABLE runtime_instances ADD COLUMN worker_status TEXT
    CHECK (worker_status IS NULL OR worker_status IN
        ('recommended', 'supported', 'experimental', 'paused'));
ALTER TABLE runtime_instances ADD COLUMN default_max_tokens INTEGER;
ALTER TABLE runtime_instances ADD COLUMN default_temperature REAL;
ALTER TABLE runtime_instances ADD COLUMN worker_context_limit INTEGER;

-- ------------------------------------------------------------
-- Group 5: Runtime-specific extras (Pydantic-validated in A-5)
-- ------------------------------------------------------------
ALTER TABLE runtime_instances ADD COLUMN cli_flags TEXT DEFAULT '{}';
ALTER TABLE runtime_instances ADD COLUMN quirks TEXT DEFAULT '{}';

-- ------------------------------------------------------------
-- Group 6: Sedcard denormalized from `models`
--   Source-of-truth shifts to `runtime_instances` after B-2a
--   backfill. `models` table retired in E-1 if gate passes.
-- ------------------------------------------------------------
ALTER TABLE runtime_instances ADD COLUMN display_name TEXT;
ALTER TABLE runtime_instances ADD COLUMN model_family TEXT;
ALTER TABLE runtime_instances ADD COLUMN parameter_count TEXT;
ALTER TABLE runtime_instances ADD COLUMN quantization TEXT;
ALTER TABLE runtime_instances ADD COLUMN training_language TEXT;
ALTER TABLE runtime_instances ADD COLUMN strengths TEXT;
ALTER TABLE runtime_instances ADD COLUMN reasoning_depth TEXT;
ALTER TABLE runtime_instances ADD COLUMN notes TEXT;
ALTER TABLE runtime_instances ADD COLUMN work_quality REAL;
ALTER TABLE runtime_instances ADD COLUMN response_time_avg REAL;

-- ------------------------------------------------------------
-- Group 7: Provenance (Charter §3.2)
--   `created_via` CHECK enum per Charter four-value vocabulary.
--   `created_at` separate from `registered_at` to allow distinct
--   semantics: `registered_at` = when the row first appeared in
--   the DB; `created_at` = when the underlying Profile artifact
--   was conceived (spike completion / migration / hotfix).
--   Migrated rows get `created_via='migration'` via DEFAULT.
-- ------------------------------------------------------------
ALTER TABLE runtime_instances ADD COLUMN created_via TEXT NOT NULL DEFAULT 'migration'
    CHECK (created_via IN ('assessment', 'admin_bootstrap', 'admin_hotfix', 'migration'));
ALTER TABLE runtime_instances ADD COLUMN created_by TEXT;
ALTER TABLE runtime_instances ADD COLUMN created_at TEXT;

-- ------------------------------------------------------------
-- Indices
--   `client_id` will be heavily filtered by M² and Router during
--   request routing (e.g., "all profiles for slot internal_2").
--   `worker_capable` partitioned filter for worker pool lookup.
-- ------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_ri_client_id ON runtime_instances(client_id);
CREATE INDEX IF NOT EXISTS idx_ri_worker_capable ON runtime_instances(worker_capable);
