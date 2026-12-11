-- ============================================================
-- MK Governance: per-client grants (DRAFT, BL-165 AP-1)
-- ============================================================
-- DRAFT -- lives in migrations/drafts/, which MigrationRunner never
-- discovers (discover_migrations reads only *.sql FILES directly in
-- migrations/). It is promoted to migrations/007_client_grants.sql
-- by the AP that ships the code reading `grants`; until then the
-- expected governance schema version stays 6.
--
-- Shape (concept D2): clients.grants TEXT holding a JSON object
--   {cluster_id: {action_kind: "auto" | "session" | "confirmation"}}
-- Backfill from the two legacy flags, one cluster:
--   {"file_access": {"read":  "auto" | "session",
--                    "write": "auto" | "confirmation"}}
--   read_auto_approve  1 -> "auto", 0 -> "session"
--   write_auto_approve 1 -> "auto", 0 -> "confirmation"
-- then the legacy flag columns are dropped.
--
-- The backfill text is built by concatenation, not json_object():
-- the JSON1 functions are only guaranteed built in from SQLite
-- 3.38, above the persistence floor (3.35.0, _db.SQLITE_MIN_VERSION),
-- and the concatenation pins the stored bytes exactly. For the same
-- reason the column carries no json_valid() CHECK; the shape is
-- validated by the code path that writes it.
--
-- Migration runner contract:
--   The Gepetto persistence MigrationRunner owns transactions
--   and FK pragmas. Plain DDL/DML only -- no BEGIN/COMMIT/ROLLBACK,
--   no PRAGMA, no CREATE TRIGGER. See Gepetto/persistence/runner.py
--   docstring "Migration format restrictions".
--
-- ALTER TABLE DROP COLUMN is native from SQLite 3.35.0 (= floor), as
-- in 004/005. Both flag columns are unindexed, carry only their own
-- column CHECK, and appear in no table CHECK, FK or view -- so the
-- simple form is valid; no table rebuild required.
--
-- Pre-conditions:
--   * Migrations 001..006 applied (clients rebuilt by 006).
--   * read_auto_approve / write_auto_approve exist, CHECK IN (0, 1).
-- ============================================================

ALTER TABLE clients ADD COLUMN grants TEXT NOT NULL DEFAULT '{}';

UPDATE clients SET grants =
    '{"file_access":{"read":"'
    || CASE read_auto_approve WHEN 1 THEN 'auto' ELSE 'session' END
    || '","write":"'
    || CASE write_auto_approve WHEN 1 THEN 'auto' ELSE 'confirmation' END
    || '"}}';

ALTER TABLE clients DROP COLUMN read_auto_approve;

ALTER TABLE clients DROP COLUMN write_auto_approve;
