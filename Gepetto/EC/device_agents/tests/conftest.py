"""EC/device_agents test configuration: the `tier_b` marker."""


def pytest_configure(config):
    # Inert until the gate machinery declares it: today no lifecycle deselects
    # `tier_b`, so these tests still run at every level.
    config.addinivalue_line(
        "markers",
        "tier_b: shape/format-only evidence (no consequential fault); meant for "
        "integration (T3) only",
    )
