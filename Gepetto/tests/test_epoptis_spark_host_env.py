# ---
# Header_Standard: "V1.4"
# Title: "Epoptis Spark Host ENV Override"
# DocType: "Test"
# System: "Gepetto"
# Component: "Epoptis.Assessment"
# FilePath: "Gepetto/tests/test_epoptis_spark_host_env.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-30"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Pins the Spark address as an ENV channel with the previous literal as its documented
#   default, so a machine without the variable behaves exactly as it did before.
# Version: "0.1.0"
# DocID: "gepetto-epoptis-spark-host-env-001"
# Visibility: "Visible"
# Calls: ["Epoptis.Assessment"]
# DependsOn: ["pip:pytest"]
# ---

"""Epoptis carries no test estate of its own and is collected by neither the six gates nor
the full-suite path list, so this lives here — `Gepetto/tests/` is collected — rather than
beside the module, where it would never run.

`DEVICES` is read at import, so the override is exercised by reloading the module under a
patched environment rather than by re-reading an attribute.
"""

import importlib
import os

import pytest

MODULE = "Gepetto.Epoptis.assessment.config"
ENV_KEY = "GEPETTO_SPARK_HOST"
DOCUMENTED_DEFAULT = "192.168.50.151"


def load(monkeypatch, value):
    if value is None:
        monkeypatch.delenv(ENV_KEY, raising=False)
    else:
        monkeypatch.setenv(ENV_KEY, value)
    module = importlib.import_module(MODULE)
    return importlib.reload(module)


@pytest.fixture(autouse=True)
def restore_module():
    """Leave the imported module as the ambient environment would have built it."""
    yield
    module = importlib.import_module(MODULE)
    importlib.reload(module)


def test_the_env_variable_sets_the_spark_host(monkeypatch):
    config = load(monkeypatch, "10.1.2.3")
    assert config.DEVICES["spark"]["host"] == "10.1.2.3"


def test_the_previous_literal_is_the_documented_default(monkeypatch):
    config = load(monkeypatch, None)
    assert config.DEVICES["spark"]["host"] == DOCUMENTED_DEFAULT


def test_no_other_device_is_affected(monkeypatch):
    config = load(monkeypatch, "10.1.2.3")
    assert config.DEVICES["proart"]["host"] == "localhost"


def test_the_module_carries_no_second_hardcoded_spark_address(monkeypatch):
    """One literal, in the default. A second copy would drift out of step with it."""
    import pathlib

    source = pathlib.Path(importlib.import_module(MODULE).__file__).read_text(encoding="utf-8")
    assert source.count(DOCUMENTED_DEFAULT) == 1
