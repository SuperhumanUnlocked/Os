-- MK Governance - internal_0 bootstrap singleton (BL-088)
--
-- Seeds ONLY the internal_0 Bootstrap-Admin identity. The former 7-slot
-- roster was an orphaned duplicate of the topology contract (BL-062 moved
-- roster ownership to client_topology.local.json + authz_manifest.json);
-- the active roster is reconstructed on demand via create_client on the
-- apply-topology path, not from this portable seed.
--
-- internal_0 carries governance_authorized=1, registry_authorized=1,
-- worker_authorized=0 (BL-079: admin interface, not a worker target -- worker is
-- internal_2), display_name 'Gepetto_UI', and visible_in_ui=0 (bootstrap admin is
-- hidden from the client roster UI). visible_in_ui=0 is pinned explicitly here,
-- never left to the column default.
--
-- grants (BL-165, schema 7) carries the R3 default for a file-access slot,
-- {"file_access":{"read":"session","write":"confirmation"}} -- the meaning of
-- the retired auto-approve flags at 0/0 -- plus, for internal_0 only (BL-192
-- AP-6b), the Observer control grants {"observer_control":{"configure_schedule":
-- "auto","request_scan":"auto"}} the operator UI acts with. Written explicitly,
-- never left to the column default '{}' (= nothing granted). Byte-identical to
-- models.grants_to_json of that union (DEFAULT_GRANTS itself is unchanged: no
-- other slot gets an Observer grant).
--
-- workspace_root (seedable-local) and client_bindings (deployment-local
-- IPs/anchors) are NOT seeded here -- they are machine-specific and are
-- restored from the BL-062 captured delta / a binary snapshot / the
-- apply-topology path, never from this portable seed.

INSERT INTO clients (
    client_id, display_name, client_type, client_kind, visible_in_ui,
    max_lines, max_bytes,
    grants,
    worker_authorized, governance_authorized, registry_authorized,
    status, description, created_at, updated_at, updated_by
) VALUES
    ('internal_0', 'Gepetto_UI', 'internal', 'internal', 0, 0, 0, '{"file_access":{"read":"session","write":"confirmation"},"observer_control":{"configure_schedule":"auto","request_scan":"auto"}}', 0, 1, 1, 'active', NULL, datetime('now'), datetime('now'), 'seed');
