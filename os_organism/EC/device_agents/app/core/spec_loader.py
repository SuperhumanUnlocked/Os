"""
---
Header_Standard: "V1.4"
Title: "Spec Loader"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "os_organism.EC.DeviceAgents"
FilePath: "os_organism/EC/device_agents/app/core/spec_loader.py"
Layer: "Core"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "4 - Mature"
Status: "Active"
Summary: >
  Loads profile YAML specs from disk on every request (no caching).
  Supports alias resolution via profile.id and profile.aliases fields.
  Validates required sections (profile, defaults, exec_template).
DocID: "spec-loader-2964-001"
Visibility: "Visible"
Calls: []
DependsOn:
  - "pip:pyyaml"
Phase: "2.9.6.4"
---
"""

import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

import yaml

logger = logging.getLogger("spark-agent.spec_loader")

# Specs dir: OS_ORGANISM_SPECS_DIR wins (the deployed unit always sets it); otherwise a
# repo-local dev default under var/, which is gitignored and is already where the
# build writes its artefacts.
#
# There are no checked-in Specs any more: they are GENERATED from the
# Registry, so a hand-maintained copy in the tree could only drift from the rows that
# are their source of truth. A dev run therefore either sets OS_ORGANISM_SPECS_DIR or
# generates a release into this path:
#
#     python -m os_organism.EC.registry.cli generate --client <id> --out os_organism/var/dev-release
#
# When neither has happened the directory simply does not exist, and load_spec raises
# SpecsDirNotFoundError naming the variable to set -- the same behaviour it always had
# for a missing directory.
_DEV_DEFAULT_SPECS_DIR = (
    Path(__file__).parent.parent.parent.parent.parent / "var" / "dev-release"
)
SPECS_DIR = (
    Path(os.environ["OS_ORGANISM_SPECS_DIR"])
    if os.environ.get("OS_ORGANISM_SPECS_DIR")
    else _DEV_DEFAULT_SPECS_DIR
)


# ---------------------------------------------------------------------------
# argv projection — the single reading of exec_template.argv
#
# The Device Spec's `exec_template.argv` is authority for BOTH which launch
# facts reach the script and in which order. Two consumers need that reading:
# the resolver (to build argv at launch) and failure reporting (to name the
# values back when no run manifest survived). One projection serves both, so
# the two can never drift into disagreeing about the same spec.
# ---------------------------------------------------------------------------

_PLACEHOLDER = re.compile(r"\{(\w+)\}")


def placeholder_key(arg_template: str) -> str | None:
    """The launch fact one argv entry names, or None if it is a literal."""
    match = _PLACEHOLDER.fullmatch(arg_template)
    return match.group(1) if match else None


def argv_placeholder_positions(
    exec_template: Dict[str, Any],
) -> List[Tuple[int, str]]:
    """`(argv index, launch fact)` for every templated argv position.

    Indexed, not enumerated: a literal occupies an argv position but names no
    fact, so the fact list and the argv list are NOT parallel once a spec mixes
    the two. Reconstructing values from a positional argv therefore has to know
    which slot each fact actually landed in.
    """
    positions: List[Tuple[int, str]] = []
    for index, arg_template in enumerate(exec_template.get("argv", []) or []):
        if not isinstance(arg_template, str):
            continue
        key = placeholder_key(arg_template)
        if key is not None:
            positions.append((index, key))
    return positions


def argv_placeholder_order(exec_template: Dict[str, Any]) -> List[str]:
    """The launch facts an exec template carries, in argv order."""
    return [key for _index, key in argv_placeholder_positions(exec_template)]


class SpecsDirNotFoundError(Exception):
    """Raised when the resolved specs directory itself does not exist."""
    pass


class SpecNotFoundError(Exception):
    """Raised when a spec file does not exist."""
    pass


class SpecParseError(Exception):
    """Raised when a spec file cannot be parsed."""
    pass


def load_spec(profile_id: str) -> Dict[str, Any]:
    """
    Load a profile spec from disk.
    
    POLICY: Specs are read from disk on every /resolve request.
    No in-memory caching. Git pull → next request has new specs.
    
    ALIAS SUPPORT (C3-2): If no direct file match, scan all specs
    and match on profile.id OR profile.aliases.
    
    Args:
        profile_id: Profile identifier (e.g., 'vllm_qwen32b' or 'vllm-qwen32b-fp4')
        
    Returns:
        Parsed YAML spec as dict
        
    Raises:
        SpecsDirNotFoundError: If the resolved specs directory does not exist
        SpecNotFoundError: If spec file doesn't exist and no alias match
        SpecParseError: If YAML is invalid
    """
    if not SPECS_DIR.exists():
        raise SpecsDirNotFoundError(
            f"Specs directory does not exist: {SPECS_DIR} "
            f"(set OS_ORGANISM_SPECS_DIR to point at the specs directory)."
        )

    # Fast path: direct file match
    spec_path = SPECS_DIR / f"{profile_id}.yaml"
    
    if spec_path.exists():
        return _load_and_validate(spec_path, profile_id)
    
    # Slow path: scan all specs for alias match
    logger.debug(f"No direct file for '{profile_id}', scanning for alias match...")
    
    for yaml_file in SPECS_DIR.glob("*.yaml"):
        try:
            spec = read_spec_file(yaml_file)

            if not spec or "profile" not in spec:
                continue
            
            profile = spec["profile"]
            canonical_id = profile.get("id", "")
            aliases = profile.get("aliases", [])
            
            # Match on canonical id or alias
            if canonical_id == profile_id or profile_id in aliases:
                logger.info(f"Alias match: '{profile_id}' → '{canonical_id}' (file: {yaml_file.name})")
                return _validate_spec(spec, canonical_id)
                
        except yaml.YAMLError as e:
            # Skip broken files during scan -- but say so. A file that cannot
            # be parsed is a fact about this device, and a scan that swallows
            # it makes an absent profile and a broken Spec look identical.
            # `GET /profiles` reports the same file as SPEC_UNREADABLE; this
            # line is what keeps the launch path from being the quieter of
            # the two. Resolution behaviour is unchanged.
            logger.warning(
                "Alias scan skipped unparseable spec %s: %s", yaml_file.name, e
            )
            continue
    
    # No match found
    logger.warning(f"Spec not found: {profile_id} (no direct file, no alias match)")
    raise SpecNotFoundError(f"Profile spec not found: {profile_id}")


def read_spec_file(spec_path: Path) -> Any:
    """Read and parse ONE spec file. The single reading of a Spec from disk.

    Raises what the I/O and the parser raise -- `OSError` and
    `yaml.YAMLError` -- rather than folding them together. The launch path
    below wants one class for both, because `/resolve` answers the same way
    either way; the inventory has to tell an unreadable file from an invalid
    one and so needs them apart. Both callers parse with the same parser on
    the same bytes, which is the point: a second reading of a Spec could
    disagree with the one that launches it.
    """
    with spec_path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _load_and_validate(spec_path: Path, profile_id: str) -> Dict[str, Any]:
    """Load and validate a spec file."""
    try:
        spec = read_spec_file(spec_path)
        return _validate_spec(spec, profile_id)
    except yaml.YAMLError as e:
        logger.error(f"YAML parse error in {spec_path}: {e}")
        raise SpecParseError(f"Invalid YAML in spec: {profile_id}") from e


def _validate_spec(spec: Dict[str, Any], profile_id: str) -> Dict[str, Any]:
    """Validate the qualified launch contract before resolution."""
    if not spec:
        raise SpecParseError(f"Empty spec file: {profile_id}")
        
    if "profile" not in spec:
        raise SpecParseError(f"Missing 'profile' section in spec: {profile_id}")
    if "defaults" not in spec:
        raise SpecParseError(f"Missing 'defaults' section in spec: {profile_id}")
    if "qualified" not in spec:
        raise SpecParseError(f"Missing 'qualified' section in spec: {profile_id}")
    if spec.get("overridables") != ["kv_cache_budget"]:
        raise SpecParseError(
            f"Spec must admit only kv_cache_budget overrides: {profile_id}"
        )
    if "exec_template" not in spec:
        raise SpecParseError(f"Missing 'exec_template' section in spec: {profile_id}")

    profile = spec["profile"]
    defaults = spec["defaults"]
    qualified = spec["qualified"]
    exec_template = spec["exec_template"]
    if not all(isinstance(section, dict) for section in (profile, defaults, qualified, exec_template)):
        raise SpecParseError(f"Invalid launch section shape in spec: {profile_id}")
    if set(defaults) != {"kv_cache_budget"}:
        raise SpecParseError(f"Only kv_cache_budget may be defaulted: {profile_id}")
    required = {"max_context", "container_name", "dtype", "quantization", "parser"}
    runtime = profile.get("runtime")
    required.add("kv_cache_dtype" if runtime == "vllm" else "batch_size")
    missing = sorted(required - set(qualified))
    if missing:
        raise SpecParseError(
            f"Missing qualified launch facts in spec {profile_id}: {', '.join(missing)}"
        )
    if not isinstance(qualified.get("max_context"), int) or isinstance(qualified.get("max_context"), bool) or qualified["max_context"] < 1:
        raise SpecParseError(f"Invalid qualified max_context in spec: {profile_id}")
    if not exec_template.get("script_name") or not exec_template.get("argv"):
        raise SpecParseError(f"Incomplete exec template in spec: {profile_id}")
    if "env" in exec_template:
        raise SpecParseError(
            f"Exec template environment transport is not supported: {profile_id}"
        )
        
    logger.debug(f"Loaded spec: {profile_id} (schema_version={spec.get('schema_version', 'unknown')})")
    return spec


def list_available_specs() -> list[str]:
    """List all available spec IDs (for health endpoint)."""
    if not SPECS_DIR.exists():
        return []
    return [p.stem for p in SPECS_DIR.glob("*.yaml")]


def get_specs_path() -> str:
    """Return specs directory path (for health endpoint)."""
    return str(SPECS_DIR)
