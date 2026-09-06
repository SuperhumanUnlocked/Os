# ---
# Header_Standard: "V1.4"
# Title: "S0 Registry Launch Manifest Ingest"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/manifest_ingest.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Ingest the BL-052 frozen launch manifest into the canonical EC launch columns via RegistryTooling."
# DocID: "c4d5e6f7a8b9012345678901234cdef2"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pyyaml"]
# ---
"""
BL-052 frozen launch manifest -> S0 Registry canonical launch columns.

What this is:
  The one-way import of evidence-backed launch truth. The manifest is the
  authority for what a Model x Runtime profile was actually launched with;
  this module writes that truth onto the six canonical rows and reports
  everything it could not write.

Three values, three meanings — never collapsed:
  * an evidenced value      -> written to its column
  * the string ``UNRECORDED`` -> written as SQL NULL. BL-052 persisted no
    authoritative evidence, and rule L18 forbids inferring it from a
    legacy default. NULLing a column that currently holds a stale legacy
    value is the point: a wrong value is worse than an absent one.
  * YAML ``null``           -> evidenced ABSENCE. Where the column has an
    explicit-absence token (the parsers' ``none``) that token is written;
    otherwise it degrades to NULL, and the report says so.

What it never does:
  Create or delete rows. Write ``max_seq_len`` (retired, BL-050 AP-2 R4),
  the legacy ``*_ui_value``/``*_ui_min`` columns, sedcard fields other than
  ``quantization`` (which is launch truth, see launch_schema), or worker
  governance. Every write goes through ``RegistryTooling.update_instance``,
  the sanctioned validated path — never ``RegistryStore`` directly.

Idempotence:
  The patch is diffed against the live row before it is sent, so a second
  run issues zero writes. That is asserted by test, not assumed.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit, urlunsplit

import yaml

from Gepetto.EC.registry.launch_schema import (
    GENERATOR_RELEVANT_PROFILE_FIELDS,
    LaunchVocabularyError,
    canonical_quantization,
    canonical_runtime_family,
    is_secret_name,
    profile_revision,
)

logger = logging.getLogger(__name__)

# The manifest's own sentinel for "not yet evidenced".
UNRECORDED = "UNRECORDED"

# Only these profiles are ingested. QUALIFICATION_CANDIDATE (Llama-4-Scout)
# has no Registry row and no decided PK; it is reported, never written.
INGESTIBLE_STATE = "FROZEN"

# --- model.* -----------------------------------------------------------
_MODEL_MAPPED = frozenset({"artifact", "revision", "quantization"})

# --- runtime.* ---------------------------------------------------------
_RUNTIME_MAPPED = frozenset({"family", "release", "image"})
# Evidenced, deliberately not persisted: no column, no consumer. Recorded
# in the report so "not stored" is a stated fact rather than a silent drop.
_RUNTIME_NOT_PERSISTED = frozenset({
    "observed_version",
    "image_id",
    "image_repo_digest",
    "base_image_repo_digest",
    "dependency_calibration",
})

# --- launch.* ----------------------------------------------------------
# Keys that land in a named column. Everything else evidenced under
# launch.* goes to cli_flags verbatim (M4); nothing is silently dropped.
_LAUNCH_COLUMN_MAPPED = frozenset({
    "max_model_len",
    "max_seq_len",
    "qualified_operational_context_prompt_tokens",
    "gpu_memory_utilization",
    "free_gpu_memory_fraction",
    "kv_cache_dtype",
    "dtype",
    "tool_parser",
    "reasoning_parser",
    "chat_template",
    "served_model_name",
    "endpoint_port",
})
# `command` is implied by start_script and would be a second spelling of the
# same fact; the manifest's own rule is that legacy scripts are not authority.
_LAUNCH_NOT_PERSISTED = frozenset({"command"})

# Overlay keys that describe how an EC fact is PROJECTED onto a command
# line, not what the fact is. `--revision` vs `--hf_revision` is one fact
# under two flag names; which of them a runtime wants is the emitter's
# problem (WO-2-B3), not a Registry column. Reported, never written.
_PROJECTION_EVIDENCE_KEYS = frozenset({
    "revision_flag_form",
    "parser_flag_forms",
    "extra_llm_api_config",
})

# Top-level profile keys the ingest consumes rather than stores: the key
# selects the row, the state gates it. Listing them as "not persisted"
# would be misleading — they are read and acted on.
_PROFILE_CONSUMED = frozenset({"profile_key", "state"})

# Top-level profile keys that carry no launch truth and are deliberately
# dropped. target_profile_id_candidate is BL-052's naming proposal, not a
# Registry fact; evidence.* is assessment provenance.
_PROFILE_NOT_PERSISTED = frozenset({
    "target_profile_id_candidate", "handoff_to", "evidence",
})

# Columns a generated Agent Spec cannot be produced without. Derived from
# the revision field set so the worklist cannot drift from what the
# generator actually reads.
_LAUNCH_RELEVANT_COLUMNS = GENERATOR_RELEVANT_PROFILE_FIELDS


class ManifestIngestError(ValueError):
    """Named sanitized failure for a manifest that cannot be ingested."""


@dataclass
class ProfileIngestResult:
    """Outcome for one manifest profile."""

    profile_key: str
    status: str                      # WRITTEN | UNCHANGED | REFUSED | SKIPPED
    reason: Optional[str] = None
    revision_before: Optional[str] = None
    revision_after: Optional[str] = None
    written: dict[str, Any] = field(default_factory=dict)
    nulled: tuple[str, ...] = ()
    cli_flag_keys: tuple[str, ...] = ()
    not_persisted: tuple[str, ...] = ()
    unmapped: tuple[str, ...] = ()
    resolution_required: tuple[str, ...] = ()
    # Per launch key: "BASE" or "OVERLAY:<source>". Only the keys the
    # overlay could have supplied are listed — a report of every base key
    # would bury the six facts that came from somewhere new.
    sources: dict[str, str] = field(default_factory=dict)
    # Overlay keys describing a flag form rather than a fact (M4).
    projection_evidence: dict[str, Any] = field(default_factory=dict)
    cli_flags_before: Optional[str] = None
    cli_flags_after: Optional[str] = None


@dataclass
class IngestReport:
    """Outcome for the whole run."""

    manifest_path: str
    results: list[ProfileIngestResult] = field(default_factory=list)

    @property
    def written(self) -> list[ProfileIngestResult]:
        return [r for r in self.results if r.status == "WRITTEN"]

    @property
    def refused(self) -> list[ProfileIngestResult]:
        return [r for r in self.results if r.status == "REFUSED"]

    @property
    def unchanged(self) -> list[ProfileIngestResult]:
        return [r for r in self.results if r.status == "UNCHANGED"]

    @property
    def skipped(self) -> list[ProfileIngestResult]:
        return [r for r in self.results if r.status == "SKIPPED"]

    @property
    def ok(self) -> bool:
        """True when nothing was refused. An empty worklist is NOT required —
        RESOLUTION_REQUIRED is an AP-5 worklist, not a failure."""
        return not self.refused

    @property
    def unmapped_keys(self) -> tuple[str, ...]:
        seen: set[str] = set()
        for result in self.results:
            seen.update(result.unmapped)
        return tuple(sorted(seen))


def _is_evidenced(value: Any) -> bool:
    """True when the manifest states an actual value.

    ``UNRECORDED`` is unknown and ``None`` is evidenced absence; neither is
    an evidenced value, and the two are handled separately by the caller.
    """
    return value is not None and value != UNRECORDED


def _swap_port(url: Optional[str], port: Optional[int]) -> Optional[str]:
    """Re-point a URL at a new port, keeping scheme/host/path.

    The host is machine topology the manifest does not own, so it is
    preserved rather than reconstructed. A NULL port means the row states
    no endpoint at all, so the URL goes with it.
    """
    if port is None:
        return None
    if not url:
        return None
    parts = urlsplit(url)
    host = parts.hostname or ""
    netloc = f"{host}:{port}"
    if parts.username:
        credentials = parts.username
        if parts.password:
            credentials = f"{credentials}:{parts.password}"
        netloc = f"{credentials}@{netloc}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def load_manifest(manifest_path: Path) -> dict[str, Any]:
    """Parse the manifest, refusing anything that is not the expected shape."""
    try:
        raw = yaml.safe_load(Path(manifest_path).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise ManifestIngestError(f"manifest unreadable: {error}") from None
    if not isinstance(raw, dict):
        raise ManifestIngestError("manifest root must be a mapping")
    profiles = raw.get("profiles")
    if not isinstance(profiles, list) or not profiles:
        raise ManifestIngestError("manifest carries no 'profiles' list")
    return raw


def load_addendum(addendum_path: Path) -> dict[str, dict[str, Any]]:
    """Parse the BL-050 evidence overlay into ``profile_key -> {key: entry}``.

    The overlay is additive evidence recovered after the base manifest was
    frozen (ruling 2026-09-06: the frozen manifest stays byte-stable). Each
    entry is ``{value, source, base_line?, note?}``; ``source`` is mandatory
    because an overlay value with no provenance is indistinguishable from a
    guess, which is the one thing this file exists not to be.
    """
    try:
        raw = yaml.safe_load(Path(addendum_path).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise ManifestIngestError(f"addendum unreadable: {error}") from None
    if not isinstance(raw, dict):
        raise ManifestIngestError("addendum root must be a mapping")
    profiles = raw.get("profiles")
    if not isinstance(profiles, list) or not profiles:
        raise ManifestIngestError("addendum carries no 'profiles' list")

    overlay: dict[str, dict[str, Any]] = {}
    for profile in profiles:
        key = profile.get("profile_key")
        if not key:
            raise ManifestIngestError("addendum profile without profile_key")
        launch = profile.get("launch") or {}
        if not isinstance(launch, dict):
            raise ManifestIngestError(f"addendum '{key}': launch must be a mapping")
        for name, entry in launch.items():
            if not isinstance(entry, dict) or "value" not in entry:
                raise ManifestIngestError(
                    f"addendum '{key}.{name}': entry must be a mapping with 'value'"
                )
            if not entry.get("source"):
                raise ManifestIngestError(
                    f"addendum '{key}.{name}': entry must state a 'source'"
                )
        overlay[key] = launch
    return overlay


def _normalise_mounts(value: Any) -> tuple[dict[str, str], list[str]]:
    """Split a manifest ``mounts`` mapping into real mounts and assertions.

    Returns (mounts, dropped_keys). A mount is ``name -> "host:container[:ro]"``.
    The base manifest also uses this mapping for a NEGATIVE assertion —
    ``external_tiktoken_cache: false``, i.e. "the legacy mount is not
    required" (L57-58). That is not a mount: admitting it would make the
    mapping polymorphic (str | bool) for no gain, since its entire positive
    content is already expressed by the mounts map not containing a tiktoken
    entry. Such keys are dropped and reported, never coerced.
    """
    if not isinstance(value, dict):
        return {}, []
    mounts: dict[str, str] = {}
    dropped: list[str] = []
    for name, spec in value.items():
        if isinstance(spec, str) and _is_evidenced(spec):
            mounts[name] = spec
        else:
            dropped.append(name)
    return mounts, dropped


def _merge_launch(
    base_launch: dict[str, Any], overlay_launch: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, str], dict[str, Any]]:
    """Merge base manifest launch facts with the additive overlay.

    Rule (M1), per key:
      * base evidenced            -> base wins, source BASE
      * base UNRECORDED/absent    -> overlay value, source OVERLAY:<source>
      * both evidenced and equal  -> base wins, no conflict
      * both evidenced, different -> ManifestIngestError (OVERLAY_CONFLICT)

    ``mounts`` is compared after normalisation: a base mapping carrying only
    a negative assertion evidences no mount, so there is nothing for the
    overlay to contradict. Projection-evidence keys are removed here and
    handled by the caller — they are not launch facts at all.

    Returns (merged_launch, sources, projection_evidence).
    """
    merged = dict(base_launch)
    sources: dict[str, str] = {}
    projection: dict[str, Any] = {}

    for name, entry in overlay_launch.items():
        value = entry["value"]
        origin = f"OVERLAY:{entry['source']}"
        if name in _PROJECTION_EVIDENCE_KEYS:
            projection[name] = value
            continue

        base_value = base_launch.get(name)
        if name == "mounts":
            base_mounts, _ = _normalise_mounts(base_value)
            base_evidenced = bool(base_mounts)
            base_comparable: Any = base_mounts
            overlay_comparable, _ = _normalise_mounts(value)
        else:
            base_evidenced = _is_evidenced(base_value)
            base_comparable = base_value
            overlay_comparable = value

        if base_evidenced:
            if base_comparable != overlay_comparable:
                raise ManifestIngestError(
                    f"OVERLAY_CONFLICT on launch.{name}: base {base_comparable!r} "
                    f"!= overlay {overlay_comparable!r}. The overlay is additive "
                    "and may only fill UNRECORDED facts."
                )
            sources[name] = "BASE"
            continue

        merged[name] = value
        sources[name] = origin
    return merged, sources, projection


def _derive_endpoint(
    existing: Optional[str], port: Optional[int], template: Optional[str]
) -> Optional[str]:
    """Re-point an existing URL at ``port``, or build one from a sibling.

    B2 rule first: when the row already states a URL, only the port moves —
    the host is machine topology the manifest does not own. When the row
    states none (B2 nulled it because the base manifest had no port), the
    host and path are taken from ``template``, a sibling row of the same
    client that does state one. With no sibling the URL stays NULL rather
    than being invented: a fabricated host is unfalsifiable, and a NULL is
    a visible gap.
    """
    if port is None:
        return None
    if existing:
        return _swap_port(existing, port)
    if template:
        return _swap_port(template, port)
    return None


def _build_patch(
    profile: dict[str, Any],
    current: Any,
    overlay_launch: Optional[dict[str, Any]] = None,
    endpoint_template: Optional[str] = None,
    health_template: Optional[str] = None,
) -> tuple[dict[str, Any], list[str], list[str], list[str], dict[str, str], dict[str, Any]]:
    """Map one manifest profile to a column patch.

    Returns (patch, cli_flag_keys, not_persisted, unmapped). Raises
    ManifestIngestError for the identity mismatches that must refuse the
    profile rather than rewrite an identity.
    """
    model = profile.get("model") or {}
    runtime = profile.get("runtime") or {}
    launch, sources, projection = _merge_launch(
        profile.get("launch") or {}, overlay_launch or {}
    )
    patch: dict[str, Any] = {}
    not_persisted: list[str] = []
    unmapped: list[str] = []

    # --- identity gates -------------------------------------------------
    # The manifest names the artefact; the row names the artefact. If they
    # disagree the row is not the thing the evidence is about, and rewriting
    # either side would fabricate a match (manifest rule L15).
    artifact = model.get("artifact")
    if _is_evidenced(artifact) and artifact != current.model_id:
        raise ManifestIngestError(
            f"model.artifact {artifact!r} != row model_id {current.model_id!r}"
        )
    family = runtime.get("family")
    if _is_evidenced(family):
        canonical_family = canonical_runtime_family(family)
        if canonical_family != current.runtime:
            raise ManifestIngestError(
                f"runtime.family {family!r} -> {canonical_family!r} != row "
                f"runtime {current.runtime!r}"
            )

    # --- model.* --------------------------------------------------------
    # Evidenced model.* keys with no column and no cli_flags rule (M4 covers
    # launch.* only) are reported, never guessed into a destination.
    for key, value in model.items():
        if key not in _MODEL_MAPPED and _is_evidenced(value):
            unmapped.append(f"model.{key}")
    patch["model_revision"] = (
        model.get("revision") if _is_evidenced(model.get("revision")) else None
    )
    quantization = model.get("quantization")
    patch["quantization"] = (
        canonical_quantization(quantization) if _is_evidenced(quantization) else None
    )

    # --- runtime.* ------------------------------------------------------
    for key, value in runtime.items():
        if key in _RUNTIME_MAPPED:
            continue
        if key in _RUNTIME_NOT_PERSISTED:
            if _is_evidenced(value):
                not_persisted.append(f"runtime.{key}")
            continue
        if _is_evidenced(value):
            unmapped.append(f"runtime.{key}")
    release = runtime.get("release")
    patch["runtime_version"] = str(release) if _is_evidenced(release) else None
    image = runtime.get("image")
    patch["container_image"] = image if _is_evidenced(image) else None

    # --- launch.* : context ceiling -------------------------------------
    # vLLM says max_model_len, TensorRT-LLM says max_seq_len; same fact.
    ceiling = launch.get("max_model_len")
    if not _is_evidenced(ceiling):
        ceiling = launch.get("max_seq_len")
    patch["context_max_technical"] = ceiling if _is_evidenced(ceiling) else None

    # M3: the qualified operational value is the UI ceiling when evidenced,
    # otherwise the technical ceiling stands in. Never above it — the
    # tooling invariant enforces that and the test pins it.
    qualified = launch.get("qualified_operational_context_prompt_tokens")
    patch["context_ui_max"] = (
        qualified if _is_evidenced(qualified) else patch["context_max_technical"]
    )

    # --- launch.* : kv-cache budget -------------------------------------
    # Runtime-specific spellings of the same budget (manifest rule L17).
    budget = launch.get("gpu_memory_utilization")
    if not _is_evidenced(budget):
        budget = launch.get("free_gpu_memory_fraction")
    patch["kv_cache_budget_max_technical"] = budget if _is_evidenced(budget) else None
    patch["kv_cache_budget_ui_max"] = patch["kv_cache_budget_max_technical"]
    # kv_cache_budget_default stays untouched: a tested ceiling is not a
    # default ruling (manifest L16/L63). AP-5 decides it.

    # --- launch.* : kv-cache dtype --------------------------------------
    kv_dtype = launch.get("kv_cache_dtype")
    patch["kv_cache_dtype"] = kv_dtype if _is_evidenced(kv_dtype) else None
    if _is_evidenced(kv_dtype):
        allowed = json.loads(current.kv_cache_dtype_allowed or "[]")
        if kv_dtype not in allowed:
            patch["kv_cache_dtype_allowed"] = json.dumps([*allowed, kv_dtype])

    # --- launch.* : same-named columns ----------------------------------
    for key in ("dtype", "chat_template", "served_model_name"):
        value = launch.get(key)
        patch[key] = value if _is_evidenced(value) else None

    # Parsers: YAML null is evidenced absence and has a token; UNRECORDED
    # and a missing key are unknown and stay NULL.
    for key in ("tool_parser", "reasoning_parser"):
        if key not in launch:
            patch[key] = None
        elif launch[key] is None:
            patch[key] = "none"
        elif launch[key] == UNRECORDED:
            patch[key] = None
        else:
            patch[key] = launch[key]

    # --- launch.* : port and the URLs derived from it -------------------
    port = launch.get("endpoint_port")
    patch["port"] = port if _is_evidenced(port) else None
    patch["endpoint"] = _derive_endpoint(
        current.endpoint, patch["port"], endpoint_template
    )
    patch["health_url"] = _derive_endpoint(
        current.health_url, patch["port"], health_template
    )

    # --- launch.* : everything else evidenced -> cli_flags --------------
    # Two namespaces, because these are two kinds of fact (see
    # launch_schema.CLI_FLAGS_NAMESPACES): `runtime` is what the serve
    # command says, `container` is how the container is built around it.
    runtime_flags: dict[str, Any] = {}
    container: dict[str, Any] = {}
    for key, value in launch.items():
        if key in _LAUNCH_COLUMN_MAPPED or key in _PROJECTION_EVIDENCE_KEYS:
            continue
        if key in _LAUNCH_NOT_PERSISTED:
            if _is_evidenced(value):
                not_persisted.append(f"launch.{key}")
            continue
        if not _is_evidenced(value):
            continue

        if key == "mounts":
            mounts, dropped = _normalise_mounts(value)
            for name in dropped:
                # A negative assertion, not a mount. Its content is already
                # carried by the mount simply not being present.
                not_persisted.append(f"launch.mounts.{name}")
            if mounts:
                container["mounts"] = dict(sorted(mounts.items()))
            continue

        if key == "environment":
            if not isinstance(value, dict):
                unmapped.append(f"launch.{key}")
                continue
            # NAMES only, and never a credential's name. The value of an
            # environment variable is never recorded here; the shape
            # validator refuses the payload if a secret-looking name is.
            names = sorted(
                name for name in value if not is_secret_name(name)
            )
            skipped = sorted(name for name in value if is_secret_name(name))
            for name in skipped:
                # Says what the rule did, not what the variable is: the match
                # is a conservative substring test, so a name can be dropped
                # without being a credential (TIKTOKEN_RS_CACHE_DIR contains
                # TOKEN). False positives cost a reported fact; a false
                # negative would record a pointer to a secret.
                not_persisted.append(
                    f"launch.environment.{name} (matches secret-name pattern)"
                )
            if names:
                container["env_names"] = names
            continue

        if isinstance(value, (dict, list)):
            # No rule for a nested launch value outside the two handled
            # above; reported rather than flattened into a runtime flag.
            unmapped.append(f"launch.{key}")
            continue
        runtime_flags[key] = value

    cli_flags: dict[str, Any] = {}
    if runtime_flags:
        cli_flags["runtime"] = dict(sorted(runtime_flags.items()))
    if container:
        cli_flags["container"] = dict(sorted(container.items()))
    patch["cli_flags"] = json.dumps(cli_flags, sort_keys=True)

    # --- derived lifecycle scripts (R7) ---------------------------------
    if current.container_name:
        patch["start_script"] = f"{current.container_name}_start.sh"
    stop_script = {"vllm": "vllm_stop.sh", "tensorrt": "trt_stop.sh"}.get(
        current.runtime
    )
    if stop_script:
        patch["stop_script"] = stop_script

    for key, value in profile.items():
        if key in _PROFILE_CONSUMED or key in ("model", "runtime", "launch"):
            continue
        if key in _PROFILE_NOT_PERSISTED:
            if _is_evidenced(value):
                not_persisted.append(key)
        else:
            unmapped.append(key)

    # Reported as dotted paths so a report line names where the flag sits.
    flag_paths = [f"runtime.{k}" for k in sorted(runtime_flags)]
    flag_paths += [f"container.{k}" for k in sorted(container)]
    return patch, flag_paths, not_persisted, unmapped, sources, projection


def _endpoint_templates(
    tooling: Any, current: Any
) -> tuple[Optional[str], Optional[str]]:
    """Find a sibling row of the same client that states a URL.

    Used only when a row gains a port but has no URL of its own to re-point.
    The sibling supplies host and path; the manifest supplies the port. A
    same-client row is the narrowest defensible donor — client_id is what
    binds a set of rows to one machine.
    """
    endpoint = health = None
    for other in tooling.list_instances():
        if other.runtime_profile_id == current.runtime_profile_id:
            continue
        if other.client_id != current.client_id:
            continue
        endpoint = endpoint or other.endpoint
        health = health or other.health_url
        if endpoint and health:
            break
    return endpoint, health


def ingest_launch_manifest(
    tooling: Any,
    manifest_path: Path,
    *,
    profile_keys: Optional[list[str]] = None,
    addendum_path: Optional[Path] = None,
) -> IngestReport:
    """Write BL-052 frozen launch truth onto the canonical Registry rows.

    ``tooling`` is a RegistryTooling — the sanctioned validated write path.
    ``manifest_path`` is explicit; there is no default, because a default
    would let a run silently ingest a manifest nobody named.
    ``addendum_path`` is the optional BL-050 evidence overlay: additive
    facts recovered after the base manifest was frozen. It may only FILL
    values the base marks UNRECORDED — it never overrides the base, and a
    disagreement refuses the profile rather than picking a winner.
    ``profile_keys`` restricts the run to those profile_keys.

    Rows are never created or deleted. A FROZEN profile whose row is absent
    is refused, not inserted: the Registry PK set is owned elsewhere.
    """
    manifest = load_manifest(manifest_path)
    overlay = load_addendum(addendum_path) if addendum_path else {}
    report = IngestReport(manifest_path=str(manifest_path))

    # An overlay profile that the base does not carry as FROZEN has nothing
    # to be additive to. Refused by name rather than silently ignored: a
    # typo'd profile_key would otherwise look like a successful no-op.
    frozen_keys = {
        p.get("profile_key") for p in manifest["profiles"]
        if p.get("state") == INGESTIBLE_STATE
    }
    for key in sorted(set(overlay) - frozen_keys):
        if profile_keys is not None and key not in profile_keys:
            continue
        report.results.append(ProfileIngestResult(
            profile_key=key, status="REFUSED",
            reason=(
                "overlay names a profile that the base manifest does not carry "
                f"as {INGESTIBLE_STATE}; the overlay is additive only"
            ),
        ))

    for profile in manifest["profiles"]:
        key = profile.get("profile_key")
        if profile_keys is not None and key not in profile_keys:
            continue

        state = profile.get("state")
        if state != INGESTIBLE_STATE:
            report.results.append(ProfileIngestResult(
                profile_key=key, status="SKIPPED",
                reason=f"state={state} (only {INGESTIBLE_STATE} is ingested)",
            ))
            continue

        current = tooling.get_instance(key)
        if current is None:
            report.results.append(ProfileIngestResult(
                profile_key=key, status="REFUSED",
                reason="no Registry row for this profile_key; ingest never creates rows",
            ))
            continue

        endpoint_template, health_template = _endpoint_templates(tooling, current)
        try:
            (patch, cli_keys, not_persisted, unmapped, sources,
             projection) = _build_patch(
                profile, current, overlay.get(key),
                endpoint_template, health_template,
            )
        except (ManifestIngestError, LaunchVocabularyError) as error:
            report.results.append(ProfileIngestResult(
                profile_key=key, status="REFUSED", reason=str(error),
            ))
            continue

        revision_before = profile_revision(current)
        cli_flags_before = current.cli_flags

        # Idempotence: send only what actually differs. A second run finds
        # nothing to send and issues no write at all.
        changed = {
            name: value for name, value in patch.items()
            if getattr(current, name) != value
        }
        if not changed:
            after = tooling.get_instance(key)
            report.results.append(ProfileIngestResult(
                profile_key=key, status="UNCHANGED",
                revision_before=revision_before,
                revision_after=profile_revision(after),
                cli_flag_keys=tuple(cli_keys),
                not_persisted=tuple(sorted(not_persisted)),
                unmapped=tuple(sorted(unmapped)),
                resolution_required=_resolution_required(after),
                sources=sources,
                projection_evidence=projection,
                cli_flags_before=cli_flags_before,
                cli_flags_after=after.cli_flags,
            ))
            continue

        try:
            tooling.update_instance(key, **changed)
        except Exception as error:  # noqa: BLE001 - reported, never swallowed
            report.results.append(ProfileIngestResult(
                profile_key=key, status="REFUSED",
                reason=f"validated write rejected: {error}",
                revision_before=revision_before,
            ))
            continue

        after = tooling.get_instance(key)
        report.results.append(ProfileIngestResult(
            profile_key=key, status="WRITTEN",
            revision_before=revision_before,
            revision_after=profile_revision(after),
            written={k: v for k, v in changed.items() if v is not None},
            nulled=tuple(sorted(k for k, v in changed.items() if v is None)),
            cli_flag_keys=tuple(cli_keys),
            not_persisted=tuple(sorted(not_persisted)),
            unmapped=tuple(sorted(unmapped)),
            resolution_required=_resolution_required(after),
            sources=sources,
            projection_evidence=projection,
            cli_flags_before=cli_flags_before,
            cli_flags_after=after.cli_flags,
        ))
        logger.info(
            "manifest ingest: '%s' updated (%d columns)", key, len(changed)
        )

    return report


def _resolution_required(instance: Any) -> tuple[str, ...]:
    """Launch-relevant columns still NULL after ingest.

    The AP-5 worklist: facts a generated Agent Spec needs that BL-052 did
    not evidence. Not a failure — the whole point of writing NULL rather
    than a legacy default is that the gap becomes visible here.
    """
    return tuple(sorted(
        name for name in _LAUNCH_RELEVANT_COLUMNS
        if getattr(instance, name, None) is None
    ))
