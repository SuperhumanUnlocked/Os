-- MK Governance - 7-slot structural bootstrap
--
-- Seeds structural slot truth: client_id, client_type, client_kind,
-- visible_in_ui, status, and authz flags (governance_authorized,
-- registry_authorized, worker_authorized).
--
-- client_kind mirrors the client_id prefix (internal|external) and is
-- pinned to it by a row-level CHECK (migration 006). status seeds to
-- 'active' for every slot.
--
-- internal_0 is the Bootstrap-Admin identity -- it carries
-- governance_authorized=1, registry_authorized=1, worker_authorized=1,
-- and the display_name 'Gepetto_UI' directly in the seed, so the
-- admin identity is observable immediately after seeding.
--
-- Other display_names, read/write_auto_approve, and limits are
-- populated later by migrate-from-yaml from clients.yaml +
-- access.db.client_settings.
--
-- workspace_root (seedable-local) and client_bindings (deployment-local
-- IPs/anchors) are NOT seeded here -- they are machine-specific and are
-- restored from the BL-062 captured delta / a binary snapshot, never
-- from this portable seed.

INSERT INTO clients (
    client_id, display_name, client_type, client_kind, visible_in_ui,
    max_lines, max_bytes,
    read_auto_approve, write_auto_approve,
    worker_authorized, governance_authorized, registry_authorized,
    status, description, created_at, updated_at, updated_by
) VALUES
    ('external_1', NULL,         'external', 'external', 1, 0, 0, 0, 0, 0, 0, 0, 'active', NULL, datetime('now'), datetime('now'), 'seed'),
    ('external_2', NULL,         'external', 'external', 1, 0, 0, 0, 0, 0, 0, 0, 'active', NULL, datetime('now'), datetime('now'), 'seed'),
    ('external_3', NULL,         'external', 'external', 0, 0, 0, 0, 0, 0, 0, 0, 'active', NULL, datetime('now'), datetime('now'), 'seed'),
    ('internal_0', 'Gepetto_UI', 'internal', 'internal', 0, 0, 0, 0, 0, 1, 1, 1, 'active', NULL, datetime('now'), datetime('now'), 'seed'),
    ('internal_1', NULL,         'internal', 'internal', 1, 0, 0, 0, 0, 0, 0, 0, 'active', NULL, datetime('now'), datetime('now'), 'seed'),
    ('internal_2', NULL,         'internal', 'internal', 1, 0, 0, 0, 0, 1, 0, 0, 'active', NULL, datetime('now'), datetime('now'), 'seed'),
    ('internal_3', NULL,         'internal', 'internal', 0, 0, 0, 0, 0, 0, 0, 0, 'active', NULL, datetime('now'), datetime('now'), 'seed');
