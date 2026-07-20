"""Gate execution driver sequencing a measurement run (concept §3.5).

Composes existing pieces only. A contract outcome (INVALID, readiness timeout) is
a typed result; exceptions are reserved for defects.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from Gepetto.E3.gate import evidence as store
from Gepetto.E3.gate.manifest import validate_probe_results
from Gepetto.E3.gate.ports.audit import (
    AssessmentCompleted,
    AssessmentStarted,
    RunCompleted,
    RunInvalid,
    RuntimeStartRequested,
)
from Gepetto.E3.gate.ports.lifecycle import LaunchInstruction, PreparedRun

PROBE_PAYLOAD_VERSION = "s1-boot-probe@v1"

DEFAULT_PROBE_PAYLOAD = {
    "model": "subject",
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
        "model": "subject",
        "messages": [{"role": "user", "content": prompt}],
        "tools": [_GET_WEATHER_TOOL],
        "tool_choice": "auto",
        # v2 raised max_tokens 64→512 so reasoning tokens no longer truncate content (finding 22).
        "max_tokens": 512,
        "temperature": 0.0,
        "stream": False,
    }


PROBE_SPECS = {
    "PROBE-2-v2": {
        "version": "PROBE-2-v2",
        "requests": (
            {"name": "fc-positive", "kind": "positive", "payload": _fc_payload("What is the weather in Berlin right now?")},
            {"name": "fc-negative", "kind": "negative", "payload": _fc_payload("What is the capital of France?")},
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


def score_fc_probe(version: str, request: dict, result) -> dict:
    """FC verdict for one request. Positive expects a structured call; negative a clean decline."""
    has_tool_call = bool(getattr(result, "tool_calls", ()))
    content = getattr(result, "content", "") or ""
    if request["kind"] == "positive":
        verdict = "PASS" if has_tool_call else "FAIL"
    else:
        verdict = "PASS" if (not has_tool_call and content.strip()) else "FAIL"
    return {
        "probe_id": f"{version}:{request['name']}",
        "kind": request["kind"],
        "carried_by": result.carried_by,
        "finish_reason": result.finish_reason,
        "status": result.status,
        "latency_s": result.latency_s,
        "tool_calls_present": has_tool_call,
        "tool_calls_count": len(getattr(result, "tool_calls", ())),
        "pseudo_call_in_content": pseudo_call_in_content(content),
        "verdict": verdict,
    }


class DriverError(RuntimeError):
    """Driver could not locate or address a run — a defect, not a run outcome."""


@dataclass(frozen=True)
class GateOutcome:
    state: str
    run_event_id: str
    bundle_path: str
    run_validity: str = ""
    invalid_reasons: tuple = ()
    observability_gaps: tuple = ()
    detail: str = ""


@dataclass
class GateDriver:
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

    def attach(self, run_event_id: str, init_log_path: str, device_state_path: str) -> GateOutcome:
        prepared = self.resolve(run_event_id)
        result = self.lifecycle.attach_evidence(prepared, init_log_path, device_state_path)
        if result.run_validity != "VALID":
            return self._finalize_invalid(
                prepared, result.invalid_reasons, gaps=result.observability_gaps
            )
        return GateOutcome(
            state=result.run_state,
            run_event_id=run_event_id,
            bundle_path=prepared.bundle_path,
            run_validity=result.run_validity,
            observability_gaps=tuple(result.observability_gaps),
        )

    def execute(self, run_event_id: str) -> GateOutcome:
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
                probes.extend(self._run_probe_plan(launch))

        store.update_manifest(
            prepared.bundle_path,
            {
                **store.read_manifest(prepared.bundle_path),
                "probe_results": validate_probe_results(probes),
                "measured_metrics": _metrics(readiness, probes),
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
        return GateOutcome(
            state=result.run_state,
            run_event_id=run_event_id,
            bundle_path=result.bundle_path,
            run_validity=result.run_validity,
        )

    def abort(self, run_event_id: str, reason: str) -> GateOutcome:
        prepared = self.resolve(run_event_id)
        result = self.lifecycle.abort(prepared, reason)
        return GateOutcome(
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

    def _run_probe_plan(self, launch: dict) -> list[dict]:
        """FC pair when the snapshot names a known spec; otherwise the single boot probe."""
        spec = PROBE_SPECS.get(launch.get("probe_version"))
        if spec is None:
            self.progress("probe: boot")
            return [self._probe(launch["probe_url"])]
        rows = []
        for index, request in enumerate(spec["requests"], start=1):
            self.progress(f"probe {index}/{len(spec['requests'])}: {request['name']} ({request['kind']})")
            result = self.client.probe(launch["probe_url"], request["payload"])
            rows.append(score_fc_probe(spec["version"], request, result))
        return rows

    def _probe(self, url: str) -> dict:
        result = self.client.probe(url, self.probe_payload)
        return {
            "probe_id": PROBE_PAYLOAD_VERSION,
            "carried_by": result.carried_by,
            "finish_reason": result.finish_reason,
            "status": result.status,
            "latency_s": result.latency_s,
        }

    def _finalize_invalid(self, prepared: PreparedRun, reasons, gaps=(), detail: str = "") -> GateOutcome:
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
        return GateOutcome(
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
    return {
        "launch_reference": prepared.instruction.launch_reference,
        "runtime_family": snapshot.get("subject_descriptor", {}).get("runtime_family", ""),
        "endpoint_reference": prepared.instruction.endpoint_reference,
        "readiness_budget": prepared.instruction.readiness_budget,
        "readiness_url": snapshot.get("readiness_url", ""),
        "probe_url": snapshot.get("probe_url", ""),
        "probe_version": (snapshot.get("sampling_regime_defaults") or {}).get("probe_version", ""),
    }


def _metrics(readiness, probes: list[dict]) -> dict:
    metrics: dict = {}
    if readiness is not None:
        metrics["readiness_elapsed_s"] = readiness.elapsed_s
        metrics["readiness_polls"] = readiness.polls
    if probes:
        metrics["probe_latency_s"] = probes[0]["latency_s"]
    fc_rows = [row for row in probes if "verdict" in row]
    if fc_rows:
        # Pair-level FC verdict: PASS only if every request in the plan passed.
        metrics["fc_verdict"] = "PASS" if all(row["verdict"] == "PASS" for row in fc_rows) else "FAIL"
        metrics["fc_requests"] = len(fc_rows)
    return metrics
