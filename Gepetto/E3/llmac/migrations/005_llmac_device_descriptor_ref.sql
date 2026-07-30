-- ============================================================
-- LLMAC ledger: device descriptor reference
-- ============================================================
-- Plain DDL only. The MigrationRunner owns transactions.
--
-- A run binds two device facts separately: which descriptor was authorized
-- (device_descriptor_ref -> catalog entry id@version) and what that
-- descriptor hashed to (device_descriptor_digest, already present since the
-- spine migration). The digest alone cannot name the entry it came from, and
-- the entry alone cannot prove which content was frozen -- so both are kept.
--
-- No foreign key: the reference points at a catalog entry, which is an event
-- and not a row. Resolution is the catalog's job and refuses fail-closed.
-- ============================================================


ALTER TABLE devices ADD COLUMN device_descriptor_ref TEXT;

CREATE INDEX idx_devices_descriptor_ref ON devices(device_descriptor_ref);
