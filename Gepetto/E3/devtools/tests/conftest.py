"""Product fixture registration with isolated temporary controller compatibility."""
from __future__ import annotations


from Gepetto.E3.devtools.tests.product_fixtures import (  # noqa: F401
    isolated_temp_root,
    real_temp_root,
)


# BEGIN TEMPORARY DEVINFRA FIXTURE REGISTRATION
import pytest
# Retained modules must not load a controller plugin just because it is on disk.
def pytest_collectstart(collector):
    if not isinstance(collector, pytest.Module):
        return
    if not collector.path.name.startswith("test_dev_lanes_"):
        return
    manager = collector.config.pluginmanager
    if not manager.hasplugin("temporary-devinfra-controller-fixtures"):
        from Gepetto.E3.devtools.tests import dev_lanes_harness
        manager.register(dev_lanes_harness, "temporary-devinfra-controller-fixtures")


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "process: drives a real shell/git subprocess matrix",
    )
# END TEMPORARY DEVINFRA FIXTURE REGISTRATION
