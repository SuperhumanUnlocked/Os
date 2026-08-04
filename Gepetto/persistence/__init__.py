# ---
# Header_Standard: "V1.4"
# Title: "Gepetto Persistence Framework"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.Persistence"
# FilePath: "Gepetto/persistence/__init__.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: "Package init for the persistence framework (runner, bootstrap, adopt, CLI)."
# DocID: "a1b2c3d4e5f67890123456789abc0001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""
Gepetto Persistence Framework.

Scope: system databases only (see Charter KR-18). Not used for
knowledge databases.

The three connection helpers are re-exported here because they are the only part of
``_db`` another package legitimately needs; consumers import them from the package, not
the private module.
"""
from Gepetto.persistence._db import (
    applied_schema_version,
    connect_read,
    connect_write,
)

__all__ = ["applied_schema_version", "connect_read", "connect_write"]
