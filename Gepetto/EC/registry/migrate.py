# ---
# Header_Standard: "V1.4"
# Title: "S0 Registry Migration Tool"
# DocType: "Code"
# CodeType: "CLI"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/migrate.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "One-time migration: runtimes.yaml + Agent Spec YAMLs → Registry DB."
# DocID: "e4f5a6b7c8d9012345678901234ef012"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pyyaml@6.0"]
# ---
"""
One-time migration: runtimes.yaml + Agent Spec YAMLs → Registry DB.

Usage:
    python -m Gepetto.EC.registry.migrate \\
        --runtimes Gepetto/EC/router/config/runtimes.yaml \\
        --specs D:\\Lab\\Spark\\agent\\specs\\

Data flow:
    1. Parse runtimes.yaml → extract models + runtime instances (Heavy + Ollama)
    2. Parse Spark agent spec YAMLs → match to instances via aliases
    3. Merge agent_spec JSON into matched instances
    4. Write all to Registry DB

Model deduplication: Multiple profiles can reference the same model_id
(e.g., vllm-qwen32b-fp4 and trt-qwen32b-fp4 both use nvidia/Qwen3-32B-FP4).
Each unique model_id creates exactly one row in models table.
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import yaml

from Gepetto.EC.registry.models import Model, RuntimeInstance
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.persistence.runner import MigrationRunner

logger = logging.getLogger(__name__)

# Migrations dir relative to this file (sibling of store.py).
_MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"

# =====================================================================
# Model metadata heuristics
# =====================================================================

# Patterns: "nvidia/Qwen3-32B-FP4" → family=Qwen3, params=32B, quant=FP4
_PARAM_RE = re.compile(r"(\d+(?:\.\d+)?B)", re.IGNORECASE)
_QUANT_RE = re.compile(
    r"(FP4|FP8|MXFP4|INT8|INT4|NVFP4|AWQ|GPTQ|GGUF|native)",
    re.IGNORECASE,
)


def _extract_model_metadata(model_id: str) -> dict[str, Optional[str]]:
    """Best-effort extraction of model_family, parameter_count, quantization."""
    # Strip org prefix: "nvidia/Qwen3-32B-FP4" → "Qwen3-32B-FP4"
    name = model_id.split("/")[-1] if "/" in model_id else model_id

    # Parameter count
    param_match = _PARAM_RE.search(name)
    parameter_count = param_match.group(1).upper() if param_match else None

    # Quantization
    quant_match = _QUANT_RE.search(name)
    quantization = quant_match.group(1).upper() if quant_match else None

    # Model family: first segment before parameter count or hyphens
    # "Qwen3-32B-FP4" → "Qwen3", "Llama-3.3-70B-..." → "Llama"
    # "NVIDIA-Nemotron-3-Nano-30B-..." → "Nemotron"
    # "Phi-4-reasoning-plus-FP4" → "Phi" (no XB pattern)
    family = None
    # Remove known prefixes
    clean = re.sub(r"^NVIDIA-", "", name)
    # Take tokens before parameter count (if found), else before quantization
    if param_match:
        prefix = clean[: clean.find(param_match.group(0))].rstrip("-_")
    elif quant_match:
        prefix = clean[: clean.find(quant_match.group(0))].rstrip("-_")
    else:
        prefix = clean
    # Take first meaningful segment
    segments = [s for s in re.split(r"[-_]", prefix) if s]
    if segments:
        # Filter out version-like segments ("3", "3.3", "3.1")
        meaningful = [s for s in segments if not re.match(r"^\d+\.?\d*$", s)]
        family = meaningful[0] if meaningful else segments[0]

    return {
        "model_family": family,
        "parameter_count": parameter_count,
        "quantization": quantization,
    }


def _extract_ollama_metadata(ollama_id: str) -> dict[str, Optional[str]]:
    """Extract metadata from Ollama model IDs like 'qwen2.5:32b'."""
    parts = ollama_id.split(":")
    tag = parts[0] if parts else ollama_id
    variant = parts[1] if len(parts) > 1 else None

    param_match = _PARAM_RE.search(variant) if variant else None
    parameter_count = param_match.group(1).upper() if param_match else None

    # Family from tag: "qwen2.5" → "Qwen", "deepseek-r1" → "DeepSeek"
    family_raw = tag.split("-")[0] if "-" in tag else tag
    # Remove version suffix: "qwen2.5" → "qwen", "qwen3" → "qwen"
    family_clean = re.sub(r"\d+\.?\d*$", "", family_raw)
    family = family_clean.capitalize() if family_clean else tag.capitalize()

    return {
        "model_family": family,
        "parameter_count": parameter_count,
        "quantization": None,
    }


# =====================================================================
# Spec loading
# =====================================================================

def load_agent_specs(specs_dir: Path) -> dict[str, dict[str, Any]]:
    """Load all agent spec YAMLs. Returns dict keyed by alias → spec data.

    Each spec is indexed by all its aliases AND its profile.id,
    so lookup by runtimes.yaml profile ID always works.
    """
    specs: dict[str, dict[str, Any]] = {}
    if not specs_dir.exists():
        logger.warning("Specs directory does not exist: %s", specs_dir)
        return specs

    for f in sorted(specs_dir.glob("*.yaml")):
        try:
            data = yaml.safe_load(f.read_text(encoding="utf-8"))
            if not data or "profile" not in data:
                logger.warning("Skipping spec without profile section: %s", f.name)
                continue

            profile = data["profile"]
            profile_id = profile.get("id", "")
            aliases = profile.get("aliases", [])

            # Index by profile.id and all aliases
            for key in [profile_id] + aliases:
                if key:
                    specs[key] = data

            logger.info("Loaded spec: %s (aliases: %s)", profile_id, aliases)
        except Exception as e:
            logger.error("Failed to parse spec %s: %s", f.name, e)

    return specs


def _build_agent_spec_json(spec_data: dict[str, Any]) -> str:
    """Build the agent_spec JSON column from a parsed spec YAML.

    Extracts: schema_version, aliases, defaults, overridables, constraints,
    exec_template (without script_name — that lives on the instance row),
    expansion, metadata.
    """
    profile = spec_data.get("profile", {})

    # exec_template without script_name (single source: instance.start_script)
    exec_tmpl = spec_data.get("exec_template", {})
    exec_clean = {k: v for k, v in exec_tmpl.items() if k != "script_name"}

    agent_spec = {
        "schema_version": spec_data.get("schema_version", "1.1"),
        "aliases": profile.get("aliases", []),
        "defaults": spec_data.get("defaults", {}),
        "overridables": spec_data.get("overridables", []),
        "constraints": spec_data.get("constraints", {}),
        "exec_template": exec_clean,
        "expansion": spec_data.get("expansion", {}),
        "metadata": spec_data.get("metadata", {}),
    }
    return json.dumps(agent_spec, ensure_ascii=False)


# =====================================================================
# Runtimes YAML parsing
# =====================================================================

def parse_runtimes_yaml(path: Path) -> dict[str, Any]:
    """Parse runtimes.yaml and return raw data."""
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


# =====================================================================
# Migration logic
# =====================================================================

def migrate(
    runtimes_path: Path,
    specs_dir: Path,
    db_path: Path | None = None,
    *,
    dry_run: bool = False,
) -> dict[str, int]:
    """Run the full migration. Returns counts dict.

    Args:
        runtimes_path: Path to runtimes.yaml
        specs_dir: Path to Spark/agent/specs/ directory
        db_path: Optional custom DB path (default: standard location)
        dry_run: If True, log what would happen without writing

    Returns:
        {"models": N, "instances": N, "specs_matched": N, "specs_missing": N}
    """
    now = datetime.now(timezone.utc).isoformat()

    # Load sources
    runtimes_data = parse_runtimes_yaml(runtimes_path)
    agent_specs = load_agent_specs(specs_dir)
    runtimes = runtimes_data.get("runtimes", {})

    # Collect unique models and instances
    models: dict[str, Model] = {}
    instances: list[RuntimeInstance] = []
    specs_matched = 0
    specs_missing = 0

    # --- Heavy profiles ---
    heavy = runtimes.get("heavy", {})
    profiles = heavy.get("profiles", [])

    for prof in profiles:
        model_id = prof.get("model_name", "")
        display = prof.get("display", model_id)
        profile_id = prof.get("id", "")
        runtime = prof.get("runtime", "unknown")

        # Deduplicate models
        if model_id and model_id not in models:
            meta = _extract_model_metadata(model_id)
            # display_name: strip runtime prefix (first pipe segment),
            # keep model name + quantization.
            # "vLLM | Qwen3 32B | FP4" → "Qwen3 32B | FP4"
            # Fallback: model_id without org prefix.
            if "|" in display:
                clean_display = "|".join(display.split("|")[1:]).strip()
            else:
                clean_display = display
            models[model_id] = Model(
                model_id=model_id,
                display_name=clean_display,
                registered_at=now,
                **meta,
            )

        # Find matching agent spec
        spec_data = agent_specs.get(profile_id)
        agent_spec_json = None
        if spec_data:
            agent_spec_json = _build_agent_spec_json(spec_data)
            # Extract extra data from spec
            spec_profile = spec_data.get("profile", {})
            container_image = spec_profile.get("image")
            runtime_version = spec_profile.get("runtime_version")
            specs_matched += 1
        else:
            container_image = None
            runtime_version = None
            specs_missing += 1
            logger.warning("No agent spec found for profile: %s", profile_id)

        # Capabilities
        caps = prof.get("capabilities", {})
        caps_json = json.dumps(caps, ensure_ascii=False)

        # Warmup
        warmup = prof.get("warmup", {})

        inst = RuntimeInstance(
            runtime_profile_id=profile_id,
            model_id=model_id,
            runtime=runtime,
            device="spark",
            container_image=container_image,
            container_name=prof.get("container_name"),
            runtime_version=runtime_version,
            endpoint=prof.get("endpoint"),
            health_url=prof.get("health_url"),
            port=int(prof["endpoint"].split(":")[-1]) if prof.get("endpoint") else None,
            start_script=prof.get("start_script"),
            stop_script=prof.get("stop_script"),
            max_seq_len=prof.get("max_seq_len"),
            capabilities=caps_json,
            warmup_prompt=warmup.get("prompt", "Hi"),
            warmup_max_tokens=warmup.get("max_tokens", 8),
            warmup_timeout_sec=warmup.get("timeout_sec", 30),
            agent_spec=agent_spec_json,
            runtime_status="idle",
            last_updated=now,
            registered_at=now,
        )
        instances.append(inst)

    # --- Ollama models ---
    ollama = runtimes.get("ollama", {})
    ollama_models = ollama.get("models", [])

    for om in ollama_models:
        model_id = om.get("id", "")
        display = om.get("display", model_id)

        if model_id and model_id not in models:
            meta = _extract_ollama_metadata(model_id)
            models[model_id] = Model(
                model_id=model_id,
                display_name=display,
                registered_at=now,
                **meta,
            )

        profile_id = f"ollama-{model_id}"
        inst = RuntimeInstance(
            runtime_profile_id=profile_id,
            model_id=model_id,
            runtime="ollama",
            device="spark",
            endpoint=None,
            agent_spec=None,
            runtime_status="idle",
            last_updated=now,
            registered_at=now,
        )
        instances.append(inst)

    # --- Write to DB ---
    counts = {
        "models": len(models),
        "instances": len(instances),
        "specs_matched": specs_matched,
        "specs_missing": specs_missing,
    }

    if dry_run:
        logger.info("DRY RUN — would create %d models, %d instances", len(models), len(instances))
        for mid in sorted(models):
            logger.info("  Model: %s", mid)
        for inst in instances:
            spec_tag = "✓ spec" if inst.agent_spec else "∅ no spec"
            logger.info("  Instance: %-30s [%s] %s", inst.runtime_profile_id, inst.runtime, spec_tag)
        return counts

    # Prepare DB schema via migration runner. Post-BL-046 Slice 0 AP-11,
    # RegistryStore no longer auto-creates schema on init; migrations must
    # run first. Idempotent on an already-prepared DB.
    MigrationRunner(db_path, _MIGRATIONS_DIR).migrate_up()

    with RegistryStore(db_path) as store:
        # Check if DB already has data
        if store.count_models() > 0 or store.count_instances() > 0:
            logger.error(
                "Registry DB is not empty (models=%d, instances=%d). "
                "Use --force to overwrite or delete the DB first.",
                store.count_models(),
                store.count_instances(),
            )
            sys.exit(1)

        for model in sorted(models.values(), key=lambda m: m.model_id):
            store.add_model(model)
            logger.info("Added model: %s (%s)", model.model_id, model.display_name)

        for inst in instances:
            store.add_instance(inst)
            spec_tag = "with spec" if inst.agent_spec else "no spec"
            logger.info(
                "Added instance: %s [%s, %s]",
                inst.runtime_profile_id, inst.runtime, spec_tag,
            )

        logger.info(
            "Migration complete: %d models, %d instances (%d specs matched, %d missing)",
            counts["models"], counts["instances"],
            counts["specs_matched"], counts["specs_missing"],
        )

    return counts


# =====================================================================
# CLI
# =====================================================================

def main():
    parser = argparse.ArgumentParser(
        description="Migrate runtimes.yaml + Agent Specs → Registry DB",
    )
    parser.add_argument(
        "--runtimes", required=True, type=Path,
        help="Path to runtimes.yaml",
    )
    parser.add_argument(
        "--specs", required=True, type=Path,
        help="Path to Spark/agent/specs/ directory",
    )
    parser.add_argument(
        "--db", type=Path, default=None,
        help="Custom DB path (default: standard location)",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Show what would be migrated without writing",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true",
        help="Verbose logging",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
    )

    if not args.runtimes.exists():
        logger.error("runtimes.yaml not found: %s", args.runtimes)
        sys.exit(1)
    if not args.specs.is_dir():
        logger.error("Specs directory not found: %s", args.specs)
        sys.exit(1)

    migrate(args.runtimes, args.specs, args.db, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
