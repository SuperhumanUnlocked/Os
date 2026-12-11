"""Migration 011: the retired context column left the schema; its wire name did not.

011 dropped `max_seq_len` from runtime_instances once nothing read it. That the
column is absent from every surface that describes a row is asserted at the
head of the chain, in test_migration_013.

`max_seq_len` as a *wire name* is untouched and must stay: Router
`ProfileConfig.max_seq_len`, `HeavyProfileResponse.max_seq_len` and M²
`UnifiedProfileDTO.max_seq_len` are all fed from `context_ui_max` and are UI
contracts, not this table's. The test states that explicitly, so a future
sweep of the identifier does not take them with it.
"""
from __future__ import annotations

from pathlib import Path

import pytest

pytestmark = pytest.mark.tier_b

_REGISTRY = Path(__file__).resolve().parent.parent


class TestTheWireNameIsNotTheColumn:

    def test_downstream_dtos_keep_the_name(self):
        """`max_seq_len` survives as a UI field name fed from context_ui_max.

        Pinned so a future sweep of the identifier does not follow it out of
        the Router and M² contracts, which are published to the UI and have
        nothing to do with this table.
        """
        router_schema = (
            _REGISTRY.parent / "router" / "config" / "runtimes_schema.py"
        ).read_text(encoding="utf-8")
        assert "max_seq_len" in router_schema

        m2_dto = (
            _REGISTRY.parent.parent / "M2" / "dtos" / "ui" / "profiles.py"
        ).read_text(encoding="utf-8")
        assert "max_seq_len" in m2_dto
