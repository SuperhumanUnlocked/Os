# Product test ownership

The product owns release fixtures and release oracles, world/lock parity, EOL policy,
and import-boundary tests. Shared temporary-root fixtures live in product_fixtures.py.
These tests import no DevInfra engine, controller, provider helper or drill fixture.

DevInfra owns its engine/controller self-tests and the candidate-facing catalog,
consumer-map, ownership and hook oracles. Canonical transfer ownership and physical
addresses: D:/Gepetto_PM/BL-171_Development_Infrastructure_Separation_Concept.md §3.6 and docs/quality/REPOSITORY_WORLDS.md.
Comms harness code/tests remain product-owned; capture-only classes are excluded from
product plans by the DevInfra catalog, without excluding their product assertion classes.

retained_independence.py is an explicit pytest plugin: it rejects imports of removed
DevInfra modules, verifies unique node identities and requires every currently retained
test file to collect. It has no fixed node-count pin and writes no node-list evidence.
