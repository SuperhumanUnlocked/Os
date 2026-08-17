# ---
# Header_Standard: "V1.4"
# Title: "Upstream Response Cache"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.Epoptis.DependencyReporting.Cache"
# FilePath: "Gepetto/Epoptis/dependency_reporting/cache.py"
# Layer: "Storage"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Mandatory on-disk cache for upstream adapter responses with a >=24h floor, so repeated runs cannot turn a manual report into an unintended polling client."
# DocID: "0643dcb9501e20f9185af89f9e81364e"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""A 24-hour on-disk cache for upstream responses.

The TTL is a floor, not a tuning knob. This reporter is manually triggered, but
nothing stops someone wiring it to a loop; the cache is what keeps that from
becoming sustained traffic against GitHub, npm and the winget CDN. Cache misses
are normal and cheap; cache *bypass* is not offered.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MIN_TTL_SECONDS = 24 * 60 * 60


@dataclass(frozen=True)
class CacheEntry:
    key: str
    payload: Any
    stored_at: float
    age_seconds: float
    hit: bool


class ResponseCache:
    """File-per-key JSON cache under a module-local, gitignored directory."""

    def __init__(self, directory: Path, ttl_seconds: int = MIN_TTL_SECONDS) -> None:
        if ttl_seconds < MIN_TTL_SECONDS:
            raise ValueError(f"cache ttl must be >= {MIN_TTL_SECONDS}s (24h); got {ttl_seconds}")
        self.directory = Path(directory)
        self.ttl_seconds = ttl_seconds

    def _path(self, key: str) -> Path:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]
        return self.directory / f"{digest}.json"

    def get(self, key: str) -> CacheEntry | None:
        path = self._path(key)
        try:
            blob = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        stored_at = float(blob.get("stored_at", 0))
        age = time.time() - stored_at
        if age > self.ttl_seconds:
            return None
        return CacheEntry(key=key, payload=blob.get("payload"), stored_at=stored_at, age_seconds=age, hit=True)

    def put(self, key: str, payload: Any) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self._path(key)
        blob = {"key": key, "stored_at": time.time(), "payload": payload}
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(blob, indent=2), encoding="utf-8")
        tmp.replace(path)
