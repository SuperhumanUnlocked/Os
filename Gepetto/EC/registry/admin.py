# ---
# Header_Standard: "V1.4"
# Title: "S0 Registry Admin CLI"
# DocType: "Code"
# CodeType: "CLI"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/admin.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Admin CLI for S0 Registry: list, show, add, export, import, generate-specs."
# DocID: "b2c3d4e5f6a7890123456789012bcde2"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pyyaml@6.0"]
# ---
"""
S0 Registry Admin CLI.

Operational tool for managing the Registry DB — the Single Source of Truth
for model identity, runtime deployment, and agent spec data.

Commands:
    list              — All models + instances
    show <profile_id> — Instance detail with agent_spec
    add-model         — Register a new model
    add-instance      — Register a new runtime instance
    export            — Full DB export to JSON
    import            — Restore from JSON export
    generate-specs    — Generate Agent Spec YAML from Registry

Auto-export: Every mutating operation writes a timestamped JSON backup
to EC/registry/data/backups/. This is a mechanism, not a procedure.

Usage:
    python -m Gepetto.EC.registry.admin list
    python -m Gepetto.EC.registry.admin show vllm_qwen32b
    python -m Gepetto.EC.registry.admin export --output backup.json
    python -m Gepetto.EC.registry.admin import --source backup.json
    python -m Gepetto.EC.registry.admin generate-specs --output D:\\Lab\\Spark\\agent\\specs\\
    python -m Gepetto.EC.registry.admin generate-specs --output temp/ --verify
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from Gepetto.EC.registry.models import Model, RuntimeInstance
from Gepetto.EC.registry.spec_generator import generate_specs, verify_specs
from Gepetto.EC.registry.store import RegistryStore, _DEFAULT_DB_PATH

logger = logging.getLogger(__name__)

# Default backup location
_BACKUP_DIR = _DEFAULT_DB_PATH.parent / "backups"


# =====================================================================
# Auto-export mechanism
# =====================================================================

def _auto_export(store: RegistryStore, operation: str) -> Optional[Path]:
    """Write a timestamped JSON export after a mutating operation.

    This is a safety mechanism — not operator discipline.
    Returns the path of the backup file, or None on failure.
    """
    try:
        _BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        backup_path = _BACKUP_DIR / f"registry_{ts}_{operation}.json"
        data = _export_db(store)
        backup_path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        logger.info("Auto-backup: %s", backup_path.name)
        return backup_path
    except Exception as e:
        logger.warning("Auto-backup failed: %s", e)
        return None


# =====================================================================
# Export / Import
# =====================================================================

def _export_db(store: RegistryStore) -> dict[str, Any]:
    """Export entire Registry DB to a JSON-serializable dict."""
    models = store.list_models()
    instances = store.list_instances()

    return {
        "schema_version": store.get_schema_version(),
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "counts": {
            "models": len(models),
            "instances": len(instances),
        },
        "models": [
            {
                "model_id": m.model_id,
                "display_name": m.display_name,
                "model_family": m.model_family,
                "parameter_count": m.parameter_count,
                "quantization": m.quantization,
                "training_language": m.training_language,
                "strengths": m.strengths,
                "response_time_avg": m.response_time_avg,
                "work_quality": m.work_quality,
                "reasoning_depth": m.reasoning_depth,
                "notes": m.notes,
                "registered_at": m.registered_at,
            }
            for m in models
        ],
        "instances": [
            {
                "runtime_profile_id": i.runtime_profile_id,
                "model_id": i.model_id,
                "runtime": i.runtime,
                "device": i.device,
                "container_image": i.container_image,
                "container_name": i.container_name,
                "runtime_version": i.runtime_version,
                "endpoint": i.endpoint,
                "health_url": i.health_url,
                "port": i.port,
                "start_script": i.start_script,
                "stop_script": i.stop_script,
                "max_seq_len": i.max_seq_len,
                "capabilities": i.capabilities,
                "warmup_prompt": i.warmup_prompt,
                "warmup_max_tokens": i.warmup_max_tokens,
                "warmup_timeout_sec": i.warmup_timeout_sec,
                "agent_spec": i.agent_spec,
                "runtime_status": i.runtime_status,
                "last_updated": i.last_updated,
                "registered_at": i.registered_at,
            }
            for i in instances
        ],
    }


def _import_db(
    store: RegistryStore,
    data: dict[str, Any],
    *,
    clear_first: bool = True,
) -> dict[str, int]:
    """Import data from a JSON export into the Registry DB.

    Args:
        store: Target registry store
        data: Parsed JSON export data
        clear_first: If True, delete all existing data before import

    Returns:
        {"models": N, "instances": N}
    """
    now = datetime.now(timezone.utc).isoformat()

    if clear_first:
        # Delete instances first (FK constraint), then models
        store.connection.execute("DELETE FROM runtime_instances")
        store.connection.execute("DELETE FROM models")
        store.connection.commit()

    models_data = data.get("models", [])
    instances_data = data.get("instances", [])

    for md in models_data:
        model = Model(
            model_id=md["model_id"],
            display_name=md["display_name"],
            registered_at=md.get("registered_at", now),
            model_family=md.get("model_family"),
            parameter_count=md.get("parameter_count"),
            quantization=md.get("quantization"),
            training_language=md.get("training_language"),
            strengths=md.get("strengths"),
            response_time_avg=md.get("response_time_avg"),
            work_quality=md.get("work_quality"),
            reasoning_depth=md.get("reasoning_depth"),
            notes=md.get("notes"),
        )
        store.add_model(model)

    for idata in instances_data:
        inst = RuntimeInstance(
            runtime_profile_id=idata["runtime_profile_id"],
            model_id=idata["model_id"],
            runtime=idata["runtime"],
            device=idata["device"],
            last_updated=idata.get("last_updated", now),
            registered_at=idata.get("registered_at", now),
            container_image=idata.get("container_image"),
            container_name=idata.get("container_name"),
            runtime_version=idata.get("runtime_version"),
            endpoint=idata.get("endpoint"),
            health_url=idata.get("health_url"),
            port=idata.get("port"),
            start_script=idata.get("start_script"),
            stop_script=idata.get("stop_script"),
            max_seq_len=idata.get("max_seq_len"),
            capabilities=idata.get("capabilities", "{}"),
            warmup_prompt=idata.get("warmup_prompt", "Hi"),
            warmup_max_tokens=idata.get("warmup_max_tokens", 8),
            warmup_timeout_sec=idata.get("warmup_timeout_sec", 30),
            agent_spec=idata.get("agent_spec"),
            runtime_status=idata.get("runtime_status", "idle"),
        )
        store.add_instance(inst)

    return {"models": len(models_data), "instances": len(instances_data)}


# =====================================================================
# Display helpers
# =====================================================================

def _format_list(store: RegistryStore) -> str:
    """Format models and instances for display."""
    lines: list[str] = []
    models = store.list_models()
    instances = store.list_instances()

    lines.append(f"Models: {len(models)}  |  Instances: {len(instances)}")
    lines.append("")

    # Group instances by model
    by_model: dict[str, list[RuntimeInstance]] = {}
    for inst in instances:
        by_model.setdefault(inst.model_id, []).append(inst)

    for model in models:
        insts = by_model.get(model.model_id, [])
        spec_count = sum(1 for i in insts if i.agent_spec)
        lines.append(
            f"  {model.model_id}  ({model.display_name})"
        )
        for inst in insts:
            spec_tag = "spec" if inst.agent_spec else "no-spec"
            lines.append(
                f"    ├─ {inst.runtime_profile_id:30s} "
                f"[{inst.runtime:10s}] "
                f"{inst.runtime_status:8s} "
                f"{spec_tag}"
            )
    return "\n".join(lines)


def _format_show(store: RegistryStore, profile_id: str) -> str:
    """Format instance detail for display."""
    joined = store.get_instance_with_model(profile_id)
    if not joined:
        return f"Instance not found: {profile_id}"

    lines: list[str] = []
    lines.append(f"Instance: {joined.runtime_profile_id}")
    lines.append(f"  Model:       {joined.model_id} ({joined.display_name})")
    lines.append(f"  Runtime:     {joined.runtime}")
    lines.append(f"  Device:      {joined.device}")
    lines.append(f"  Status:      {joined.runtime_status}")
    lines.append(f"  Endpoint:    {joined.endpoint or '(none)'}")
    lines.append(f"  Health URL:  {joined.health_url or '(none)'}")
    lines.append(f"  Port:        {joined.port or '(none)'}")
    lines.append(f"  Image:       {joined.container_image or '(none)'}")
    lines.append(f"  Container:   {joined.container_name or '(none)'}")
    lines.append(f"  Version:     {joined.runtime_version or '(none)'}")
    lines.append(f"  Start:       {joined.start_script or '(none)'}")
    lines.append(f"  Stop:        {joined.stop_script or '(none)'}")
    lines.append(f"  Max Seq:     {joined.max_seq_len or '(none)'}")
    lines.append(f"  Capabilities: {joined.capabilities}")
    lines.append(f"  Last Updated: {joined.last_updated}")
    lines.append(f"  Registered:   {joined.registered_at}")

    if joined.agent_spec:
        spec = joined.agent_spec_dict
        lines.append("")
        lines.append("  Agent Spec:")
        lines.append(
            f"    Schema:      {spec.get('schema_version', '?')}"
        )
        lines.append(
            f"    Aliases:     {spec.get('aliases', [])}"
        )
        lines.append(
            f"    Defaults:    {json.dumps(spec.get('defaults', {}))}"
        )
        lines.append(
            f"    Overridables: {spec.get('overridables', [])}"
        )
        if spec.get("metadata"):
            lines.append(
                f"    Metadata:    {json.dumps(spec['metadata'])}"
            )
    else:
        lines.append("")
        lines.append("  Agent Spec: (none — not Agent-managed)")

    return "\n".join(lines)


# =====================================================================
# CLI command handlers
# =====================================================================

def cmd_list(args: argparse.Namespace) -> int:
    with RegistryStore(args.db) as store:
        print(_format_list(store))
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    with RegistryStore(args.db) as store:
        print(_format_show(store, args.profile_id))
    return 0


def cmd_add_model(args: argparse.Namespace) -> int:
    with RegistryStore(args.db) as store:
        try:
            now = datetime.now(timezone.utc).isoformat()
            model = Model(
                model_id=args.model_id,
                display_name=args.display_name or args.model_id,
                registered_at=now,
                model_family=args.family,
                parameter_count=args.params,
                quantization=args.quantization,
            )
            store.add_model(model)
            _auto_export(store, "add_model")
            print(f"Added model: {model.model_id}")
        except Exception as e:
            print(f"Error: {e}", file=sys.stderr)
            return 1
    return 0


def cmd_add_instance(args: argparse.Namespace) -> int:
    with RegistryStore(args.db) as store:
        try:
            now = datetime.now(timezone.utc).isoformat()

            # Parse optional agent_spec from JSON file
            agent_spec_json = None
            if args.spec_file:
                spec_path = Path(args.spec_file)
                if not spec_path.exists():
                    print(f"Spec file not found: {spec_path}", file=sys.stderr)
                    return 1
                agent_spec_json = spec_path.read_text(encoding="utf-8").strip()
                # Validate it's valid JSON
                json.loads(agent_spec_json)

            inst = RuntimeInstance(
                runtime_profile_id=args.profile_id,
                model_id=args.model_id,
                runtime=args.runtime,
                device=args.device or "spark",
                last_updated=now,
                registered_at=now,
                container_image=args.image,
                container_name=args.container_name,
                runtime_version=args.runtime_version,
                endpoint=args.endpoint,
                health_url=args.health_url,
                port=args.port,
                start_script=args.start_script,
                stop_script=args.stop_script,
                max_seq_len=args.max_seq_len,
                agent_spec=agent_spec_json,
            )
            store.add_instance(inst)
            _auto_export(store, "add_instance")
            print(f"Added instance: {inst.runtime_profile_id}")
        except Exception as e:
            print(f"Error: {e}", file=sys.stderr)
            return 1
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    with RegistryStore(args.db) as store:
        data = _export_db(store)
        output = args.output
        if output:
            out_path = Path(output)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(
                json.dumps(data, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            print(
                f"Exported: {data['counts']['models']} models, "
                f"{data['counts']['instances']} instances → {out_path}"
            )
        else:
            print(json.dumps(data, indent=2, ensure_ascii=False))
    return 0


def cmd_import(args: argparse.Namespace) -> int:
    source = Path(args.source)
    if not source.exists():
        print(f"Source file not found: {source}", file=sys.stderr)
        return 1

    data = json.loads(source.read_text(encoding="utf-8"))
    with RegistryStore(args.db) as store:
        try:
            # Auto-backup current state before import
            if store.count_models() > 0:
                _auto_export(store, "pre_import")

            counts = _import_db(store, data, clear_first=True)
            _auto_export(store, "import")
            print(
                f"Imported: {counts['models']} models, "
                f"{counts['instances']} instances from {source}"
            )
        except Exception as e:
            print(f"Error during import: {e}", file=sys.stderr)
            return 1
    return 0


def cmd_generate_specs(args: argparse.Namespace) -> int:
    with RegistryStore(args.db) as store:
        output_dir = Path(args.output)

        if args.verify:
            # Verify mode: compare generated vs reference
            results = verify_specs(store, output_dir)
            ok = sum(1 for r in results if r.match)
            fail = sum(1 for r in results if not r.match)
            for r in results:
                if r.match:
                    print(f"  ✓ {r.filename}")
                else:
                    for d in r.differences:
                        print(f"  ✗ {d}")
            print(f"\nVerify: {ok} match, {fail} differ (of {len(results)} specs)")
            return 0 if fail == 0 else 1
        else:
            # Generate mode
            results = generate_specs(store, output_dir)
            ok = sum(1 for r in results if r.success)
            fail = sum(1 for r in results if not r.success)
            for r in results:
                if r.success:
                    print(f"  ✓ {r.filename}")
                else:
                    print(f"  ✗ {r.filename}: {r.error}")
            print(f"\nGenerated: {ok} specs (to {output_dir})")
            if fail > 0:
                print(f"  {fail} failed")
            return 0 if fail == 0 else 1


# =====================================================================
# Argument parser
# =====================================================================

def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="python -m Gepetto.EC.registry.admin",
        description="S0 Registry Admin — Manage model and runtime data",
    )
    parser.add_argument(
        "--db", type=Path, default=None,
        help="Custom DB path (default: standard location)",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true",
        help="Verbose logging",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # --- list ---
    subparsers.add_parser("list", help="List all models and instances")

    # --- show ---
    show_p = subparsers.add_parser("show", help="Show instance detail")
    show_p.add_argument("profile_id", help="runtime_profile_id to show")

    # --- add-model ---
    am_p = subparsers.add_parser("add-model", help="Register a new model")
    am_p.add_argument("model_id", help="Model ID (e.g. nvidia/Qwen3-32B-FP4)")
    am_p.add_argument("--display-name", dest="display_name", help="Display name")
    am_p.add_argument("--family", help="Model family (e.g. Qwen3)")
    am_p.add_argument("--params", help="Parameter count (e.g. 32B)")
    am_p.add_argument("--quantization", help="Quantization (e.g. FP4)")

    # --- add-instance ---
    ai_p = subparsers.add_parser("add-instance", help="Register a runtime instance")
    ai_p.add_argument("profile_id", help="runtime_profile_id (e.g. vllm_newmodel)")
    ai_p.add_argument("model_id", help="FK → models.model_id")
    ai_p.add_argument("runtime", help="Runtime: vllm | tensorrt | ollama | sglang")
    ai_p.add_argument("--device", default="spark", help="Device (default: spark)")
    ai_p.add_argument("--image", help="Container image")
    ai_p.add_argument("--container-name", dest="container_name", help="Container name")
    ai_p.add_argument("--runtime-version", dest="runtime_version", help="Runtime version")
    ai_p.add_argument("--endpoint", help="Endpoint URL")
    ai_p.add_argument("--health-url", dest="health_url", help="Health check URL")
    ai_p.add_argument("--port", type=int, help="Port number")
    ai_p.add_argument("--start-script", dest="start_script", help="Start script name")
    ai_p.add_argument("--stop-script", dest="stop_script", help="Stop script name")
    ai_p.add_argument("--max-seq-len", dest="max_seq_len", type=int, help="Max sequence length")
    ai_p.add_argument("--spec-file", dest="spec_file", help="Path to agent_spec JSON file")

    # --- export ---
    exp_p = subparsers.add_parser("export", help="Export Registry to JSON")
    exp_p.add_argument("--output", help="Output file path (default: stdout)")

    # --- import ---
    imp_p = subparsers.add_parser("import", help="Import Registry from JSON")
    imp_p.add_argument("--source", required=True, help="Source JSON file")

    # --- generate-specs ---
    gs_p = subparsers.add_parser(
        "generate-specs", help="Generate Agent Spec YAML from Registry"
    )
    gs_p.add_argument(
        "--output", required=True,
        help="Output directory for YAML files",
    )
    gs_p.add_argument(
        "--verify", action="store_true",
        help="Verify generated specs against existing files (no write)",
    )

    return parser


# =====================================================================
# Main entry point
# =====================================================================

def main(argv: list[str] | None = None) -> int:
    """Main CLI entry point. Returns exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
    )

    dispatch = {
        "list": cmd_list,
        "show": cmd_show,
        "add-model": cmd_add_model,
        "add-instance": cmd_add_instance,
        "export": cmd_export,
        "import": cmd_import,
        "generate-specs": cmd_generate_specs,
    }

    handler = dispatch.get(args.command)
    if handler is None:
        parser.print_help()
        return 1

    return handler(args)


if __name__ == "__main__":
    sys.exit(main())
