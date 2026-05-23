-- ============================================================
-- S1 Access Service: Pending Writes Storage (v2)
-- ============================================================
-- BL-05X AP-3.
--
-- Introduces the SQLite-backed pending-write approval table that
-- replaces the legacy JSONL-based queue. Consumed by the new
-- PendingStore contract + SQLitePendingStore backend (AP-4).
--
-- All timestamps are UTC ISO-8601 strings, produced by the store's
-- central _utc_now() utility. SQL comparisons assume the same
-- normalised format.

CREATE TABLE IF NOT EXISTS pending_writes (
    request_id        TEXT PRIMARY KEY,
    client_id         TEXT NOT NULL,
    action            TEXT NOT NULL,
    path              TEXT NOT NULL,
    payload_hash      TEXT,
    payload_bytes     INTEGER NOT NULL DEFAULT 0,
    preview           TEXT,
    target_pre_hash   TEXT,
    status            TEXT NOT NULL CHECK(status IN
                        ('pending','approved','rejected',
                         'expired','executed','failed')),
    created_at        TEXT NOT NULL,
    expires_at        TEXT NOT NULL,
    resolved_at       TEXT,
    resolved_by       TEXT,
    -- result_json: Must contain valid JSON when non-NULL.
    -- Truncation contract enforced by SQLitePendingStore at the
    -- application layer prior to serialisation (concept §3 TQ-2).
    result_json       TEXT
);

-- Single operational index — covers expire_overdue
-- (WHERE expires_at < ? AND status='pending') and list_by_status
-- (WHERE status=?) via prefix match. Composite order: status first
-- (equality), expires_at second (range). Triangle-approved AP-3.
--
-- Deferred indexes (premature optimisation given current cardinality):
--   - (client_id, status): table has < 100 rows expected; in-memory
--     post-filter is sub-millisecond. Reconsider on AP-10 smoke or
--     production telemetry.
--   - (created_at): no ORDER BY in PendingStore contract yet; Python-
--     side sort works without index for current row counts.

CREATE INDEX IF NOT EXISTS idx_pending_writes_status_expires
    ON pending_writes(status, expires_at);
