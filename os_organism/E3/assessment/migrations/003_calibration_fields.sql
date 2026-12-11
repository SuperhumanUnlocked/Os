-- BL-158 AP-1 (WO-1-B1): the Assessment store, schema 3.
--
-- ADD COLUMN only, every new column nullable and without a default value, so
-- a schema-2 row keeps every stored byte: no backfill, no recompute, no
-- restamp. Its qualification_identity stays the domain-v1 value it was
-- recorded with, and the store never recomputes a stored identity.
-- Rows recorded from schema 3 on are stamped under domain v2
-- (assessment-db-qualification-v2), whose payload adds assessment_intent,
-- role_suitability_class and each observation's judge and attribution.
-- Closed value sets live in assessment_db.py, the only writer, as before.

-- NEW or UPDATE: the run's own intent. Distinct from ec_handoffs.action.
ALTER TABLE qualification_runs ADD COLUMN assessment_intent TEXT;
-- CHAT, APPROVAL_GATED_WORKER or AUTONOMOUS_WORKER.
ALTER TABLE qualification_runs ADD COLUMN role_suitability_class TEXT;
-- A human-readable label of the method plan. It never replaces
-- method_plan_identity and is not part of the qualification identity.
ALTER TABLE qualification_runs ADD COLUMN method_revision TEXT;

-- Canonical JSON objects, both part of the domain-v2 identity.
ALTER TABLE observations ADD COLUMN judge_json TEXT;
ALTER TABLE observations ADD COLUMN attribution_json TEXT;
