"""Development-lane preflight tooling.

Three independent read-only checks, each usable as a library or a CLI:
``dep_surface`` (did this branch touch a dependency contract?),
``provenance`` (is this process actually running in its assigned lane?),
``env_guard`` (did a central environment change?). Nothing here mutates a
repository, an environment, or the process environment.
"""
