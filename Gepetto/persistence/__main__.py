"""
Module entry point for ``python -m Gepetto.persistence``.

Delegates to :func:`Gepetto.persistence.cli.main` and propagates its
integer return value as the process exit code.
"""
from __future__ import annotations

from Gepetto.persistence.cli import main

raise SystemExit(main())
