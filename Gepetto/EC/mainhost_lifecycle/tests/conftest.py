"""EC/mainhost_lifecycle test configuration: the `tier_b` marker."""


def pytest_configure(config):
    # T1/T2 plans deselect `tier_b` (`-m "not tier_b"`); only the T3 full run
    # and a manual run without `-m` execute these tests.
    config.addinivalue_line(
        "markers",
        "tier_b: shape/format-only evidence (no consequential fault); meant for "
        "integration (T3) only",
    )
