"""Database observation reporting -- the Epoptis Database Guard (BL-194 AP B1).

Read-only observation of the own instance's SQLite stores: ``inventory``
(the binding and one subject per managed store, file metadata only),
``acquisition`` (the read-only seam), ``conformity`` and ``reference``
(schema and reference conformity), ``backup`` (backup and recovery evidence)
and ``result`` (the document for the Observer). See FACT_SHEET.md.

This package may import ``os_organism.persistence`` (PL ruling 2026-11-29); the
BL-162 rule that Epoptis imports neither persistence nor config stays binding
for ``dependency_reporting``. ``inventory`` imports persistence inside
``take_inventory``, so an unimportable seam is an inventory failure, never an
empty inventory; ``conformity``, ``reference`` and ``backup`` import it at
module scope.
"""

from __future__ import annotations
