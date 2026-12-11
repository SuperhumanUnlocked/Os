-- ============================================================
-- Execution Result Store (BL-103 AP-2)
-- ============================================================
-- Server-side capture of /execute results for reload-survivable
-- chat execution. Identity is the composite (client_slot,
-- correlation_id); row lifecycle is pending -> completed. TTL
-- expiry is DERIVED at read time from expires_at (there is no
-- stored 'expired' status) and hard-deleted by expire_overdue().
--
-- Semantic owner: M2 Flow (transient operational capture, NOT
-- audit/governance). Physical substrate: access.db (precedent).
-- Sole writer: SQLiteResultStore.
--
-- All timestamps are UTC ISO-8601 strings, produced by the store's
-- central _utc_now() utility. SQL comparisons assume the same
-- normalised format (identical to the pending_writes precedent).

CREATE TABLE IF NOT EXISTS execution_results (
    client_slot    TEXT NOT NULL,
    correlation_id TEXT NOT NULL,
    kind           TEXT CHECK(kind IS NULL OR kind IN ('worker','chat')),
    status         TEXT NOT NULL CHECK(status IN ('pending','completed')),
    -- payload_json: render subset only, filled by complete() (AP-3).
    -- Opaque to the store; content/validation is AP-3's concern.
    payload_json   TEXT,
    created_at     TEXT NOT NULL,
    expires_at     TEXT NOT NULL,
    PRIMARY KEY (client_slot, correlation_id)
);

-- Single operational index — covers expire_overdue
-- (DELETE ... WHERE expires_at < ?), the only range scan on this
-- table. Composite-PK lookups (get) are served by the primary key.
CREATE INDEX IF NOT EXISTS idx_execution_results_expires
    ON execution_results(expires_at);
