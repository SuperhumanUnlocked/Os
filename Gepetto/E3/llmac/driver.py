"""LLMAC execution driver sequencing a measurement run (concept §3.5).

Composes existing pieces only. A contract outcome (INVALID, readiness timeout) is
a typed result; exceptions are reserved for defects.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from urllib.parse import urlsplit, urlunsplit

from Gepetto.E3.llmac import evidence as store
from Gepetto.E3.llmac.identity import (
    SERVED_MODEL_NAME_SOURCE_FIELDS,
    IdValidationError,
    derive_served_model_name,
)
from Gepetto.E3.llmac import d21
from Gepetto.E3.llmac.contracts import fc_observation_v1 as fc
from Gepetto.E3.llmac.manifest import validate_probe_results
from Gepetto.E3.llmac.ports.audit import (
    AssessmentCompleted,
    AssessmentStarted,
    RunCompleted,
    RunInvalid,
    RuntimeStartRequested,
)
from Gepetto.E3.llmac.ports.lifecycle import LaunchInstruction, PreparedRun
from Gepetto.E3.llmac.subjects import API_IDENTITY_FIELD
from Gepetto.E3.llmac.validity import (
    IDENTITY_CONTROL_MODEL,
    evaluate_identity_validity,
    evaluate_response_contract,
)

PROBE_PAYLOAD_VERSION = "s1-boot-probe@v1"

MODELS_PATH = "/v1/models"

# No model key: the served_model_name rides on the snapshot and is injected at send time,
# so no payload in this module can address a subject it was not prepared for.
DEFAULT_PROBE_PAYLOAD = {
    "messages": [{"role": "user", "content": "Reply with the single word: ready"}],
    "max_tokens": 16,
    "temperature": 0.0,
    "stream": False,
}

# Versioned FC probe specs (PROBE_PLANS.md §W2). A spec is a fixed ordered set of
# requests; the driver runs each and scores the pair. The probe version rides on
# the snapshot (sampling_regime_defaults.probe_version), never in driver logic.
_GET_WEATHER_TOOL = {
    "type": "function",
    "function": {
        "name": "get_weather",
        "description": "Get the current weather for a city.",
        "parameters": {
            "type": "object",
            "properties": {"city": {"type": "string", "description": "City name"}},
            "required": ["city"],
        },
    },
}


def _fc_payload(prompt: str) -> dict:
    return {
        "messages": [{"role": "user", "content": prompt}],
        "tools": [_GET_WEATHER_TOOL],
        "tool_choice": "auto",
        # v2 raised max_tokens 64→512 so reasoning tokens no longer truncate content (finding 22).
        "max_tokens": 512,
        "temperature": 0.0,
        "stream": False,
    }


PREFILL_MIN_PROMPT_TOKENS = 8000

# One deterministic sentence, repeated to a large fixed input. The exact token count
# varies per tokenizer, so the criterion reads the RESPONSE (prompt_tokens), not the
# input length. Repeated enough that any reasonable tokenizer clears 8000.
_PREFILL_SENTENCE = (
    "The assessment gate records what a runtime actually did, so every measured claim "
    "carries the evidence that confirms it rather than merely benefiting from it. "
)


def _prefill_payload() -> dict:
    long_input = _PREFILL_SENTENCE * 600
    return {
        "messages": [
            {"role": "user", "content": long_input + "\n\nReply with the single word: acknowledged."}
        ],
        "max_tokens": 64,
        "temperature": 0.0,
        "stream": False,
    }


def _boot_payload() -> dict:
    return {
        "messages": [{"role": "user", "content": "Reply with the single word: ready"}],
        "max_tokens": 16,
        "temperature": 0.0,
        "stream": False,
    }


PROBE_SPECS = {
    "PROBE-2-v2": {
        "version": "PROBE-2-v2",
        "scorer": "fc",
        "requests": (
            {
                "name": "fc-positive",
                "kind": "positive",
                "payload": _fc_payload("What is the weather in Berlin right now?"),
                # The expectation belongs to the spec version, never to the evaluator.
                "expected_call": {"name": "get_weather", "arguments": {"city": "Berlin"}},
            },
            {"name": "fc-negative", "kind": "negative", "payload": _fc_payload("What is the capital of France?")},
        ),
    },
    "PROBE-3-v1": {
        "version": "PROBE-3-v1",
        "scorer": "prefill",
        "requests": (
            {"name": "boot", "kind": "boot", "payload": _boot_payload()},
            {"name": "prefill", "kind": "prefill", "payload": _prefill_payload()},
        ),
    },
}

# Finding 29: a pseudo-call is a call-SHAPED payload rendered into content, not the
# bare function name appearing while the model reasons. Match shape, scope to content.
_CALL_SHAPE_RE = re.compile(
    r'<tool_call\b|"name"\s*:\s*"[^"]+"\s*,\s*"arguments"|"arguments"\s*:\s*[\[{]|"function"\s*:\s*\{'
)


def pseudo_call_in_content(content: str) -> bool:
    return bool(_CALL_SHAPE_RE.search(content or ""))


def fc_expectation(version: str) -> dict:
    """The D21 expectation this probe version declares. The evaluator invents nothing."""
    positive = next(
        request for request in PROBE_SPECS[version]["requests"] if request["kind"] == "positive"
    )
    return {
        "probe_version": version,
        "expected_name": positive["expected_call"]["name"],
        "expected_arguments": dict(positive["expected_call"]["arguments"]),
    }


def score_fc_probe(version: str, request: dict, result) -> dict:
    """One observed FC request, recorded and normalized. It carries no verdict.

    D21 is the sole normative authority for v2 records: a second, weaker per-probe verdict
    could disagree with it on name, arguments, finish semantics or answer channel.
    """
    content = getattr(result, "content", "") or ""
    calls = fc.normalize_tool_calls(getattr(result, "tool_calls", ()))
    return {
        fc.SCHEMA_FIELD: fc.SCHEMA_V2,
        "probe_id": f"{version}:{request['name']}",
        "kind": request["kind"],
        "carried_by": result.carried_by,
        "finish_reason": result.finish_reason,
        "status": result.status,
        "latency_s": result.latency_s,
        "tool_calls": calls,
        "tool_calls_present": bool(calls),
        "tool_calls_count": len(calls),
        "pseudo_call_in_content": pseudo_call_in_content(content),
    }


def _prompt_tokens(result) -> int | None:
    """Usage lives only in the raw body; the client DTO does not surface it."""
    body = getattr(result, "body", "") or ""
    try:
        usage = (json.loads(body) or {}).get("usage") or {}
    except ValueError:
        return None
    value = usage.get("prompt_tokens")
    return value if isinstance(value, int) else None


def score_prefill_probe(version: str, request: dict, result) -> dict:
    """P-3 prefill. Boot request is recorded plainly; prefill request gets the verdict."""
    base = {
        "probe_id": f"{version}:{request['name']}",
        "kind": request["kind"],
        "carried_by": getattr(result, "carried_by", ""),
        "finish_reason": result.finish_reason,
        "status": result.status,
        "latency_s": result.latency_s,
        "ttft_s": getattr(result, "ttft_s", None),
    }
    if request["kind"] != "prefill":
        return base

    content = getattr(result, "content", "") or ""
    prompt_tokens = _prompt_tokens(result)
    completed = result.status is not None and 200 <= result.status < 300 and not getattr(result, "error", "")
    non_empty = bool(content.strip())
    verdict = "PASS" if (completed and prompt_tokens is not None and prompt_tokens >= PREFILL_MIN_PROMPT_TOKENS and non_empty) else "FAIL"
    base.update(
        {
            "prompt_tokens": prompt_tokens,
            "completion_non_empty": non_empty,
            "verdict": verdict,
        }
    )
    return base


_SCORERS = {"fc": score_fc_probe, "prefill": score_prefill_probe}


class DriverError(RuntimeError):
    """Driver could not locate or address a run — a defect, not a run outcome."""


@dataclass(frozen=True)
class LlmacOutcome:
    state: str
    run_event_id: str
    bundle_path: str
    run_validity: str = ""
    invalid_reasons: tuple = ()
    observability_gaps: tuple = ()
    detail: str = ""


@dataclass
class LlmacDriver:
    root: Path
    lifecycle: object
    client: object = None
    audit: object = None
    clock: object = lambda: ""
    correlation_id: str = "s1"
    probe_payload: dict = field(default_factory=lambda: dict(DEFAULT_PROBE_PAYLOAD))
    progress: object = staticmethod(lambda _message: None)

    def prepare(self, snapshot: dict) -> PreparedRun:
        prepared = self.lifecycle.prepare(snapshot)
        # Launch + endpoint data must survive across CLI invocations; the manifest is
        # the only per-run store, so the resume path reads it back from there.
        manifest = store.read_manifest(prepared.bundle_path)
        store.update_manifest(
            prepared.bundle_path,
            {**manifest, "_launch": _launch_block(snapshot, prepared)},
        )
        self._emit(
            AssessmentStarted(
                "assessment_started",
                self.clock(),
                prepared.subject_id,
                prepared.campaign_id,
                self.correlation_id,
            )
        )
        self._emit(
            RuntimeStartRequested(
                "runtime_start_requested",
                self.clock(),
                prepared.subject_id,
                prepared.run_event_id,
                prepared.instruction.launch_reference,
                self.correlation_id,
            )
        )
        return prepared

    def attach(self, run_event_id: str, init_log_path: str, device_state_path: str) -> LlmacOutcome:
        prepared = self.resolve(run_event_id)
        result = self.lifecycle.attach_evidence(prepared, init_log_path, device_state_path)
        if result.run_validity != "VALID":
            return self._finalize_invalid(
                prepared, result.invalid_reasons, gaps=result.observability_gaps
            )
        return LlmacOutcome(
            state=result.run_state,
            run_event_id=run_event_id,
            bundle_path=prepared.bundle_path,
            run_validity=result.run_validity,
            observability_gaps=tuple(result.observability_gaps),
        )

    def execute(self, run_event_id: str) -> LlmacOutcome:
        prepared = self.resolve(run_event_id)
        manifest = store.read_manifest(prepared.bundle_path)
        launch = manifest.get("_launch") or {}

        readiness = None
        probes: list[dict] = []
        if self.client is not None and launch.get("readiness_url"):
            self.progress(f"readiness: polling {launch['readiness_url']} ...")
            if hasattr(self.client, "progress"):
                self.client.progress = self.progress
            readiness = self.client.poll_readiness(
                launch["readiness_url"], float(launch.get("readiness_budget") or 0)
            )
            if not readiness.ready:
                return self._finalize_invalid(
                    prepared, ("DEVICE_PRECONDITION",), detail="runtime never became ready"
                )
            if launch.get("probe_url"):
                # §6.A runs first and in full: a run that addressed the wrong subject must
                # never reach the functional probe, or a FAIL would be attributed to a model
                # that was never asked.
                identity = self._verify_identity(prepared, launch)
                self._record_identity(prepared, identity)
                if identity["run_validity"] != "VALID":
                    return self._finalize_invalid(
                        prepared,
                        identity["invalid_reasons"],
                        gaps=identity["observability_gaps"],
                        detail=identity["identity_control_detail"],
                    )
                probes.extend(self._run_probe_plan(launch))

        response_contract = evaluate_response_contract(
            launch.get("served_model_name") or "",
            [row.get("response_model") for row in probes],
        ) if probes and launch.get("served_model_name") else {"honoured": True}

        try:
            assessment = _d21_fields(probes)
        except FcPairDefect as exc:
            # No hypothesis attempt is consumed: an INVALID run never scores the subject.
            return self._finalize_invalid(prepared, ("HARNESS_DEFECT",), detail=str(exc))

        store.update_manifest(
            prepared.bundle_path,
            {
                **store.read_manifest(prepared.bundle_path),
                "probe_results": validate_probe_results(probes),
                "measured_metrics": _metrics(readiness, probes),
                **assessment,
                # Applied last: an identity-contract failure is never overwritten by D21.
                **_response_contract_fields(response_contract),
            },
        )

        result = self.lifecycle.execute(prepared)
        self._emit(
            RunCompleted(
                "run_completed",
                self.clock(),
                prepared.subject_id,
                run_event_id,
                result.bundle_path,
                self.correlation_id,
            )
        )
        self._emit(
            AssessmentCompleted(
                "assessment_completed",
                self.clock(),
                prepared.subject_id,
                prepared.campaign_id,
                (run_event_id,),
                self.correlation_id,
            )
        )
        return LlmacOutcome(
            state=result.run_state,
            run_event_id=run_event_id,
            bundle_path=result.bundle_path,
            run_validity=result.run_validity,
        )

    def abort(self, run_event_id: str, reason: str) -> LlmacOutcome:
        prepared = self.resolve(run_event_id)
        result = self.lifecycle.abort(prepared, reason)
        return LlmacOutcome(
            state=result.run_state,
            run_event_id=run_event_id,
            bundle_path=result.bundle_path,
            run_validity=result.run_validity,
            detail=reason,
        )

    def status(self) -> tuple:
        return self.lifecycle.status()

    def resolve(self, run_event_id: str) -> PreparedRun:
        """Rebuilds the handle from the bundle, so each CLI invocation stands alone."""
        for finding in store.scan(self.root):
            bundle = Path(finding["path"])
            if bundle.name != run_event_id:
                continue
            subject_id, campaign_id, event = bundle.parts[-3:]
            launch = (store.read_manifest(bundle).get("_launch") or {})
            return PreparedRun(
                subject_id=subject_id,
                campaign_id=campaign_id,
                run_event_id=event,
                bundle_path=str(bundle),
                instruction=LaunchInstruction(
                    launch_reference=launch.get("launch_reference", ""),
                    endpoint_reference=launch.get("endpoint_reference", ""),
                    readiness_budget=int(launch.get("readiness_budget") or 0),
                    bundle_path=str(bundle),
                    run_event_id=event,
                ),
            )
        raise DriverError(f"no bundle found for run_event_id {run_event_id!r}")

    def _verify_identity(self, prepared: PreparedRun, launch: dict) -> dict:
        """§6.A observations, in order: recompute, listing, positive resolve, negative control."""
        expected = launch.get("served_model_name") or ""
        probe_url = launch["probe_url"]
        models_url, source = _models_url(launch)

        advertised = None
        if models_url:
            self.progress(f"identity: listing {models_url}")
            advertised = self.client.advertised_models(models_url)

        self.progress(f"identity: resolving {expected}")
        resolves = _resolved(self.client.probe(probe_url, self._control_payload(expected)))

        # The bogus name goes LAST of the identity steps but still before any functional
        # request: its acceptance would mean every earlier resolution proved nothing.
        self.progress("identity: negative control")
        rejected = not _resolved(
            self.client.probe(probe_url, self._control_payload(IDENTITY_CONTROL_MODEL))
        )

        verdict = evaluate_identity_validity(
            {
                "expected_model_id": expected,
                "derived_model_id": _rederived(launch, prepared.subject_id),
                "request_model_ids": [expected],
                "advertised_model_ids": advertised,
                "expected_model_resolves": resolves,
                "negative_control_rejected": rejected,
            }
        )
        return {**verdict, "advertised_models_source": source}

    def _control_payload(self, model: str) -> dict:
        """Smallest request that still exercises model-name resolution."""
        return {**DEFAULT_PROBE_PAYLOAD, "model": model, "max_tokens": 1}

    def _record_identity(self, prepared: PreparedRun, identity: dict) -> None:
        store.update_manifest(
            prepared.bundle_path,
            {
                **store.read_manifest(prepared.bundle_path),
                "advertised_model_ids": identity["advertised_model_ids"],
                "expected_model_id_present": identity["expected_model_id_present"],
                "unexpected_model_ids": identity["unexpected_model_ids"],
                "negative_identity_control": identity["negative_identity_control"],
                "identity_control_detail": identity["identity_control_detail"],
                "advertised_models_source": identity["advertised_models_source"],
            },
        )

    def _run_probe_plan(self, launch: dict) -> list[dict]:
        """FC pair when the snapshot names a known spec; otherwise the single boot probe."""
        spec = PROBE_SPECS.get(launch.get("probe_version"))
        if spec is None:
            self.progress("probe: boot")
            return [self._probe(launch["probe_url"], launch.get("served_model_name") or "")]
        scorer = _SCORERS[spec["scorer"]]
        model = launch.get("served_model_name") or ""
        rows = []
        for index, request in enumerate(spec["requests"], start=1):
            self.progress(f"probe {index}/{len(spec['requests'])}: {request['name']} ({request['kind']})")
            result = self.client.probe(launch["probe_url"], {**request["payload"], "model": model})
            rows.append({**scorer(spec["version"], request, result), "response_model": _response_model(result)})
        return rows

    def _probe(self, url: str, model: str = "") -> dict:
        result = self.client.probe(url, {**self.probe_payload, "model": model})
        return {
            "probe_id": PROBE_PAYLOAD_VERSION,
            "carried_by": result.carried_by,
            "finish_reason": result.finish_reason,
            "status": result.status,
            "latency_s": result.latency_s,
            "response_model": _response_model(result),
        }

    def _finalize_invalid(self, prepared: PreparedRun, reasons, gaps=(), detail: str = "") -> LlmacOutcome:
        manifest = store.read_manifest(prepared.bundle_path)
        if manifest["run_state"] != "INVALID":
            store.update_manifest(
                prepared.bundle_path,
                {
                    **manifest,
                    "run_state": "INVALID",
                    "run_validity": "INVALID",
                    "invalid_reasons": list(reasons),
                    "observability_gaps": list(gaps),
                },
            )
        store.write_hash_index(prepared.bundle_path)
        final = store.abort_bundle(
            self.root, prepared.bundle_path, store.read_manifest(prepared.bundle_path)
        )
        self._emit(
            RunInvalid(
                "run_invalid",
                self.clock(),
                prepared.subject_id,
                prepared.run_event_id,
                tuple(reasons),
                self.correlation_id,
            )
        )
        return LlmacOutcome(
            state="INVALID",
            run_event_id=prepared.run_event_id,
            bundle_path=str(final),
            run_validity="INVALID",
            invalid_reasons=tuple(reasons),
            observability_gaps=tuple(gaps),
            detail=detail,
        )

    def _emit(self, event: object) -> None:
        if self.audit is not None:
            self.audit.emit(event)


def _launch_block(snapshot: dict, prepared: PreparedRun) -> dict:
    """Readiness/probe URLs are snapshot data — the client never derives per-runtime paths."""
    descriptor = snapshot.get("subject_descriptor", {})
    return {
        "launch_reference": prepared.instruction.launch_reference,
        "runtime_family": descriptor.get("runtime_family", ""),
        "endpoint_reference": prepared.instruction.endpoint_reference,
        "readiness_budget": prepared.instruction.readiness_budget,
        "readiness_url": snapshot.get("readiness_url", ""),
        "probe_url": snapshot.get("probe_url", ""),
        "models_url": snapshot.get("models_url", ""),
        "probe_version": (snapshot.get("sampling_regime_defaults") or {}).get("probe_version", ""),
        "served_model_name": (snapshot.get(API_IDENTITY_FIELD) or {}).get("served_model_name", ""),
        # Carried so execute can re-derive the name independently instead of trusting
        # the copy the manifest happens to hold.
        "identity_sources": {
            name: descriptor.get(name) for name in SERVED_MODEL_NAME_SOURCE_FIELDS
        },
    }


def _models_url(launch: dict) -> tuple[str, str]:
    """Snapshot data wins; otherwise the OpenAI listing path the contract names by hand."""
    stated = launch.get("models_url") or ""
    if stated:
        return stated, "snapshot"
    probe_url = launch.get("probe_url") or ""
    if not probe_url:
        return "", "absent"
    parts = urlsplit(probe_url)
    return urlunsplit((parts.scheme, parts.netloc, MODELS_PATH, "", "")), "derived"


def _resolved(result) -> bool:
    """Model-name resolution only: a 4xx is the runtime refusing the NAME, which is the
    signal; a 5xx or transport error says nothing about the name and is not a rejection."""
    status = getattr(result, "status", None)
    return status is not None and not (400 <= status < 500)


def _rederived(launch: dict, subject_id: str) -> str:
    """Recomputed from the sources the manifest carries, so a tampered name cannot pass."""
    try:
        return derive_served_model_name(launch.get("identity_sources") or {}, subject_id)
    except IdValidationError:
        return ""


class FcPairDefect(RuntimeError):
    """A known FC plan produced something that is not a D21 pair — our fault, not the model's."""


def _d21_fields(probes: list[dict]) -> dict:
    """The D21 result for a completed v2 pair, recorded in the existing assessment fields.

    A known FC plan that cannot be evaluated is a harness defect and says so: returning an
    empty result would let a run complete VALID with no assessment and no reason.
    """
    rows = [row for row in probes if row.get(fc.SCHEMA_FIELD) == fc.SCHEMA_V2]
    if not rows:
        return {}
    versions = sorted({row["probe_id"].split(":", 1)[0] for row in rows})
    if len(versions) > 1:
        raise FcPairDefect(f"v2 probe rows mix probe versions: {', '.join(versions)}")
    version = versions[0]
    if version not in PROBE_SPECS or PROBE_SPECS[version]["scorer"] != "fc":
        return {}
    expectation = fc_expectation(version)
    try:
        result = d21.evaluate_probe_set(fc.observations(rows), expectation)
    except (d21.D21ContractError, fc.FcObservationError) as exc:
        raise FcPairDefect(f"{version} did not produce an evaluable D21 pair: {exc}") from exc
    return {
        "assessment_outcome": result["outcome"],
        "failure_class": result["failure_class"],
        "judged_results": {
            "d21": {
                "probe_version": version,
                "indeterminate_reason": result["indeterminate_reason"],
                "secondary_failure_classes": result["secondary_failure_classes"],
                "probe_results": result["probe_results"],
            }
        },
    }


def _response_contract_fields(contract: dict) -> dict:
    """§6.B never touches run_validity; a dishonoured response is a FAIL of a VALID run."""
    if contract.get("honoured", True):
        return {}
    return {
        "assessment_outcome": contract["assessment_outcome"],
        "failure_class": contract["failure_class"],
        "mismatched_response_models": contract["mismatched_response_models"],
    }


def _response_model(result) -> str | None:
    """`model` lives only in the raw body; the client DTO does not surface it."""
    body = getattr(result, "body", "") or ""
    try:
        payload = json.loads(body) or {}
    except ValueError:
        return None
    model = payload.get("model")
    return model if isinstance(model, str) else None


def _metrics(readiness, probes: list[dict]) -> dict:
    metrics: dict = {}
    if readiness is not None:
        metrics["readiness_elapsed_s"] = readiness.elapsed_s
        metrics["readiness_polls"] = readiness.polls
    if probes:
        metrics["probe_latency_s"] = probes[0]["latency_s"]
    fc_rows = [row for row in probes if row.get("kind") in ("positive", "negative")]
    if fc_rows:
        metrics["fc_requests"] = len(fc_rows)
        # Only a legacy-shaped row still carries its own verdict; a v2 row is judged by D21.
        legacy = [row for row in fc_rows if "verdict" in row]
        if legacy:
            metrics["fc_verdict"] = "PASS" if all(row["verdict"] == "PASS" for row in legacy) else "FAIL"
    prefill_rows = [row for row in probes if row.get("kind") == "prefill"]
    if prefill_rows:
        metrics["prefill_verdict"] = "PASS" if all(row["verdict"] == "PASS" for row in prefill_rows) else "FAIL"
        metrics["prefill_prompt_tokens"] = prefill_rows[0].get("prompt_tokens")
    return metrics
