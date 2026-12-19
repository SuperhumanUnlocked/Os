"""
BL-052 frozen launch manifest -> S0 Registry canonical launch columns.

What this is:
  The one-way import of evidence-backed launch truth. The manifest is the
  authority for what a Model x Runtime profile was actually launched with;
  this module writes that truth onto the six canonical rows and reports
  everything it could not write.

Three values, three meanings — never collapsed:
  * an evidenced value      -> written to its column
  * the string ``UNRECORDED`` -> NO WRITE: the column keeps whatever it
    holds and the report lists it as ``UNRECORDED_SKIPPED``. The freeze
    evidenced nothing, and rule L18 forbids inferring a value from a legacy
    default; a silent manifest is no authority over the absence either.
  * YAML ``null``           -> evidenced ABSENCE. Where the column has an
    explicit-absence token (the parsers' ``none``) that token is written;
    otherwise it degrades to NULL, and the report says so.

What it never does:
  Create or delete rows. Write the legacy ``*_ui_value``/``*_ui_min``
  columns, sedcard fields other than ``quantization`` (which is launch
  truth, see launch_schema), or worker
  governance. Write ``port``, ``endpoint`` or ``health_url``: the LLM port is
  deployment convention the operator owns, and an
  evidenced ``endpoint_port`` is reported as projection evidence about the
  freeze, never as authority over what the row serves on now. Every write
  goes through ``RegistryTooling.update_instance``, the sanctioned validated
  path — never ``RegistryStore`` directly.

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

import yaml

from os_organism.EC.registry.launch_schema import (
    GENERATOR_RELEVANT_PROFILE_FIELDS,
    CliFlagsShapeError,
    LaunchVocabularyError,
    canonical_quantization,
    canonical_runtime_family,
    is_secret_name,
    load_launch_yaml,
    parse_cli_flags,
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
})
# `command` is implied by start_script and would be a second spelling of the
# same fact; the manifest's own rule is that legacy scripts are not authority.
#
# BL-050 AP-3 WO-3-B1b reclassifies `model_native_max_position_embeddings`
# (D3, ruling F4). It is a property OF THE MODEL — the checkpoint's own
# positional-embedding ceiling — not a launch argument: no runtime accepts
# it on a command line, and both emitters already refuse to project it.
# WO-2-B4 filed it under `cli_flags.runtime`, where it read as a serve flag
# nobody emits and had to be excluded again downstream. Dropping it here
# removes the second spelling; the operational ceiling the manifest states
# beside it (`max_seq_len` / `max_model_len`) is the fact that is persisted,
# in `context_max_technical`.
_LAUNCH_NOT_PERSISTED = frozenset({
    "command",
    "model_native_max_position_embeddings",
})

# Mounts the freeze observed and BL-050 deliberately does not carry forward.
# `trt-qwen30b-moe-fp4` bound `/tmp/bl052-qwen3-30b-a3b.yaml` to pass LlmArgs
# into the container; the generated `<container_name>.llmargs.yaml` supersedes
# it, and the host file no longer exists -- projecting it would make docker
# create an empty directory at that path and bind it read-only.
#
# It is a separate manifest key rather than an omission because the two
# statements differ: "no such mount was observed" and "this mount was observed
# and is not carried forward" need different answers from a future reader.
_HISTORICAL_MOUNTS_KEY = "historical_mounts"
HISTORICAL_NOT_PROJECTED = "HISTORICAL_NOT_PROJECTED"

# Overlay keys that describe how an EC fact is PROJECTED onto a command
# line, not what the fact is. `--revision` vs `--hf_revision` is one fact
# under two flag names; which of them a runtime wants is the emitter's
# problem (WO-2-B3), not a Registry column. Reported, never written.
_PROJECTION_EVIDENCE_KEYS = frozenset({
    "revision_flag_form",
    "parser_flag_forms",
    "extra_llm_api_config",
    # BL-050 AP-3 WO-3-B1b M7 (PM1 + PL, 2026-09-07). The LLM port is
    # DEPLOYMENT CONVENTION, not a launch fact: one LLM per device, one port
    # per runtime family, decided by the operator and unchanged by BL-050.
    # WO-2-B2's `endpoint_port -> port` mapping over-reached, and the cost was
    # measured rather than argued. The WO-3-B1b dev re-ingest did two things
    # to six operator-configured rows: it overwrote a PL-ruled 8001 with the
    # manifest's 8101 on two, and on two more -- whose `endpoint_port` the
    # freeze never recorded -- it applied the UNRECORDED rule and NULLed the
    # port outright, taking `endpoint` and `health_url` with it. Those two
    # then refused generation on REQUIRED_FIELD_NULL: port. Erasing operator
    # state because a manifest is silent about it is the worse half.
    #
    # The manifest still gets to *say* what port the freeze observed; that is
    # evidence about a past run, and it is reported here. It is not authority
    # over what the row should serve on now. `port`, `endpoint` and
    # `health_url` are written by the operator through
    # `cli update-instance` and are never touched by an ingest.
    "endpoint_port",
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
    # Columns the manifest marks UNRECORDED, so the ingest wrote nothing to
    # them (D7). Distinct from `not_persisted`, which is a fact the manifest
    # DOES state and the Registry deliberately does not store: one is a gap in
    # the evidence, the other a decision about the schema.
    unrecorded_skipped: tuple[str, ...] = ()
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


def load_manifest(manifest_path: Path) -> dict[str, Any]:
    """Parse the manifest, refusing anything that is not the expected shape."""
    try:
        raw = load_launch_yaml(Path(manifest_path).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise ManifestIngestError(f"manifest unreadable: {error}") from None
    if not isinstance(raw, dict):
        raise ManifestIngestError("manifest root must be a mapping")
    profiles = raw.get("profiles")
    if not isinstance(profiles, list) or not profiles:
        raise ManifestIngestError("manifest carries no 'profiles' list")
    return raw


@dataclass(frozen=True)
class TargetCommonFrame:
    """Target anatomy that holds for every retained profile of one client.

    PL/PM2 ruling 2026-09-07. Some launch facts are neither per-profile
    evidence nor runtime-family anatomy: the HF cache bind is a property of
    the Spark TARGET, identical on all three surviving freeze containers and
    stated by the PRP common frame. Recording it six times, once per
    profile, would make six independently-editable copies of one fact and
    guarantee that a seventh profile is added without it -- which is exactly
    how three rows arrived at AP-5 with no cache mount at all.

    Scoped by ``client_id`` because that is what a target binding is keyed
    by here; a profile of another client is left untouched.
    """

    client_id: str
    mounts: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Addendum:
    """The parsed BL-050 evidence overlay."""

    profiles: dict[str, dict[str, Any]] = field(default_factory=dict)
    common_frame: Optional[TargetCommonFrame] = None


def load_addendum(addendum_path: Path) -> Addendum:
    """Parse the BL-050 evidence overlay.

    The overlay is additive evidence recovered after the base manifest was
    frozen (ruling 2026-09-06: the frozen manifest stays byte-stable). Each
    per-profile entry is ``{value, source, base_line?, note?}``; ``source``
    is mandatory because an overlay value with no provenance is
    indistinguishable from a guess, which is the one thing this file exists
    not to be.

    ``target_common_frame`` is optional and carries the same entry shape,
    so a target-level fact is as provenanced as a per-profile one.
    """
    try:
        raw = load_launch_yaml(Path(addendum_path).read_text(encoding="utf-8"))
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
            _require_entry(entry, f"addendum '{key}.{name}'")
        overlay[key] = launch
    return Addendum(profiles=overlay, common_frame=_load_common_frame(raw))


def _require_entry(entry: Any, where: str) -> Any:
    """Validate one ``{value, source}`` overlay entry and return its value."""
    if not isinstance(entry, dict) or "value" not in entry:
        raise ManifestIngestError(f"{where}: entry must be a mapping with 'value'")
    if not entry.get("source"):
        raise ManifestIngestError(f"{where}: entry must state a 'source'")
    return entry["value"]


def _load_common_frame(raw: dict[str, Any]) -> Optional[TargetCommonFrame]:
    """Parse the optional ``target_common_frame`` block."""
    frame = raw.get("target_common_frame")
    if frame is None:
        return None
    if not isinstance(frame, dict):
        raise ManifestIngestError("target_common_frame must be a mapping")
    client_id = frame.get("client_id")
    if not client_id or not isinstance(client_id, str):
        raise ManifestIngestError(
            "target_common_frame must state the client_id it applies to; a "
            "frame with no scope would silently reach every client"
        )
    mounts: dict[str, str] = {}
    for name, entry in (frame.get("mounts") or {}).items():
        value = _require_entry(entry, f"target_common_frame.mounts.{name}")
        if not isinstance(value, str) or not _is_evidenced(value):
            raise ManifestIngestError(
                f"target_common_frame.mounts.{name} must be a "
                "'host:container[:ro]' string"
            )
        mounts[name] = value
    return TargetCommonFrame(client_id=client_id, mounts=mounts)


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


def _merge_mounts(
    common: dict[str, str], profile_mounts: dict[str, str]
) -> dict[str, str]:
    """Union the target common frame with one profile's own mounts.

    Same name + same value is the expected case, not a collision: the frame
    states what the target binds and the freeze evidence for a profile that
    ran on that target necessarily shows the same bind. Same name + a
    different value is a genuine disagreement about one target, and neither
    side may quietly win -- so the merge order is deliberately NOT
    load-bearing, and "profile on top" is only ever reachable for values
    that are already equal.
    """
    merged = dict(common)
    for name, spec in profile_mounts.items():
        existing = merged.get(name)
        if existing is not None and existing != spec:
            raise ManifestIngestError(
                f"MOUNT_CONFLICT on {name}: target common frame says "
                f"{existing!r}, profile evidence says {spec!r}"
            )
        merged[name] = spec
    return merged


def _build_patch(
    profile: dict[str, Any],
    current: Any,
    overlay_launch: Optional[dict[str, Any]] = None,
    common_frame: Optional[TargetCommonFrame] = None,
) -> tuple[dict[str, Any], list[str], list[str], list[str], dict[str, str], dict[str, Any]]:
    """Map one manifest profile to a column patch.

    Returns (patch, cli_flag_keys, not_persisted, unmapped). Raises
    ManifestIngestError for the identity mismatches that must refuse the
    profile rather than rewrite an identity.

    ``common_frame`` is target anatomy: its mounts are applied to every
    profile of its ``client_id``, including profiles the overlay says
    nothing about at all -- which is the whole point, since the three rows
    that reached AP-5 without an HF-cache mount are exactly the three the
    freeze recorded no mounts for.
    """
    model = profile.get("model") or {}
    runtime = profile.get("runtime") or {}
    launch, sources, projection = _merge_launch(
        profile.get("launch") or {}, overlay_launch or {}
    )
    patch: dict[str, Any] = {}
    # Columns the manifest is silent about. Reported, never written (D7).
    unrecorded_skipped: list[str] = []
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

    def write_if_evidenced(column: str, value: Any) -> bool:
        """Write a column only when the manifest actually states its value.

        BL-050 AP-3 WO-3-B2b (concept D7): **UNRECORDED = NO WRITE.** The
        ingest owns a field only when it has an authoritative source value for
        it; "BL-052 recorded nothing here" is not a value, and writing NULL for
        it made the ingest an authority on the absence as well as on the fact.

        The earlier rule -- UNRECORDED clears the column, because "a wrong
        value is worse than an absent one" -- was right for its one job: the
        26.03 purge in WO-2-B2, which cleared the stale legacy defaults once.
        That purge stands and does not need repeating on every run. What the
        rule cost afterwards was every operator value in a column the freeze
        happens to be silent about, erased by a re-ingest that was supposed to
        be idempotent. WO-3-B1b M7 removed `port` from the ingest for exactly
        this reason; this generalises the fix rather than naming one more
        column.

        Returns True when the column was written, so the caller can chain a
        dependent default onto the same evidence.
        """
        if _is_evidenced(value):
            patch[column] = value
            return True
        unrecorded_skipped.append(column)
        return False

    # --- model.* --------------------------------------------------------
    # Evidenced model.* keys with no column and no cli_flags rule (M4 covers
    # launch.* only) are reported, never guessed into a destination.
    for key, value in model.items():
        if key not in _MODEL_MAPPED and _is_evidenced(value):
            unmapped.append(f"model.{key}")
    write_if_evidenced("model_revision", model.get("revision"))
    quantization = model.get("quantization")
    write_if_evidenced(
        "quantization",
        canonical_quantization(quantization) if _is_evidenced(quantization) else None,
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
    write_if_evidenced(
        "runtime_version", str(release) if _is_evidenced(release) else None
    )
    write_if_evidenced("container_image", runtime.get("image"))

    # --- launch.* : context ceiling -------------------------------------
    # vLLM says max_model_len, TensorRT-LLM says max_seq_len; same fact.
    ceiling = launch.get("max_model_len")
    if not _is_evidenced(ceiling):
        ceiling = launch.get("max_seq_len")
    write_if_evidenced("context_max_technical", ceiling)

    # M3: the qualified operational value is the UI ceiling when evidenced,
    # otherwise the technical ceiling stands in. Never above it — the
    # tooling invariant enforces that and the test pins it. With neither
    # evidenced there is nothing to stand in FOR, so the column is skipped
    # rather than defaulted from a value that is itself absent.
    qualified = launch.get("qualified_operational_context_prompt_tokens")
    if not write_if_evidenced("context_ui_max", qualified):
        if _is_evidenced(ceiling):
            patch["context_ui_max"] = ceiling
            unrecorded_skipped.remove("context_ui_max")

    # --- launch.* : kv-cache budget -------------------------------------
    # Runtime-specific spellings of the same budget (manifest rule L17).
    budget = launch.get("gpu_memory_utilization")
    if not _is_evidenced(budget):
        budget = launch.get("free_gpu_memory_fraction")
    if write_if_evidenced("kv_cache_budget_max_technical", budget):
        patch["kv_cache_budget_ui_max"] = budget
    else:
        unrecorded_skipped.append("kv_cache_budget_ui_max")
    # kv_cache_budget_default stays untouched: a tested ceiling is not a
    # default ruling (manifest L16/L63). AP-5 decides it.

    # --- launch.* : kv-cache dtype --------------------------------------
    kv_dtype = launch.get("kv_cache_dtype")
    write_if_evidenced("kv_cache_dtype", kv_dtype)
    if _is_evidenced(kv_dtype):
        allowed = json.loads(current.kv_cache_dtype_allowed or "[]")
        if kv_dtype not in allowed:
            patch["kv_cache_dtype_allowed"] = json.dumps([*allowed, kv_dtype])

    # --- launch.* : same-named columns ----------------------------------
    for key in ("dtype", "chat_template", "served_model_name"):
        write_if_evidenced(key, launch.get(key))

    # Parsers: YAML null is evidenced absence and has a token; UNRECORDED
    # and a missing key are unknown and stay NULL.
    for key in ("tool_parser", "reasoning_parser"):
        if key in launch and launch[key] is None:
            # YAML null: "this profile uses no parser" is a FACT, and the
            # column has a token for it. Unchanged by D7 -- an evidenced
            # absence is evidence.
            patch[key] = "none"
        elif key not in launch or launch[key] == UNRECORDED:
            unrecorded_skipped.append(key)
        else:
            patch[key] = launch[key]

    # `port`, `endpoint` and `health_url` are deliberately absent from the
    # patch (M7). They are operator-owned deployment convention; an evidenced
    # `endpoint_port` is reported as projection evidence below and written
    # nowhere.

    # --- launch.* : everything else evidenced -> cli_flags --------------
    # Two namespaces, because these are two kinds of fact (see
    # launch_schema.CLI_FLAGS_NAMESPACES): `runtime` is what the serve
    # command says, `container` is how the container is built around it.
    runtime_flags: dict[str, Any] = {}
    container: dict[str, Any] = {}
    # Seeded from the target common frame, so a profile whose freeze recorded
    # no mounts at all still receives the target's anatomy. The per-profile
    # `mounts` key merges into this below.
    mounts: dict[str, str] = (
        dict(common_frame.mounts)
        if common_frame is not None and common_frame.client_id == current.client_id
        else {}
    )
    for key, value in launch.items():
        if key in _LAUNCH_COLUMN_MAPPED:
            continue
        if key in _PROJECTION_EVIDENCE_KEYS:
            # The overlay's projection values arrive already collected by
            # `_merge_launch` and carry the richer note, so they win; this
            # fills in a key the BASE evidences and the overlay does not.
            # Without it a base-only projection fact would be dropped in
            # silence, which is the one thing this ingest never does.
            if _is_evidenced(value):
                projection.setdefault(key, value)
            continue
        if key in _LAUNCH_NOT_PERSISTED:
            if _is_evidenced(value):
                not_persisted.append(f"launch.{key}")
            continue
        if not _is_evidenced(value):
            continue

        if key == _HISTORICAL_MOUNTS_KEY:
            # Observed at freeze time, deliberately not carried forward.
            # Reported by name so the drop is a stated decision rather than a
            # gap someone later "fixes" by re-adding a dead host path.
            historical, _ = _normalise_mounts(value)
            for name in sorted(historical):
                not_persisted.append(
                    f"launch.{_HISTORICAL_MOUNTS_KEY}.{name} "
                    f"({HISTORICAL_NOT_PROJECTED})"
                )
            continue

        if key == "mounts":
            profile_mounts, dropped = _normalise_mounts(value)
            for name in dropped:
                # A negative assertion, not a mount. Its content is already
                # carried by the mount simply not being present.
                not_persisted.append(f"launch.mounts.{name}")
            mounts = _merge_mounts(mounts, profile_mounts)
            continue

        if key == "environment":
            if not isinstance(value, dict):
                unmapped.append(f"launch.{key}")
                continue
            # BL-050 AP-5 WO-5-B0 M1. `environment` now carries VALUES, and
            # a non-secret value is the launch fact itself: without
            # TIKTOKEN_RS_CACHE_DIR=/tiktoken-cache the generated script
            # emitted a bare `--env TIKTOKEN_RS_CACHE_DIR` that forwarded
            # nothing, because no device sets it.
            #
            # A secret NAME here refuses the profile instead of being
            # filtered past. Under the old names-only rule dropping it was
            # safe -- no value existed to leak. Now the mapping holds values,
            # so a secret name means an evidence file has a credential in it,
            # and the honest answer is to fail rather than to quietly ingest
            # the rest of the mapping and leave the credential sitting in a
            # file nobody was told about.
            secrets = sorted(name for name in value if is_secret_name(name))
            if secrets:
                raise ManifestIngestError(
                    f"SECRET_IN_ENVIRONMENT: launch.environment names {secrets}, "
                    "whose value must never be recorded. Remove it from the "
                    "evidence file; a credential reaches the container through "
                    "the family env mechanism, not the Registry."
                )
            bad = sorted(
                name for name, item in value.items() if not isinstance(item, str)
            )
            if bad:
                raise ManifestIngestError(
                    f"launch.environment values must be strings; {bad} are not. "
                    "The value is rendered verbatim into a shell command line, "
                    "so there is no safe coercion to guess."
                )
            if value:
                container["env"] = dict(sorted(value.items()))
            continue

        if isinstance(value, (dict, list)):
            # No rule for a nested launch value outside the two handled
            # above; reported rather than flattened into a runtime flag.
            unmapped.append(f"launch.{key}")
            continue
        runtime_flags[key] = value

    # Assembled after the loop, not inside the `mounts` branch: the frame
    # must reach a profile whose launch block carries no `mounts` key at all
    # (UNRECORDED), and that profile never enters the branch.
    if mounts:
        container["mounts"] = dict(sorted(mounts.items()))

    cli_flags: dict[str, Any] = {}
    if runtime_flags:
        cli_flags["runtime"] = dict(sorted(runtime_flags.items()))
    if container:
        cli_flags["container"] = dict(sorted(container.items()))
    # NO WRITE when nothing was evidenced (BL-050 AP-X, ruling F4). An empty
    # dict is the ABSENCE of evidence, not evidence of absence, and the two
    # differ in exactly the case that matters: a row whose `cli_flags` an
    # operator curated by hand, against a manifest profile that evidences no
    # `launch.*` key this ingest maps here. Writing `{}` there is the ingest
    # deleting a fact it never had an opinion about -- the same class of error
    # as writing NULL over an unevidenced column, which every other field in
    # this function is already careful not to do.
    #
    # Deliberately `if cli_flags` and not `if cli_flags != current.cli_flags`:
    # a genuinely evidenced empty result cannot occur (each of the two
    # namespaces is added only when non-empty), so emptiness here always means
    # "no evidenced key contributed" and never "evidence says: nothing".
    try:
        existing_flags = parse_cli_flags(current.cli_flags if current.cli_flags is not None else "{}")
    except CliFlagsShapeError as error:
        raise ManifestIngestError(str(error)) from None
    if "composition" in existing_flags:
        prior = {key: section for key, section in existing_flags.items() if key != "composition"}
        if (cli_flags and cli_flags != prior) or any(
            key in patch and patch[key] != getattr(current, key)
            for key in ("model_id", "model_revision", "container_image", "runtime", "device")
        ):
            raise ManifestIngestError("launch ingest cannot replace a composed launch without complete evidence")
    elif cli_flags:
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
    return (patch, flag_paths, not_persisted, unmapped, sources, projection,
            tuple(sorted(set(unrecorded_skipped))))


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
    addendum = load_addendum(addendum_path) if addendum_path else Addendum()
    overlay = addendum.profiles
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

        try:
            (patch, cli_keys, not_persisted, unmapped, sources,
             projection, unrecorded) = _build_patch(
                profile, current, overlay.get(key), addendum.common_frame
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
                unrecorded_skipped=unrecorded,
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
            unrecorded_skipped=unrecorded,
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
