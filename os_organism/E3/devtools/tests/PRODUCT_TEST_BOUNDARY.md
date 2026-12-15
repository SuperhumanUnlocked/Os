# Product test ownership

The product owns release fixtures and release oracles, world/lock parity, EOL policy,
import-boundary tests and the master-guard hook test (the tracked prepare-commit-msg
bytes run by a real `git commit` in a throw-away repository). Shared temporary-root
fixtures live in product_fixtures.py. These tests import no DevInfra engine,
controller, provider helper or drill fixture.

Membership is not listed anywhere: the complete E3.DevTools owner's residual Family
owns every test in this folder, including one added later.

DevInfra owns its engine/controller self-tests and the candidate-facing catalog,
consumer-map, ownership and hook oracles. Canonical transfer ownership and physical
addresses: <GEPETTO_PM_HOME>/Finished/BL-171_Development_Infrastructure_Separation_Concept.md §3.6 and
<gepetto.devinfraRoot>/docs/quality/REPOSITORY_WORLDS.md.
Comms harness code/tests remain product-owned; capture-only classes are excluded from
product plans by the DevInfra catalog, without excluding their product assertion classes.
