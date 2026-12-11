-- ============================================================
-- S1 Access Service: Initial Domain Schema (v1)
-- ============================================================
-- BL-05X AP-1 baseline.
--
-- Captures the live access.db schema as of the BL-05X branch point
-- (post-BL-068, master at commit da0ef7b, 2026-05-22). The schema
-- was previously created at runtime via CREATE TABLE IF NOT EXISTS
-- statements inside:
--   - Gepetto/M2/identity/stores/sqlite_session_store.py::_init_db()
--   - Gepetto/M2/identity/stores/sqlite_session_request_store.py::_init_db()
--
-- Fingerprint-verified match between live access.db and the
-- in-memory reference built from those _init_db() bodies during
-- AP-1 reconnaissance (10/10 schema objects identical after
-- whitespace + case normalisation).
--
-- Ownership note: the access.db FILE is owned by S1 (physical
-- co-location with file_service runtime data). The TABLES below
-- are written by M² code (identity stores live in M²). This split
-- is the existing reality formalised by Persistence-Framework
-- adoption in BL-05X; see concept document §1.4.
--
-- The framework-owned _schema_version table is created separately
-- by the Persistence Framework bootstrap and is NOT part of this
-- migration.
-- ============================================================

-- ============================================================
-- Table 1: sessions — Active client sessions (1 row per client_id)
-- ============================================================
-- Owner: Gepetto.M2.Identity.SQLiteSessionStore
-- Lifecycle: insert on session start, update on activity,
--            delete on cleanup_expired or explicit termination.
-- Note: the 'expired' and 'terminated' status values are declared
-- in the CHECK constraint but the current cleanup_expired path
-- uses hard DELETE rather than soft UPDATE. Schema-lie tracked in
-- BL-05W (C4).
CREATE TABLE IF NOT EXISTS sessions (
    client_id                TEXT PRIMARY KEY,
    session_id               TEXT NOT NULL,
    workspace_root_revision  INTEGER NOT NULL,
    started_at               TEXT NOT NULL,
    last_activity            TEXT NOT NULL,
    expires_at               TEXT NOT NULL,
    status                   TEXT NOT NULL DEFAULT 'active'
                             CHECK(status IN ('active', 'expired', 'terminated'))
);

CREATE INDEX IF NOT EXISTS idx_sessions_expires  ON sessions(expires_at);
CREATE INDEX IF NOT EXISTS idx_sessions_status   ON sessions(status);
CREATE INDEX IF NOT EXISTS idx_sessions_revision ON sessions(workspace_root_revision);

-- ============================================================
-- Table 2: workspace_config — Singleton config rows (KV store)
-- ============================================================
-- Owner: Gepetto.M2.Identity.SQLiteSessionStore
-- Holds the workspace root_revision counter incremented when the
-- per-client workspace_root changes (invalidates all sessions).
CREATE TABLE IF NOT EXISTS workspace_config (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

-- Bootstrap seed for the root_revision counter. Mirrors the
-- INSERT OR IGNORE in the previous SQLiteSessionStore._init_db().
-- The migration baseline owns this seed so fresh databases (e.g.
-- test fixtures, future redeployments) start with the row that
-- increment_root_revision expects to UPDATE. Adopt-fingerprint only
-- compares DDL (see Gepetto/persistence/adopt.py::_dump_domain_schema),
-- so this DML statement does not affect the adoption check against
-- the live access.db.
INSERT OR IGNORE INTO workspace_config (key, value, updated_at)
VALUES ('root_revision', '0', CURRENT_TIMESTAMP);

-- ============================================================
-- Table 3: session_requests — Pre-auth session applications
--                             (1 row per pending client_id)
-- ============================================================
-- Owner: Gepetto.M2.Identity.SQLiteSessionRequestStore
-- Lifecycle: insert on first check_access by unauthenticated
-- client, delete on approve (and log to executed_requests),
-- update status on deny (and log to executed_requests),
-- delete on cleanup_expired.
CREATE TABLE IF NOT EXISTS session_requests (
    client_id     TEXT PRIMARY KEY,
    requested_at  TEXT NOT NULL,
    source_ip     TEXT NOT NULL,
    scopes        TEXT NOT NULL,
    reason        TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'pending'
                  CHECK(status IN ('pending', 'approved', 'denied', 'expired'))
);

CREATE INDEX IF NOT EXISTS idx_requests_status ON session_requests(status);

-- ============================================================
-- Table 4: executed_requests — Forensic log of approved/denied
--                              session_requests
-- ============================================================
-- Owner: Gepetto.M2.Identity.SQLiteSessionRequestStore
-- Append-only forensic log. Used by AccessService.check_access for
-- the deny-grace-window (SESSION_REQUEST_DENY_GRACE_SECONDS) and
-- by check_request_status for LLM status feedback (Bug #1).
-- Cleaned up by cleanup_old_executed on service startup.
CREATE TABLE IF NOT EXISTS executed_requests (
    request_id   TEXT PRIMARY KEY,
    client_id    TEXT NOT NULL,
    action       TEXT NOT NULL,
    executed_at  TEXT NOT NULL,
    result       TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_executed_client ON executed_requests(client_id);
CREATE INDEX IF NOT EXISTS idx_executed_at     ON executed_requests(executed_at);
