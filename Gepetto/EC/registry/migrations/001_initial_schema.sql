-- ============================================================
-- S0 Registry: Initial Domain Schema (v1)
-- ============================================================
-- Extracted verbatim from Gepetto/EC/registry/store.py _SCHEMA_SQL
-- (pre-AP-8 state). Contains the domain tables (`models`,
-- `runtime_instances`) and their indexes only.
--
-- Explicitly NOT included:
--   - CREATE TABLE _schema_meta: pre-framework metadata table.
--     Framework metadata is now owned by Gepetto.persistence via
--     the _schema_version table. The legacy table is physically
--     dropped by migration 002.
--   - INSERT INTO _schema_meta: the schema-version row owned by
--     the pre-framework metadata table, obsolete under the new
--     framework.
-- ============================================================

-- ============================================================
-- Table 1: MODELS — Identity + Sedcard (1 row per model)
-- ============================================================
CREATE TABLE IF NOT EXISTS models (
    model_id            TEXT PRIMARY KEY,
    display_name        TEXT NOT NULL,
    model_family        TEXT,
    parameter_count     TEXT,
    quantization        TEXT,

    -- Sedcard (populated later by E³, Epoptis, manual)
    training_language   TEXT,
    strengths           TEXT,
    response_time_avg   REAL,
    work_quality        REAL,
    reasoning_depth     TEXT,
    notes               TEXT,

    registered_at       TEXT NOT NULL
);

-- ============================================================
-- Table 2: RUNTIME_INSTANCES — Deployment + State + Agent Spec
-- ============================================================
CREATE TABLE IF NOT EXISTS runtime_instances (
    runtime_profile_id  TEXT PRIMARY KEY,
    model_id            TEXT NOT NULL
                        REFERENCES models(model_id),

    -- Runtime identification
    runtime             TEXT NOT NULL,
    device              TEXT NOT NULL,
    container_image     TEXT,
    container_name      TEXT,
    runtime_version     TEXT,

    -- Network
    endpoint            TEXT,
    health_url          TEXT,
    port                INTEGER,

    -- Lifecycle scripts
    start_script        TEXT,
    stop_script         TEXT,

    -- Capabilities
    max_seq_len         INTEGER,
    capabilities        TEXT DEFAULT '{}',

    -- Warmup config
    warmup_prompt       TEXT DEFAULT 'Hi',
    warmup_max_tokens   INTEGER DEFAULT 8,
    warmup_timeout_sec  INTEGER DEFAULT 30,

    -- Agent Spec data (C3 resolver config, NULL for non-Agent-managed)
    agent_spec          TEXT,

    -- Runtime state (mutable, updated by S2)
    runtime_status      TEXT DEFAULT 'idle',
    last_updated        TEXT NOT NULL,

    registered_at       TEXT NOT NULL
);

-- ============================================================
-- Indices
-- ============================================================
CREATE INDEX IF NOT EXISTS idx_ri_model_id ON runtime_instances(model_id);
CREATE INDEX IF NOT EXISTS idx_ri_device ON runtime_instances(device);
CREATE INDEX IF NOT EXISTS idx_ri_runtime ON runtime_instances(runtime);
