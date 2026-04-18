# ---
# Header_Standard: "V1.4"
# Title: "BL-032 AP-a2 One-Shot Migration"
# DocType: "Code"
# CodeType: "Script"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/migrate_bl032.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "One-shot migration from models+runtime_instances to profiles+devices schema (WP_BL-032 AP-a2)."
# DocID: "d3e4f5a6b7c8901234567890123def01"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry.store", "Gepetto.EC.Registry.models"]
# DependsOn: ["pyyaml"]
# ---
"""
BL-032 AP-a2 — Big-Bang Migration Script.

One-shot migration from the legacy models + runtime_instances schema
to the unified profiles + devices schema (WP_BL-032 v1.2.1 §3 AP-a2,
Design v1.2.1 §9).

Usage:
    python -m Gepetto.EC.registry.migrate_bl032 --device-host 192.168.50.151
    python -m Gepetto.EC.registry.migrate_bl032 --device-host 192.168.50.151 --dry-run

Properties:
    - Transactional: DB unchanged on any failure (rolls back automatically).
    - Idempotent: re-running on schema_version=2 is a no-op.
    - Backed up: registry.db copied to registry.db.pre-bl032.bak before mutations.
    - Hard-verified: 8 post-migration checks before commit.

This is a one-shot script — not part of the build chain, not imported by
runtime code. It is kept in the repo for auditability and re-use if the
branch is ever replayed against a fresh DB copy.
"""
from __future__ import annotations

import argparse
import json
import re
import shlex
import shutil
import sqlite3
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import yaml

from Gepetto.EC.registry.store import (
    PROFILE_ALIAS_REGEX,
    RegistryStore,
    _now_iso,
)


# =====================================================================
# CONSTANTS
# =====================================================================

DEFAULT_DB_PATH = Path(__file__).parent / "data" / "registry.db"
BACKUP_SUFFIX = ".pre-bl032.bak"

# The legacy `device` column in runtime_instances — all 22 rows must
# equal this string before migration proceeds.
LEGACY_DEVICE_VALUE = "spark"

# The new device_id that replaces the legacy device string.
NEW_DEVICE_ID = "local2"
NEW_DEVICE_DISPLAY_NAME = "DGX Spark"
NEW_DEVICE_AGENT_PORT = 8000
NEW_DEVICE_TYPE = "remote"

# Schema-version bump (Design §9 Schritt 10).
OLD_SCHEMA_VERSION = 1
NEW_SCHEMA_VERSION = 2

# Legacy config paths (relative to repo root).
EXEC_PROFILES_PATH = Path("Gepetto/EC/workerbee/profiles/execution_profiles.yaml")
WORKER_GOV_PATH = Path("Gepetto/MK/policies/worker_governance.yaml")

# Normative alias map — Design v1.2.1 §Anlage A.
# Maps model_handle → model_alias. profile_alias is built as
# f"{device_id}.{runtime}.{model_alias}[.{quant_suffix}]".
# Quant suffix is auto-derived from models.quantization ONLY on collision.
#
# Convention: Major version is preserved in model_alias (Qwen 2.5 ≠ Qwen 3,
# Llama 3.1 ≠ 3.3 ≠ 4). This is deliberate — prevents semantic mixing of
# generations under one UI grouping.
MODEL_ALIAS_OVERRIDES: dict[str, str] = {
    # Ollama (6) — chat-only runtimes.
    "deepseek-coder-v2:16b":                       "dscoderv216b",
    "deepseek-r1:32b":                             "dsr132b",
    "deepseek-r1:70b":                             "dsr170b",
    "qwen2.5:32b":                                 "qwen2532b",
    "qwen2.5:72b-instruct":                        "qwen2572b",
    "qwen3-coder:30b":                             "qwen3coder30b",

    # TensorRT (6).
    "openai/gpt-oss-120b":                         "gptoss120b",
    "nvidia/Llama-4-Scout-17B-16E-Instruct-FP4":   "llama4scout17b",
    "nvidia/Llama-3.3-70B-Instruct-FP4":           "llama3370b",
    "nvidia/Phi-4-reasoning-plus-FP4":             "phi4reasoning",
    "nvidia/Qwen3-30B-A3B-FP4":                    "qwen330ba3b",
    "nvidia/Qwen3-32B-FP4":                        "qwen332b",

    # vLLM (10) — gpt-oss-120b shared above (same handle, different runtime).
    "openai/gpt-oss-20b":                          "gptoss20b",
    "nvidia/Llama-3.3-70B-Instruct-NVFP4":         "llama3370b",
    "nvidia/Llama-3.1-8B-Instruct-NVFP4":          "llama318b",
    "nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-FP8":   "nemotron3nano30b",
    "nvidia/Phi-4-reasoning-plus-NVFP4":           "phi4reasoning",
    "nvidia/Qwen3-14B-NVFP4":                      "qwen314b",
    "nvidia/Qwen3-32B-NVFP4":                      "qwen332b",
    "nvidia/Qwen3-8B-NVFP4":                       "qwen38b",  # collision → 4-level
    "nvidia/Qwen3-8B-FP8":                         "qwen38b",  # collision → 4-level
}

# Standard context-length tiers for UI dropdown. Used to build
# context_allowed_json from the runtime's --max-model-len limit
# (Design v1.2.1 §3.2, clarified by Chat-2 feedback).
STANDARD_CONTEXT_TIERS = [2048, 4096, 8192, 16384, 32768, 65536, 131072]

# Runtime name normalization — one-shot alignment at migration time.
# Background: the legacy `runtime_instances.runtime` column used the long
# form 'tensorrt', but every other artifact in the project (legacy PKs
# like 'trt-qwen32b-fp4', Shell-Script filenames on Spark, Design
# §Anlage A) uses the short 'trt' form. AP-a2 aligns the DB on the
# dominant convention. Applied to both profiles.runtime and to the
# second-level segment of profile_alias.
#
# If an external consumer (Spark Agent YAML resolver, or similar) still
# expects the literal 'tensorrt' after AP-c3/c7 E2E testing, revisit here
# — that would require either reverting or extending this map.
RUNTIME_ALIAS_MAP: dict[str, str] = {
    "tensorrt": "trt",
}


# DDL for the new runtime_instances shape (Design §2.3). Used in the
# table-swap phase (§9 Schritt 8-9).
NEW_INSTANCE_SCHEMA_DDL = """
CREATE TABLE runtime_instances_new (
    profile_id          INTEGER PRIMARY KEY
                        REFERENCES profiles(profile_id) ON DELETE RESTRICT,
    last_updated        TEXT NOT NULL,
    registered_at       TEXT NOT NULL,
    container_name      TEXT,
    runtime_version     TEXT,
    endpoint            TEXT,
    health_url          TEXT,
    warmup_prompt       TEXT DEFAULT 'Hi',
    warmup_max_tokens   INTEGER DEFAULT 8,
    warmup_timeout_sec  INTEGER DEFAULT 30,
    agent_spec          TEXT,
    runtime_status      TEXT DEFAULT 'idle'
);
"""


# =====================================================================
# ALIAS DERIVATION
# =====================================================================


def derive_model_alias_heuristic(handle: str) -> str:
    """Fallback heuristic per Design v1.2.1 §4.3.

    Used ONLY when handle is absent from MODEL_ALIAS_OVERRIDES.
    The override map is primary for all 22 live-DB entries; this
    heuristic covers future clean HF-style names.
    """
    name = handle.split("/")[-1]
    # Strip quantization suffix at end of name, case-insensitive.
    name = re.sub(
        r"-(NVFP4|FP8|FP4|W8A8|GPTQ|AWQ|Q\d_K_M|native)\Z",
        "",
        name,
        flags=re.I,
    )
    # Lowercase + strip separators (hyphens, dots, colons).
    name = name.replace("-", "").replace(".", "").replace(":", "").lower()
    return name


def resolve_model_alias(handle: str) -> str:
    """Override map first, heuristic as fallback."""
    if handle in MODEL_ALIAS_OVERRIDES:
        return MODEL_ALIAS_OVERRIDES[handle]
    return derive_model_alias_heuristic(handle)


def quant_suffix_from_quantization(quantization: str | None) -> str | None:
    """Extract a lowercase 4th-level suffix for colliding aliases.

    Examples: "NVFP4" → "nvfp4", "FP8" → "fp8".
    Returns None for non-quantized rows (Ollama native, NULL).
    """
    if not quantization:
        return None
    if quantization.lower() == "native":
        return None
    suffix = re.sub(r"[^a-z0-9]", "", quantization.lower())
    return suffix or None


def build_profile_alias(
    device_id: str,
    runtime: str,
    model_alias: str,
    quant_suffix: str | None = None,
) -> str:
    """Construct and validate a profile_alias per §2.1a format."""
    if quant_suffix:
        alias = f"{device_id}.{runtime}.{model_alias}.{quant_suffix}"
    else:
        alias = f"{device_id}.{runtime}.{model_alias}"
    if not PROFILE_ALIAS_REGEX.match(alias):
        raise ValueError(
            f"Generated alias violates PROFILE_ALIAS_REGEX: {alias!r}"
        )
    return alias


def normalize_runtime(runtime: str) -> str:
    """Map legacy runtime values to the canonical project convention.

    Applied in build_candidate() — affects both profiles.runtime (DB
    column) and the second-level segment of profile_alias (via
    resolve_aliases() which reads c["runtime"]). See RUNTIME_ALIAS_MAP.
    """
    return RUNTIME_ALIAS_MAP.get(runtime, runtime)


# =====================================================================
# FIELD TRANSFORMATIONS
# (per the 5 Chat-2 design decisions + 2 corrections)
# =====================================================================


def parse_vllm_flags(flags_list: list[str] | None) -> list[str]:
    """Decision #1: embedded-spaces-per-entry → subprocess-style array.

    YAML form:  ["--tool-call-parser hermes", "--max-model-len 32768"]
    Output:     ["--tool-call-parser", "hermes", "--max-model-len", "32768"]

    Uses shlex.split for robust handling of quoted values — not str.split()
    which is fragile on any non-trivial flag.
    """
    if not flags_list:
        return []
    result: list[str] = []
    for entry in flags_list:
        result.extend(shlex.split(entry))
    return result


def parse_quirks_list(quirks_list: list[str] | None) -> dict[str, str]:
    """Decision #2: list of 'key: value' strings → dict with snake_case keys.

    YAML form:  ["slow: ~10 t/s", "fp8_native: no override needed"]
    Output:     {"slow": "~10 t/s", "fp8_native": "no override needed"}

    Keys are normalized: spaces and hyphens become underscores, lowercased.
    Flag-style entries without ':' become {key: ""}.
    """
    if not quirks_list:
        return {}
    result: dict[str, str] = {}
    for entry in quirks_list:
        if ":" in entry:
            key_raw, value = entry.split(":", 1)
            key = re.sub(r"[\s\-]+", "_", key_raw.strip()).lower()
            result[key] = value.strip()
        else:
            key = re.sub(r"[\s\-]+", "_", entry.strip()).lower()
            result[key] = ""
    return result


def extract_max_model_len(cli_flags: list[str]) -> int | None:
    """Extract the --max-model-len integer from a subprocess-style flag list.

    Returns None if the flag is absent or malformed.
    """
    for i, flag in enumerate(cli_flags):
        if flag == "--max-model-len" and i + 1 < len(cli_flags):
            try:
                return int(cli_flags[i + 1])
            except ValueError:
                return None
    return None


def derive_context_allowed(
    cli_flags: list[str],
    gov_context_limit: int | None,
) -> list[int]:
    """Decision #3 (corrected): UI tier list from runtime primary source.

    Primary: --max-model-len from the runtime's vllm_flags (technical truth).
    Fallback: worker_governance.context_limit, for profiles without a
              runtime flag (Ollama, TRT without an exec-profile entry).

    Output: all STANDARD_CONTEXT_TIERS ≤ limit, PLUS the limit itself if
    it's a non-standard value not already in the tiers. Returns [] if no
    limit is available from any source.
    """
    limit = extract_max_model_len(cli_flags)
    if limit is None:
        limit = gov_context_limit
    if limit is None:
        return []
    tiers = [t for t in STANDARD_CONTEXT_TIERS if t <= limit]
    if limit not in tiers:
        tiers.append(limit)
    return sorted(tiers)


def derive_capabilities(existing_caps_json: str | None) -> dict[str, bool | None]:
    """Decision #5: triple-state dict built from legacy capabilities JSON.

    Legacy schema stores {"tools": bool} (from Ollama sync or manual seed).
    New schema (Design §3.3) is triple-state: True = verified positive,
    False = verified negative, None = not yet evaluated.

    tools:     copied from existing (bool, or None if key absent)
    reasoning, streaming, vision: all None — Epoptis will fill these
                                  in later via automated evaluation.
    """
    existing: dict[str, Any] = {}
    if existing_caps_json:
        try:
            existing = json.loads(existing_caps_json)
        except json.JSONDecodeError:
            existing = {}
    return {
        "tools":     existing.get("tools"),
        "reasoning": None,
        "streaming": None,
        "vision":    None,
    }


def derive_worker_capable(
    capabilities: dict[str, bool | None],
    gov_entry: dict | None,
) -> bool:
    """Decision #4: fail-closed worker_capable flag.

    Truth table:
      capabilities.tools is True   AND
      gov_entry is not None         AND
      gov_entry.status != 'paused'
                                    → True
      anything else                 → False

    IMPORTANT edge case — 'qwen2.5:32b' appears in worker_governance.yaml
    but has tools=False in the DB (Ollama chat-only). The fail-closed
    rule correctly returns False: capability tech wins over governance
    presence. Prevents silent worker routing of chat-only models.
    """
    if capabilities.get("tools") is not True:
        return False
    if gov_entry is None:
        return False
    status = str(gov_entry.get("status", "")).lower()
    if status == "paused":
        return False
    return True


# =====================================================================
# CANDIDATE BUILDING
# =====================================================================


def build_candidate(
    ri_row: sqlite3.Row,
    model_row: sqlite3.Row,
    exec_profiles: dict[str, dict],
    worker_gov: dict[str, dict],
    device_id: str,
) -> dict:
    """Transform a (runtime_instance, model) pair into a profile candidate.

    The returned dict is JSON-serialized column-ready for INSERT.
    profile_alias is added later by resolve_aliases().
    """
    handle = ri_row["model_id"]
    exec_entry = exec_profiles.get(handle, {})
    gov_entry = worker_gov.get(handle)  # may be None

    cli_flags = parse_vllm_flags(exec_entry.get("vllm_flags"))
    capabilities = derive_capabilities(ri_row["capabilities"])
    gov_limit = gov_entry.get("context_limit") if gov_entry else None

    return {
        # Bookkeeping (stripped before INSERT).
        "_ri_pk":        ri_row["runtime_profile_id"],
        "_quantization": model_row["quantization"],

        # Identity.
        "device_id":    device_id,
        "model_alias":  resolve_model_alias(handle),
        "model_handle": handle,
        "runtime":      normalize_runtime(ri_row["runtime"]),

        # Scraped (would come from script headers in AP-b3; here from
        # legacy exec_profiles.yaml + runtime_instances).
        "container_image": ri_row["container_image"],
        "port":            ri_row["port"],
        "cli_flags_json":  json.dumps(cli_flags),

        # Authored.
        "display_name":          model_row["display_name"],
        "fc_parser":             exec_entry.get("parser"),
        "max_tokens_default":    gov_entry.get("max_tokens") if gov_entry else None,
        "context_allowed_json":  json.dumps(
            derive_context_allowed(cli_flags, gov_limit)
        ),
        "capabilities_json":     json.dumps(capabilities),
        "worker_capable":        derive_worker_capable(capabilities, gov_entry),
        "chat_template":         exec_entry.get("chat_template"),
        "reasoning_parser":      exec_entry.get("reasoning_parser"),
        "quirks_json":           json.dumps(
            parse_quirks_list(exec_entry.get("quirks"))
        ),
    }


def resolve_aliases(candidates: list[dict]) -> list[dict]:
    """Generate profile_alias for each candidate, detecting collisions.

    Algorithm (Design §4.2):
      1. Build 3-level alias for each candidate.
      2. Count occurrences — identical 3-level → collision.
      3. For all collision members, append quant_suffix as 4th level.
      4. Re-check global uniqueness; hard-fail if still colliding.
    """
    # Step 1.
    for c in candidates:
        c["_alias_3lvl"] = build_profile_alias(
            c["device_id"], c["runtime"], c["model_alias"]
        )

    # Step 2.
    alias_count = Counter(c["_alias_3lvl"] for c in candidates)

    # Step 3.
    for c in candidates:
        if alias_count[c["_alias_3lvl"]] > 1:
            quant = quant_suffix_from_quantization(c["_quantization"])
            if quant is None:
                raise RuntimeError(
                    f"Alias collision on {c['_alias_3lvl']!r} for model "
                    f"{c['model_handle']!r}, but no quantization info "
                    f"available to build 4-level alias. Add an override "
                    f"to MODEL_ALIAS_OVERRIDES or fix the models row."
                )
            c["profile_alias"] = build_profile_alias(
                c["device_id"], c["runtime"], c["model_alias"], quant
            )
        else:
            c["profile_alias"] = c["_alias_3lvl"]

    # Step 4.
    final_aliases = [c["profile_alias"] for c in candidates]
    dups = [a for a, n in Counter(final_aliases).items() if n > 1]
    if dups:
        raise RuntimeError(
            f"Alias uniqueness violated even after quant-suffix: {dups}"
        )

    return candidates


# =====================================================================
# MIGRATION PHASES
# =====================================================================


def preflight(store: RegistryStore) -> dict:
    """Consistency-based preflight. No magic row-count matching.

    Raises RuntimeError on any failed check.
    Returns a dict of counts for the summary.
    """
    schema_version = store.get_schema_version()
    if schema_version != OLD_SCHEMA_VERSION:
        raise RuntimeError(
            f"Schema version is {schema_version}, expected "
            f"{OLD_SCHEMA_VERSION}. Migration already applied or DB corrupt."
        )

    if store.count_devices() != 0:
        raise RuntimeError(
            "devices table is not empty — migration already started?"
        )
    if store.count_profiles() != 0:
        raise RuntimeError(
            "profiles table is not empty — migration already started?"
        )

    n_instances = store.count_instances()
    if n_instances == 0:
        raise RuntimeError("runtime_instances is empty — nothing to migrate")

    # All legacy instances must belong to a single legacy device.
    cur = store.connection.execute(
        "SELECT DISTINCT device FROM runtime_instances"
    )
    devices = sorted(r[0] for r in cur.fetchall())
    if devices != [LEGACY_DEVICE_VALUE]:
        raise RuntimeError(
            f"Expected all instances on device={LEGACY_DEVICE_VALUE!r}, "
            f"found: {devices}. Manual cleanup required before migration."
        )

    # FK enforcement must be ON, else RESTRICT is a paper promise.
    cur = store.connection.execute("PRAGMA foreign_keys")
    if cur.fetchone()[0] != 1:
        raise RuntimeError(
            "PRAGMA foreign_keys is OFF — enable before migration"
        )

    return {
        "n_instances": n_instances,
        "n_models":    store.count_models(),
    }


def backup_db(db_path: Path) -> Path:
    """Copy registry.db → registry.db.pre-bl032.bak (atomic per OS)."""
    backup = db_path.with_suffix(db_path.suffix + BACKUP_SUFFIX)
    shutil.copy2(db_path, backup)
    return backup


def load_legacy_configs(repo_root: Path) -> tuple[dict, dict]:
    """Load the two legacy YAML configs that feed the migration."""
    exec_path = repo_root / EXEC_PROFILES_PATH
    gov_path = repo_root / WORKER_GOV_PATH

    if not exec_path.exists():
        raise FileNotFoundError(f"execution_profiles.yaml missing: {exec_path}")
    if not gov_path.exists():
        raise FileNotFoundError(f"worker_governance.yaml missing: {gov_path}")

    with open(exec_path, "r", encoding="utf-8") as f:
        exec_doc = yaml.safe_load(f) or {}
    with open(gov_path, "r", encoding="utf-8") as f:
        gov_doc = yaml.safe_load(f) or {}

    return (
        exec_doc.get("execution_profiles", {}) or {},
        gov_doc.get("worker_governance", {}) or {},
    )


def verify_migration(
    store: RegistryStore,
    expected_profiles: int,
    expected_device_host: str,
) -> None:
    """9 hard post-migration checks. Any failure → raise → transaction rollback.

    Per Design §9 Schritt 12 + Chat-2 hardening (incl. device-row check).
    """
    conn = store.connection

    # 1. Schema version bumped.
    sv = store.get_schema_version()
    if sv != NEW_SCHEMA_VERSION:
        raise RuntimeError(
            f"Verify 1/9: schema_version={sv}, expected {NEW_SCHEMA_VERSION}"
        )

    # 2. Old `models` table is gone.
    if store.table_exists("models"):
        raise RuntimeError("Verify 2/9: 'models' table still exists")

    # 3. New runtime_instances shape: profile_id is PK, old columns gone.
    cur = conn.execute("PRAGMA table_info(runtime_instances)")
    cols = {r["name"]: r for r in cur.fetchall()}
    if "profile_id" not in cols or cols["profile_id"]["pk"] != 1:
        raise RuntimeError(
            "Verify 3/9: runtime_instances.profile_id is not PK"
        )
    for forbidden in ("model_id", "runtime_profile_id"):
        if forbidden in cols:
            raise RuntimeError(
                f"Verify 3/9: legacy column {forbidden!r} still present"
            )

    # 4. profiles count matches candidates.
    actual = store.count_profiles()
    if actual != expected_profiles:
        raise RuntimeError(
            f"Verify 4/9: profiles count={actual}, expected {expected_profiles}"
        )

    # 5. Every runtime_instance.profile_id resolves to a profiles row.
    # Defence-in-depth: PRAGMA foreign_key_check (Check 6) catches FK
    # violations at the SQLite level, but this explicit LEFT JOIN gives
    # a precise count if it ever fails — more actionable diagnostics.
    cur = conn.execute(
        "SELECT COUNT(*) FROM runtime_instances ri "
        "LEFT JOIN profiles p ON ri.profile_id = p.profile_id "
        "WHERE p.profile_id IS NULL"
    )
    orphans = cur.fetchone()[0]
    if orphans:
        raise RuntimeError(
            f"Verify 5/9: {orphans} runtime_instances have unresolved profile_id"
        )

    # 6. SQLite's own FK integrity check.
    cur = conn.execute("PRAGMA foreign_key_check")
    fk_errors = cur.fetchall()
    if fk_errors:
        raise RuntimeError(
            f"Verify 6/9: PRAGMA foreign_key_check failed: {fk_errors}"
        )

    # 7. No duplicate profile_alias (UNIQUE constraint backstop).
    cur = conn.execute(
        "SELECT profile_alias FROM profiles "
        "GROUP BY profile_alias HAVING COUNT(*) > 1"
    )
    dups = [r["profile_alias"] for r in cur.fetchall()]
    if dups:
        raise RuntimeError(f"Verify 7/9: duplicate profile_alias: {dups}")

    # 8. worker_capable=True implies capabilities.tools=True.
    cur = conn.execute(
        "SELECT profile_alias, capabilities_json FROM profiles "
        "WHERE worker_capable = 1"
    )
    for row in cur.fetchall():
        caps = json.loads(row["capabilities_json"])
        if caps.get("tools") is not True:
            raise RuntimeError(
                f"Verify 8/9: profile {row['profile_alias']!r} has "
                f"worker_capable=True but capabilities.tools="
                f"{caps.get('tools')!r}"
            )

    # 9. Device row: exactly one, matching CLI input, correct type.
    devices = conn.execute(
        "SELECT device_id, host, type FROM devices"
    ).fetchall()
    if len(devices) != 1:
        raise RuntimeError(
            f"Verify 9/9: expected 1 device row, found {len(devices)}"
        )
    d = devices[0]
    if d["device_id"] != NEW_DEVICE_ID:
        raise RuntimeError(
            f"Verify 9/9: device_id={d['device_id']!r}, "
            f"expected {NEW_DEVICE_ID!r}"
        )
    if d["host"] != expected_device_host:
        raise RuntimeError(
            f"Verify 9/9: device host={d['host']!r}, "
            f"expected {expected_device_host!r} (from --device-host)"
        )
    if d["type"] != NEW_DEVICE_TYPE:
        raise RuntimeError(
            f"Verify 9/9: device type={d['type']!r}, "
            f"expected {NEW_DEVICE_TYPE!r}"
        )


# =====================================================================
# MAIN
# =====================================================================


def run_migration(
    db_path: Path,
    device_host: str,
    repo_root: Path,
    dry_run: bool = False,
    skip_backup: bool = False,
) -> int:
    """Migration entry. Returns exit code (0=success, non-zero=failure)."""
    print(f"[bl032] DB: {db_path}")
    store = RegistryStore(db_path)

    # Preflight.
    print("[bl032] Preflight checks...")
    counts = preflight(store)
    print(f"         models={counts['n_models']}  instances={counts['n_instances']}")

    # Backup (unless dry-run or explicitly skipped for tests).
    backup_path: Path | None = None
    if dry_run:
        print("[bl032] Skipping backup (dry-run)")
    elif skip_backup:
        print("[bl032] Skipping backup (--skip-backup)")
    else:
        backup_path = backup_db(db_path)
        print(f"[bl032] Backup created: {backup_path}")

    # Load legacy YAMLs.
    print("[bl032] Loading legacy configs...")
    exec_profiles, worker_gov = load_legacy_configs(repo_root)
    print(
        f"         execution_profiles={len(exec_profiles)}  "
        f"worker_governance={len(worker_gov)}"
    )

    # Build candidates.
    print("[bl032] Building profile candidates...")
    conn = store.connection
    ri_rows = conn.execute(
        "SELECT * FROM runtime_instances ORDER BY runtime_profile_id"
    ).fetchall()

    candidates: list[dict] = []
    for ri in ri_rows:
        model = conn.execute(
            "SELECT * FROM models WHERE model_id = ?", (ri["model_id"],)
        ).fetchone()
        if model is None:
            raise RuntimeError(
                f"Instance {ri['runtime_profile_id']!r} references "
                f"orphaned model_id={ri['model_id']!r}"
            )
        candidates.append(
            build_candidate(
                ri, model, exec_profiles, worker_gov, device_id=NEW_DEVICE_ID
            )
        )

    # Resolve aliases (collision-safe).
    print("[bl032] Resolving aliases...")
    candidates = resolve_aliases(candidates)
    n_4lvl = sum(1 for c in candidates if c["profile_alias"].count(".") == 3)
    print(f"         total={len(candidates)}  quant_suffixed={n_4lvl}")

    # Dry-run path: report plan, exit.
    if dry_run:
        print("\n[bl032] DRY RUN — planned profile_alias assignments:")
        for c in sorted(candidates, key=lambda x: x["profile_alias"]):
            print(
                f"  {c['_ri_pk']:<40} → {c['profile_alias']:<45} "
                f"worker_capable={c['worker_capable']}"
            )
        print("\n[bl032] No changes written. Exit 0.")
        store.close()
        return 0

    # Live migration: single transaction, verify, commit-or-rollback.
    print("[bl032] Beginning transaction...")
    now = _now_iso()
    ri_to_profile_id: dict[str, int] = {}

    try:
        with conn:  # SQLite context manager = BEGIN / COMMIT / ROLLBACK
            # Insert device (Design §9 Schritt 3).
            conn.execute(
                "INSERT INTO devices "
                "(device_id, display_name, host, port, type, registered_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    NEW_DEVICE_ID,
                    NEW_DEVICE_DISPLAY_NAME,
                    device_host,
                    NEW_DEVICE_AGENT_PORT,
                    NEW_DEVICE_TYPE,
                    now,
                ),
            )

            # Insert profiles (Design §9 Schritt 7).
            for c in candidates:
                cur = conn.execute(
                    "INSERT INTO profiles "
                    "(profile_alias, device_id, model_alias, model_handle, "
                    " runtime, container_image, port, cli_flags_json, "
                    " display_name, fc_parser, max_tokens_default, "
                    " context_allowed_json, capabilities_json, worker_capable, "
                    " chat_template, reasoning_parser, quirks_json, "
                    " last_synced_at, registered_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        c["profile_alias"], c["device_id"], c["model_alias"],
                        c["model_handle"], c["runtime"],
                        c["container_image"], c["port"], c["cli_flags_json"],
                        c["display_name"], c["fc_parser"],
                        c["max_tokens_default"],
                        c["context_allowed_json"], c["capabilities_json"],
                        int(c["worker_capable"]),
                        c["chat_template"], c["reasoning_parser"],
                        c["quirks_json"],
                        None,   # last_synced_at — never synced yet
                        now,
                    ),
                )
                ri_to_profile_id[c["_ri_pk"]] = cur.lastrowid

            # Build new runtime_instances (Design §9 Schritt 8).
            conn.executescript(NEW_INSTANCE_SCHEMA_DDL)

            # Copy runtime state from old rows into new table.
            for ri in ri_rows:
                pid = ri_to_profile_id[ri["runtime_profile_id"]]
                conn.execute(
                    "INSERT INTO runtime_instances_new "
                    "(profile_id, last_updated, registered_at, "
                    " container_name, runtime_version, endpoint, health_url, "
                    " warmup_prompt, warmup_max_tokens, warmup_timeout_sec, "
                    " agent_spec, runtime_status) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        pid,
                        ri["last_updated"], ri["registered_at"],
                        ri["container_name"], ri["runtime_version"],
                        ri["endpoint"], ri["health_url"],
                        ri["warmup_prompt"] or "Hi",
                        ri["warmup_max_tokens"] or 8,
                        ri["warmup_timeout_sec"] or 30,
                        ri["agent_spec"], ri["runtime_status"] or "idle",
                    ),
                )

            # Swap tables (Design §9 Schritt 9).
            # Note: the old runtime_instances had 3 indexes
            # (idx_ri_model_id, idx_ri_device, idx_ri_runtime), all
            # referencing columns that no longer exist in the new schema.
            # They are intentionally dropped with the table — not a silent
            # loss. The new schema relies on SQLite's implicit PK index on
            # profile_id for primary lookups. No triggers existed on the
            # old table (verified via grep of store.py).
            conn.execute("DROP TABLE runtime_instances")
            conn.execute(
                "ALTER TABLE runtime_instances_new RENAME TO runtime_instances"
            )

            # Drop legacy models table (Design §8 Big-Bang, §9 Schritt 9).
            conn.execute("DROP TABLE models")

            # Bump schema version (Design §9 Schritt 10).
            conn.execute(
                "UPDATE _schema_meta SET value = ? WHERE key = 'schema_version'",
                (str(NEW_SCHEMA_VERSION),),
            )

            # Verify INSIDE transaction — raise here → auto rollback.
            print("[bl032] Verifying post-migration state...")
            verify_migration(
                store,
                expected_profiles=len(candidates),
                expected_device_host=device_host,
            )

    except Exception as exc:
        print(f"\n[bl032] MIGRATION FAILED: {exc}", file=sys.stderr)
        print(
            "[bl032] Transaction rolled back. DB unchanged.",
            file=sys.stderr,
        )
        if backup_path is not None:
            print(
                f"[bl032] Backup available at: {backup_path}",
                file=sys.stderr,
            )
        store.close()
        raise

    # Summary (Design §9 Schritt 13).
    print("\n[bl032] MIGRATION SUCCESS")
    print(f"         devices inserted:           1")
    print(f"         profiles inserted:          {len(candidates)}")
    print(f"         runtime_instances migrated: {len(ri_rows)}")
    print(f"         aliases with quant_suffix:  {n_4lvl}")
    print(f"         models table dropped:       yes")
    print(
        f"         schema_version:             "
        f"{OLD_SCHEMA_VERSION} → {NEW_SCHEMA_VERSION}"
    )

    store.close()
    return 0


def idempotency_check(db_path: Path) -> bool:
    """Return True if migration has already been applied (schema v2)."""
    store = RegistryStore(db_path)
    try:
        return store.get_schema_version() == NEW_SCHEMA_VERSION
    finally:
        store.close()


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description=(
            "BL-032 AP-a2 one-shot migration to the profiles+devices schema. "
            "Transaction-wrapped; DB remains unchanged on any failure."
        ),
    )
    p.add_argument(
        "--device-host",
        required=True,
        help=(
            "IP or hostname of the Spark device (e.g., 192.168.50.151). "
            "REQUIRED — no default, no fallback. Operator must specify "
            "explicitly to avoid silent mis-configuration."
        ),
    )
    p.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"Path to registry.db (default: {DEFAULT_DB_PATH})",
    )
    p.add_argument(
        "--repo-root",
        type=Path,
        default=Path(__file__).resolve().parents[3],
        help="Repo root containing Gepetto/ subtree (default: auto-detect)",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Preflight + candidate build + alias plan. No writes.",
    )
    p.add_argument(
        "--skip-backup",
        action="store_true",
        help="Skip DB backup (for tests against ephemeral tmp_path DBs only).",
    )
    p.add_argument(
        "--verbose",
        action="store_true",
        help="Print full Python traceback on failure (for debugging).",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    # Existence check before idempotency (idempotency_check opens the DB).
    if not args.db_path.exists():
        print(f"[bl032] DB not found: {args.db_path}", file=sys.stderr)
        return 2

    try:
        # Idempotency: re-run on v2 is a no-op, exit 0.
        if idempotency_check(args.db_path):
            print(
                f"[bl032] schema_version already at {NEW_SCHEMA_VERSION}. "
                "No-op. Exit 0."
            )
            return 0

        return run_migration(
            db_path=args.db_path,
            device_host=args.device_host,
            repo_root=args.repo_root,
            dry_run=args.dry_run,
            skip_backup=args.skip_backup,
        )
    except Exception:
        # run_migration already printed the user-facing failure message.
        # Only add the traceback if explicitly requested.
        if args.verbose:
            import traceback
            traceback.print_exc()
        else:
            print(
                "[bl032] Run with --verbose for full traceback.",
                file=sys.stderr,
            )
        return 1


if __name__ == "__main__":
    sys.exit(main())
