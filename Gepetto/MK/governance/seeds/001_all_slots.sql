-- MK Governance - 7-slot structural bootstrap
-- Concept v0.5.1 §3.6 (BL-046 Slice 1 A-2)
--
-- Seeds structural slot truth: client_id, client_type, visible_in_ui,
-- and authz flags (governance_authorized, registry_authorized,
-- worker_authorized, ollama_authorized).
--
-- internal_0 is the Bootstrap-Admin identity per Charter v0.7 §3.3 —
-- it carries governance_authorized=1, registry_authorized=1,
-- worker_authorized=1, and the display_name 'Gepetto_UI' directly in
-- the seed, so the admin identity is observable from Slice 1 onwards
-- without waiting for migrate-from-yaml.
--
-- Other display_names, read/write_auto_approve, and limits are
-- populated later by migrate-from-yaml (AP A-6) from clients.yaml +
-- access.db.client_settings.

INSERT INTO clients (
    client_id, display_name, client_type, policy_role, visible_in_ui, active_profile_id,
    max_lines, max_bytes, allow_full_file,
    read_auto_approve, write_auto_approve,
    ollama_authorized, worker_authorized, governance_authorized, registry_authorized,
    description, created_at, updated_at, updated_by
) VALUES
    ('external_1', NULL,         'external', NULL,    1, NULL, 0, 0, 0, 0, 0, 0, 0, 0, 0, NULL, datetime('now'), datetime('now'), 'seed'),
    ('external_2', NULL,         'external', NULL,    1, NULL, 0, 0, 0, 0, 0, 0, 0, 0, 0, NULL, datetime('now'), datetime('now'), 'seed'),
    ('external_3', NULL,         'external', NULL,    0, NULL, 0, 0, 0, 0, 0, 0, 0, 0, 0, NULL, datetime('now'), datetime('now'), 'seed'),
    ('internal_0', 'Gepetto_UI', 'internal', 'admin', 0, NULL, 0, 0, 0, 0, 0, 0, 1, 1, 1, NULL, datetime('now'), datetime('now'), 'seed'),
    ('internal_1', NULL,         'internal', NULL,    1, NULL, 0, 0, 0, 0, 0, 0, 0, 0, 0, NULL, datetime('now'), datetime('now'), 'seed'),
    ('internal_2', NULL,         'internal', NULL,    1, NULL, 0, 0, 0, 0, 0, 0, 1, 0, 0, NULL, datetime('now'), datetime('now'), 'seed'),
    ('internal_3', NULL,         'internal', NULL,    0, NULL, 0, 0, 0, 0, 0, 0, 0, 0, 0, NULL, datetime('now'), datetime('now'), 'seed');
