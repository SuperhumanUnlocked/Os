"""
Module entry point for ``python -m os_organism.persistence``.

Delegates to :func:`os_organism.persistence.cli.main` and propagates its
integer return value as the process exit code.
"""
from __future__ import annotations

from os_organism.persistence.cli import main

raise SystemExit(main())
