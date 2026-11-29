"""Database observation reporting -- the Epoptis Database Guard (BL-194 AP B1).

``inventory`` names what the guard observes for its own instance: the target
binding and one subject per managed SQLite store, derived from the
persistence seam (``state_root``, ``db_registry``, ``store_generation``) and
from file-system metadata only. No database is opened, no database byte is
read and nothing is written. See FACT_SHEET.md.

This package may import ``Gepetto.persistence`` (PL ruling 2026-11-29); the
BL-162 rule that Epoptis imports neither persistence nor config stays binding
for ``dependency_reporting``. Nothing here imports persistence at module
scope: ``inventory.take_inventory`` does, so an unimportable seam is an
inventory failure, never an empty inventory.
"""

from __future__ import annotations
