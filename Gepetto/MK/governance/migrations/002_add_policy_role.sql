-- MK Governance - add policy_role column
--
-- Adds the policy_role column (zone-policy classification) as the third
-- orthogonal dimension alongside client_type (origin/locality) and the
-- authz flags (tooling permissions).
--
-- Enum membership ('external' | 'local_remote' | 'admin') is validated
-- in the Python layer — SQLite ALTER TABLE ADD COLUMN cannot carry a
-- CHECK, and a full table rebuild for one CHECK constraint is not
-- warranted (consistent with the slot-ID validation pattern).
--
-- Backfill semantics:
--   internal_0 → 'admin' (Bootstrap-Admin identity — seeded here so
--                         the admin slot is fully usable immediately
--                         after migration).
--   Other occupied slots (external_1/2, internal_2) → populated later
--                         by migrate-from-yaml from the YAML `type` field.
--   Reserved slots (external_3, internal_1, internal_3) → remain NULL.
--                         A NULL policy_role means "no zone-policy
--                         classification" — PolicyEngine denies.

ALTER TABLE clients ADD COLUMN policy_role TEXT;

UPDATE clients
SET policy_role = 'admin',
    updated_at  = datetime('now'),
    updated_by  = 'migration_002'
WHERE client_id = 'internal_0';
