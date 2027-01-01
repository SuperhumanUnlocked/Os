"""
---
Header_Standard: "V1.4"
Title: "Capability Store"
DocType: "Code"
CodeType: "Component"
System: "Os"
Component: "os_organism.EC.DeviceAgents"
FilePath: "os_organism/EC/device_agents/app/core/capability_store.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  Empirical capability memory for runtime failures. Keyed by image digest,
  profile, and model. Persisted as atomic JSON. Entries are bounded and
  auto-evicted when the store exceeds capacity.
DocID: "capability-store-2940-001"
Visibility: "Visible"
Calls: []
DependsOn:
  - "pip:pydantic"
Phase: "2.9.6.4"
---

Purpose: Failure memory that prevents re-launching known-bad parameter combos.
Design: ChatGPT (schema), Claude (implementation), Mirko (review).
Consensus: Option B — Router reports, Agent classifies and stores.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

logger = logging.getLogger("spark-agent.capability_store")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

STORE_VERSION = 1
DEFAULT_MAX_LOG_BYTES = 8 * 1024   # 8 KB per entry evidence tail
DEFAULT_MAX_ENTRIES = 100           # evict oldest beyond this

# An entry with this signature and this bare needle was matched on vLLM's
# INFO line "Using … attention backend …": a HARD block recorded for a
# healthy start. Genuine entries carry a specific needle ("no valid attention
# backend", kv-cache phrases) and are never touched.
_FALSE_ATTENTION_SIGNATURE = "NO_ATTENTION_BACKEND"
_FALSE_ATTENTION_PATTERN = "attention backend"
PURGE_BACKUP_SUFFIX = ".bak-bl174"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _utc_now_iso() -> str:
    """UTC timestamp without microseconds, Z-suffix."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    """Write JSON atomically: write to temp file, fsync, then rename."""
    _ensure_dir(path.parent)
    fd, tmp_path = tempfile.mkstemp(
        prefix=path.name + ".", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, str(path))
    finally:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except Exception:
            pass


def _truncate_log_tail(text: str, max_bytes: int) -> str:
    """Truncate to last max_bytes, aligned to line boundary."""
    if not text:
        return ""
    raw = text.encode("utf-8", errors="replace")
    if len(raw) <= max_bytes:
        return text
    truncated = raw[-max_bytes:]
    # Advance past partial first line to get a clean start
    nl = truncated.find(b"\n")
    if nl != -1 and nl < len(truncated) - 1:
        truncated = truncated[nl + 1:]
    return truncated.decode("utf-8", errors="replace")


# ---------------------------------------------------------------------------
# Pydantic Models (match Agent style)
# ---------------------------------------------------------------------------

class RuntimeIdentity(BaseModel):
    """Image + digest pair identifying a specific container build."""
    image: str
    image_digest: str = Field(default="", description="sha256:... from docker inspect")


class FailureRecord(BaseModel):
    """Classification result for a single failure event."""
    signature: str = Field(..., description="e.g. NO_ATTENTION_BACKEND")
    severity: Literal["HARD", "SOFT"] = Field(...)
    message: str = Field(default="")
    first_seen: str = Field(default="")
    last_seen: str = Field(default="")
    count: int = Field(default=1)


# ---------------------------------------------------------------------------
# Check Result (for Resolver Step 6b)
# ---------------------------------------------------------------------------

class StoreCheckResult(BaseModel):
    """Result of consulting the store before a launch."""
    blocked: bool = Field(default=False, description="HARD failure match → block launch")
    warned: bool = Field(default=False, description="SOFT failure match → warn but allow")
    signature: Optional[str] = Field(default=None)
    severity: Optional[str] = Field(default=None)
    message: Optional[str] = Field(default=None)
    count: int = Field(default=0, description="How often this combo failed before")


# ---------------------------------------------------------------------------
# Capability Store
# ---------------------------------------------------------------------------

class CapabilityStore:
    """
    Empirical capability memory, keyed by runtime digest + profile + model.
    Persisted as a single JSON file with atomic writes.

    Design principles:
    - Entries are bounded (oldest evicted when full)
    - Log tails are size-limited (no JSON bloat)
    - Digest change = stale entries (never matched, eventually evicted)
    - No manual editing — only written by /report-failure pipeline
    """

    def __init__(
        self,
        store_path: Optional[Path] = None,
        max_log_bytes: int = DEFAULT_MAX_LOG_BYTES,
        max_entries: int = DEFAULT_MAX_ENTRIES,
    ):
        self.store_path = store_path or self._default_path()
        self.max_log_bytes = max_log_bytes
        self.max_entries = max_entries

    @staticmethod
    def _default_path() -> Path:
        from . import profile_inventory as inventory

        path = Path.home() / ".cache" / "os_organism" / "capabilities" / "capability_store.json"
        if inventory.DEVELOPMENT:
            path = inventory._DEV_ROOT / "home" / ".cache" / "os_organism" / "capabilities" / path.name
            if path.resolve() != path or (path.exists() and path.stat().st_nlink != 1):
                raise PermissionError("Unsafe Development store")
        return path

    # ------------------------------------------------------------------
    # Load / Save
    # ------------------------------------------------------------------

    def read_only(self):
        """Fail closed on corrupt input. Verification cannot repair or quarantine."""
        self._strict_read = True
        return self

    def load(self) -> Dict[str, Any]:
        """Load store from disk. Returns empty store on missing/corrupt file."""
        if not self.store_path.exists():
            return self._empty_store()

        try:
            with self.store_path.open("r", encoding="utf-8") as f:
                data = json.load(f)

            if not isinstance(data, dict):
                raise ValueError("Store root is not a dict")
            if data.get("version") != STORE_VERSION:
                if getattr(self, "_strict_read", False):
                    raise ValueError("unexpected store version")
                logger.warning("Store version mismatch (got %s, want %s) — starting fresh",
                               data.get("version"), STORE_VERSION)
                return self._empty_store()
            if not isinstance(data.get("entries"), list):
                if getattr(self, "_strict_read", False):
                    raise ValueError("invalid capability entries")
                data["entries"] = []
            return data

        except Exception as e:
            if getattr(self, "_strict_read", False):
                raise
            logger.error("Corrupt capability store, backing up: %s", e)
            self._backup_corrupt()
            return self._empty_store()

    def save(self, data: Dict[str, Any]) -> None:
        """Save store atomically. Enforces version and timestamp."""
        data["version"] = STORE_VERSION
        data["updated_at"] = _utc_now_iso()
        _atomic_write_json(self.store_path, data)
        logger.info("Capability store saved (%d entries)", len(data.get("entries", [])))

    @staticmethod
    def _empty_store() -> Dict[str, Any]:
        return {"version": STORE_VERSION, "updated_at": _utc_now_iso(), "entries": []}

    def purge_false_attention_entries(self) -> int:
        """Remove HARD entries recorded on a false attention-backend match.

        Reads the file itself rather than through load(): load() answers an
        unreadable file with an EMPTY store, and saving that would erase every
        genuine entry. An unreadable or unexpected file is therefore left
        exactly as it is. The original bytes are kept once, beside the store,
        before the first rewrite. Returns the number of entries removed.
        """
        path = self.store_path
        if not path.exists():
            return 0
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            logger.warning("Capability store unreadable, purge skipped: %s", e)
            return 0
        if (
            not isinstance(data, dict)
            or data.get("version") != STORE_VERSION
            or not isinstance(data.get("entries"), list)
        ):
            logger.warning("Capability store has an unexpected shape, purge skipped")
            return 0

        entries = data["entries"]
        kept = [e for e in entries if not self._is_false_attention_entry(e)]
        removed = len(entries) - len(kept)
        if removed == 0:
            return 0

        backup = path.with_name(path.name + PURGE_BACKUP_SUFFIX)
        try:
            if not backup.exists():
                shutil.copy2(path, backup)
            data["entries"] = kept
            self.save(data)
        except OSError as e:
            logger.warning("Capability store purge could not be written: %s", e)
            return 0
        return removed

    @staticmethod
    def _is_false_attention_entry(entry: Any) -> bool:
        if not isinstance(entry, dict):
            return False
        failure = entry.get("failure") or {}
        evidence = entry.get("evidence") or {}
        return (
            isinstance(failure, dict)
            and isinstance(evidence, dict)
            and failure.get("signature") == _FALSE_ATTENTION_SIGNATURE
            and evidence.get("matched_pattern") == _FALSE_ATTENTION_PATTERN
        )

    def _backup_corrupt(self) -> None:
        """Move corrupt store to .corrupt.YYYYMMDDHHMMSS backup."""
        try:
            ts = datetime.now().strftime("%Y%m%d%H%M%S")
            backup = self.store_path.with_suffix(f".json.corrupt.{ts}")
            _ensure_dir(self.store_path.parent)
            shutil.copy2(self.store_path, backup)
            logger.info("Corrupt store backed up to %s", backup)
        except Exception as e:
            logger.warning("Could not backup corrupt store: %s", e)

    # ------------------------------------------------------------------
    # Entry key extraction
    # ------------------------------------------------------------------

    @staticmethod
    def _entry_key(entry: Dict[str, Any]) -> Tuple[str, str, str]:
        """Extract (profile, digest, model) triple from an entry."""
        profile = str(entry.get("profile", ""))
        runtime = entry.get("runtime") or {}
        digest = str(runtime.get("image_digest", ""))
        model = str(entry.get("model", ""))
        return profile, digest, model

    @staticmethod
    def _params_match(
        stored: Dict[str, Any], candidate: Dict[str, Any], fields: List[str]
    ) -> bool:
        """Check if specific param fields match between stored and candidate."""
        return all(stored.get(f) == candidate.get(f) for f in fields)

    # ------------------------------------------------------------------
    # Eviction
    # ------------------------------------------------------------------

    def _evict_oldest(self, entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Remove oldest entries (by last_seen) if over capacity."""
        if len(entries) <= self.max_entries:
            return entries

        # Sort by last_seen ascending (oldest first), then drop from front
        entries.sort(key=lambda e: e.get("failure", {}).get("last_seen", ""))
        evict_count = len(entries) - self.max_entries
        evicted = entries[:evict_count]
        for ev in evicted:
            logger.info("Evicting stale entry: %s / %s",
                        ev.get("profile"), ev.get("failure", {}).get("signature"))
        return entries[evict_count:]

    # ------------------------------------------------------------------
    # Upsert (write path — called by /report-failure)
    # ------------------------------------------------------------------

    def upsert_failure(
        self,
        *,
        profile: str,
        runtime: RuntimeIdentity,
        model: str,
        effective_params: Dict[str, Any],
        signature: str,
        severity: Literal["HARD", "SOFT"],
        message: str,
        evidence: Dict[str, Any],
        match_fields: List[str],
    ) -> None:
        """
        Insert or update a failure entry.

        match_fields: which effective_params constitute "same combo".
        Example: ["kv_cache_dtype", "dtype", "quantization"] for NO_ATTENTION_BACKEND.
        """
        data = self.load()
        entries: List[Dict[str, Any]] = data.get("entries", [])
        now = _utc_now_iso()

        # Sanitize evidence log tail
        if "log_excerpt_tail" in evidence and isinstance(evidence["log_excerpt_tail"], str):
            evidence["log_excerpt_tail"] = _truncate_log_tail(
                evidence["log_excerpt_tail"], self.max_log_bytes
            )

        # Try to find existing entry with same key + signature + param combo
        for entry in entries:
            p, d, m = self._entry_key(entry)
            if p != profile or d != runtime.image_digest or m != model:
                continue
            if str(entry.get("failure", {}).get("signature", "")) != signature:
                continue
            if not self._params_match(
                entry.get("effective_params") or {}, effective_params, match_fields
            ):
                continue

            # Update existing entry
            failure = entry.get("failure") or {}
            failure["severity"] = severity
            failure["message"] = message
            failure["last_seen"] = now
            failure["count"] = int(failure.get("count", 1)) + 1
            entry["failure"] = failure
            entry["evidence"] = evidence
            entry["effective_params"] = effective_params
            entry["runtime"] = runtime.model_dump()
            entry["match_fields"] = match_fields or entry.get("match_fields", [])

            logger.info("Updated failure entry: %s / %s (count=%d)",
                        profile, signature, failure["count"])
            self.save(data)
            return

        # --- Severity dominance guard ---
        # A SOFT entry must never shadow an existing HARD entry for the same
        # (profile, digest, model) with overlapping param values.
        # Instead: bump count on the HARD entry, skip SOFT insert.
        if severity == "SOFT":
            for entry in entries:
                p, d, m = self._entry_key(entry)
                if p != profile or d != runtime.image_digest or m != model:
                    continue
                if entry.get("failure", {}).get("severity") != "HARD":
                    continue
                hard_mf = entry.get("match_fields") or []
                hard_params = entry.get("effective_params") or {}
                common_fields = [f for f in match_fields if f in hard_mf]
                if common_fields and self._params_match(hard_params, effective_params, common_fields):
                    logger.info(
                        "Severity guard: suppressing SOFT %s — HARD %s already covers same params",
                        signature, entry.get("failure", {}).get("signature"),
                    )
                    failure = entry.get("failure") or {}
                    failure["last_seen"] = now
                    failure["count"] = int(failure.get("count", 1)) + 1
                    entry["failure"] = failure
                    self.save(data)
                    return

        # Insert new entry
        new_entry = {
            "profile": profile,
            "runtime": runtime.model_dump(),
            "model": model,
            "effective_params": effective_params,
            "failure": {
                "signature": signature,
                "severity": severity,
                "message": message,
                "first_seen": now,
                "last_seen": now,
                "count": 1,
            },
            "evidence": evidence,
            "match_fields": match_fields or [],
        }
        entries.append(new_entry)

        # Evict if over capacity
        data["entries"] = self._evict_oldest(entries)

        logger.info("New failure entry: %s / %s / %s", profile, signature, severity)
        self.save(data)

    # ------------------------------------------------------------------
    # Query (read path — called by Resolver Step 6b)
    # ------------------------------------------------------------------

    def find_failures(
        self,
        *,
        profile: str,
        runtime_digest: str,
        model: str,
        effective_params: Optional[Dict[str, Any]] = None,
        match_fields: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Find all failure entries matching the given key + optional param filter."""
        data = self.load()
        results: List[Dict[str, Any]] = []

        for entry in data.get("entries", []):
            p, d, m = self._entry_key(entry)
            if p != profile or d != runtime_digest or m != model:
                continue
            if effective_params:
                # Caller's match_fields override; fall back to entry's stored fields
                mf = match_fields or entry.get("match_fields")
                if mf:
                    if not self._params_match(
                        entry.get("effective_params") or {},
                        effective_params,
                        mf,
                    ):
                        continue
                else:
                    # No match_fields anywhere — skip (safe: avoid false positives)
                    continue
            results.append(entry)

        return results

    def check_before_launch(
        self,
        *,
        profile: str,
        runtime_digest: str,
        model: str,
        effective_params: Dict[str, Any],
        match_fields: Optional[List[str]] = None,
    ) -> StoreCheckResult:
        """
        Resolver Step 6b: Check store for known failures before launching.

        Returns StoreCheckResult with blocked=True for HARD, warned=True for SOFT.
        If multiple matches exist, the highest severity wins.
        """
        matches = self.find_failures(
            profile=profile,
            runtime_digest=runtime_digest,
            model=model,
            effective_params=effective_params,
            match_fields=match_fields,
        )

        if not matches:
            return StoreCheckResult()

        # Highest severity wins (HARD > SOFT)
        hard = [m for m in matches if m.get("failure", {}).get("severity") == "HARD"]
        if hard:
            f = hard[0]["failure"]
            return StoreCheckResult(
                blocked=True,
                signature=f.get("signature"),
                severity="HARD",
                message=f.get("message", ""),
                count=f.get("count", 1),
            )

        soft = [m for m in matches if m.get("failure", {}).get("severity") == "SOFT"]
        if soft:
            f = soft[0]["failure"]
            return StoreCheckResult(
                warned=True,
                signature=f.get("signature"),
                severity="SOFT",
                message=f.get("message", ""),
                count=f.get("count", 1),
            )

        return StoreCheckResult()

    # ------------------------------------------------------------------
    # Dropdown Filter (read path — called by Resolver Step 9.5)
    # ------------------------------------------------------------------

    def get_hard_blocked_values(
        self,
        *,
        profile: str,
        runtime_digest: str,
        model: str,
        field: str,
    ) -> set:
        """
        Collect HARD-blocked values for a single dropdown field.

        Iterates entries matching profile + digest + model, filters for
        HARD severity, checks field ∈ entry.match_fields (no cross-blocking),
        and collects effective_params[field] values.

        Used by Step 9.5 to remove known-bad options from ui_schema dropdowns.

        Args:
            profile: Profile ID (e.g. "vllm-qwen32b-nvfp4")
            runtime_digest: Image digest (sha256:...)
            model: Model name
            field: Which parameter field to check (e.g. "kv_cache_dtype")

        Returns:
            set[str] of blocked values, empty if no matches.
        """
        data = self.load()
        blocked: set = set()

        for entry in data.get("entries", []):
            p, d, m = self._entry_key(entry)
            if p != profile or d != runtime_digest or m != model:
                continue

            failure = entry.get("failure", {})
            if failure.get("severity") != "HARD":
                continue

            entry_match_fields = entry.get("match_fields") or []
            if field not in entry_match_fields:
                continue

            val = (entry.get("effective_params") or {}).get(field)
            if val is not None:
                blocked.add(str(val))

        return blocked
