"""Manual S1 implementation of the lifecycle port via operator-run PRP (concept §3.8).

Drives the §3.3 state machine over AP-3 manifests and AP-4 bundles. The bundle
exists before the operator is told to launch, so evidence always has a home.
"""

from __future__ import annotations

from datetime import datetime, timezone

from Gepetto.E3.llmac import evidence as store
from Gepetto.E3.llmac.identity import campaign_id, run_event_id, sha256_id
from Gepetto.E3.llmac.manifest import create_manifest, transition
from Gepetto.E3.llmac.ports.lifecycle import (
    AttachResult,
    LaunchInstruction,
    LifecycleError,
    PreparedRun,
    RunStatus,
)
from Gepetto.E3.llmac.ports.runtime_evidence import (
    EvidenceExpectation,
    kernel_backend_expected,
)
from Gepetto.E3.llmac.subjects import load_snapshot_for_execution, snapshot_subject_id
from Gepetto.E3.llmac.validity import evaluate_run_validity

RUN_KIND_PRP = "PRP"
S1_SUITE_VERSION = "s1-prp@v1"
S1_CAPABILITY_PACK = "none"
S1_SAMPLING_REGIME = "canonical"

ABORTABLE_STATES = ("PLANNED", "AWAITING_MANUAL_LAUNCH", "AWAITING_EVIDENCE", "READY")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ManualPrpLifecycle:
    def __init__(self, root, evidence_port, audit_port=None, clock=None):
        self._root = root
        self._evidence = evidence_port
        self._audit = audit_port
        self._clock = clock or _utc_now

    def prepare(self, snapshot: dict) -> PreparedRun:
        load_snapshot_for_execution(snapshot)
        if snapshot["qualification_eligible"] is not False:
            raise LifecycleError("S1 lifecycle accepts PRP subjects only")

        subject = snapshot_subject_id(snapshot)
        campaign = campaign_id(
            {
                "subject_id": subject,
                "suite_version": S1_SUITE_VERSION,
                "capability_pack": S1_CAPABILITY_PACK,
                "sampling_regime": S1_SAMPLING_REGIME,
            }
        )
        event = run_event_id()
        spec = sha256_id(
            {
                "campaign_id": campaign,
                "task_id_version": "prp-boot@v1",
                "trial_index": 0,
                "seed": 0,
                "controlled_runtime_params": snapshot["sampling_regime_defaults"],
            }
        )

        manifest = create_manifest(
            run_kind=RUN_KIND_PRP,
            qualification_layer=None,
            run_spec_id=spec,
            run_event_id=event,
            attempt=1,
            fields=self._initial_fields(subject, snapshot),
        )
        bundle = store.create_working_bundle(self._root, subject, campaign, event, manifest)
        # create_manifest keeps only H2 fields; the expectation rides alongside so
        # attach_evidence can compare without re-reading the snapshot.
        store.update_manifest(
            bundle,
            {**transition(manifest, "AWAITING_MANUAL_LAUNCH"), "_expected": self._expectation(snapshot)},
        )

        return PreparedRun(
            subject_id=subject,
            campaign_id=campaign,
            run_event_id=event,
            bundle_path=str(bundle),
            instruction=LaunchInstruction(
                launch_reference=snapshot["launch_reference"],
                endpoint_reference=snapshot["endpoint_reference"],
                readiness_budget=snapshot["readiness_budget"],
                bundle_path=str(bundle),
                run_event_id=event,
            ),
        )

    def attach_evidence(
        self, prepared: PreparedRun, init_log_path: str, device_state_path: str
    ) -> AttachResult:
        manifest = store.read_manifest(prepared.bundle_path)
        if manifest["run_state"] != "AWAITING_MANUAL_LAUNCH":
            raise LifecycleError(
                f"evidence may only be attached while awaiting launch, state is {manifest['run_state']}"
            )

        # A2 — validate EVERYTHING before ANY state transition. ingest reads/stores
        # the files, applies the device-state contract, and runs the parser; on any
        # failure it raises and the run stays AWAITING_MANUAL_LAUNCH, retryable.
        expectation = manifest["_expected"]
        ingested = self._evidence.ingest(
            prepared.bundle_path,
            init_log_path,
            device_state_path,
            EvidenceExpectation(
                expected_backend=expectation["expected_backend"],
                expected_parser=expectation["expected_parser"],
            ),
        )
        record = _evidence_record(ingested, expectation)
        verdict = evaluate_run_validity(record)

        # Only now, with a full verdict in hand, does the run advance.
        store.update_manifest(prepared.bundle_path, transition(manifest, "AWAITING_EVIDENCE"))
        manifest = store.read_manifest(prepared.bundle_path)
        target = "READY" if verdict["run_validity"] == "VALID" else "INVALID"
        # A1 — the governance record CARRIES its confirming evidence, not merely benefits.
        updated = {
            **transition(manifest, target),
            "run_validity": verdict["run_validity"],
            "invalid_reasons": verdict["invalid_reasons"],
            "observability_gaps": verdict["observability_gaps"],
            **_attach_governance_fields(ingested, record, expectation),
        }
        store.update_manifest(prepared.bundle_path, updated)

        return AttachResult(
            run_state=target,
            run_validity=verdict["run_validity"],
            invalid_reasons=tuple(verdict["invalid_reasons"]),
            observability_gaps=tuple(verdict["observability_gaps"]),
            bundle_path=prepared.bundle_path,
        )

    def execute(self, prepared: PreparedRun) -> AttachResult:
        manifest = store.read_manifest(prepared.bundle_path)
        if manifest["run_state"] != "READY":
            raise LifecycleError(f"execute requires READY, state is {manifest['run_state']}")
        started_at = self._clock()
        running = {
            **transition(manifest, "RUNNING"),
            "timestamps": {**manifest.get("timestamps", {}), "started_at": started_at},
        }
        store.update_manifest(prepared.bundle_path, running)
        # AP-4 chain order: index closes the artifact set BEFORE the manifest
        # claims COMPLETED, so no window exists where the pair is inconsistent.
        store.write_hash_index(prepared.bundle_path)
        current = store.read_manifest(prepared.bundle_path)
        completed = {
            **transition(current, "COMPLETED"),
            "timestamps": {
                **current.get("timestamps", {}),
                "first_token_at": current.get("timestamps", {}).get("first_token_at", ""),
                "ended_at": self._clock(),
            },
        }
        store.update_manifest(prepared.bundle_path, completed)
        final = store.finalize_bundle(self._root, prepared.bundle_path)
        return AttachResult(
            run_state="COMPLETED",
            run_validity=manifest.get("run_validity", "VALID"),
            bundle_path=str(final),
        )

    def abort(self, prepared: PreparedRun, reason: str) -> AttachResult:
        manifest = store.read_manifest(prepared.bundle_path)
        if manifest["run_state"] not in ABORTABLE_STATES:
            raise LifecycleError(
                f"abort is pre-RUNNING only, state is {manifest['run_state']}"
            )
        store.write_hash_index(prepared.bundle_path)
        aborted = {**transition(manifest, "ABORTED"), "abort_reason": reason}
        final = store.abort_bundle(self._root, prepared.bundle_path, aborted)
        return AttachResult(
            run_state="ABORTED",
            run_validity="ABORTED",
            bundle_path=str(final),
        )

    def status(self) -> tuple[RunStatus, ...]:
        return tuple(
            RunStatus(
                run_event_id=finding["path"].replace("\\", "/").rsplit("/", 1)[-1],
                bundle_path=finding["path"],
                state_dir=finding["state_dir"],
                classification=finding["classification"],
            )
            for finding in store.scan(self._root)
        )

    def _expectation(self, snapshot: dict) -> dict:
        descriptor = snapshot["subject_descriptor"]
        return {
            "run_kind": RUN_KIND_PRP,
            # A normalized runtime KEY, not the image tag: the validity exemptions are
            # keyed on keys like "trtllm-rc21", which a raw tag never matched.
            "runtime": runtime_key(descriptor),
            "expected_backend": descriptor["expected_backend"],
            "expected_parser": descriptor["expected_parser"],
            "model_revision": descriptor["model_revision"],
            "runtime_image_digest": descriptor["runtime_image_digest"],
        }

    def _initial_fields(self, subject: str, snapshot: dict) -> dict:
        return {
            "expanded_subject_id": subject,
            "device_state_at_start": {},
            "request_params": snapshot["sampling_regime_defaults"],
            "task_reference": {"task_id": "prp-boot@v1", "partition": "Boot", "origin": "PRIVATE_OPERATIONAL"},
            "layer": None,
            "seed": 0,
            "timestamps": {
                "queued_at": self._clock(),
                "started_at": "",
                "first_token_at": "",
                "ended_at": "",
            },
            "confirmed_backend_parser": {},
            "run_validity": "",
            "invalid_reasons": [],
            "assessment_outcome": "",
            "measured_metrics": {},
            "judged_results": {},
            "evidence_refs": [],
            "harness_commit": "",
            "assessment_code_version": "e3-llmac@0.2",
            "qualification_id": None,
        }


def runtime_key(descriptor: dict) -> str:
    """Normalized runtime key for validity exemptions (e.g. the rc21 parser carve-out)."""
    family = descriptor.get("runtime_family", "")
    if family == "trtllm":
        version = str(descriptor.get("trtllm_version", ""))
        if "rc21" in version:
            return "trtllm-rc21"
        return f"trtllm-{version}" if version else "trtllm"
    return family


def _evidence_record(ingested, expectation: dict) -> dict:
    """Maps an extraction onto validity.py's evidence contract (ML C5 confirmation).

    Extraction is always present — a parse failure raises IngestError upstream — so
    there is no empty-record path here.
    """
    record = {
        "run_kind": expectation["run_kind"],
        "runtime": expectation["runtime"],
        "expected_backend": expectation["expected_backend"],
        "expected_parser": expectation["expected_parser"],
    }
    extraction = ingested.extraction

    record["observed_backend"] = _observed_backend(extraction, expectation["expected_backend"])
    record["observed_parser"] = extraction.tool_parser
    record["parser_evidence_kind"] = extraction.parser_evidence_kind
    record["backend_evidence_kind"] = extraction.backend_evidence_kind
    if extraction.model_revision and expectation.get("model_revision"):
        if extraction.model_revision != expectation["model_revision"]:
            record["manifest_mismatch"] = True
    return record


def _observed_backend(extraction, expected_backend) -> str | None:
    """Confirms the expectation at the granularity it was stated.

    A kernel expectation needs a kernel selection record; a family expectation
    ("vllm", "pytorch") is confirmed by the runtime naming itself, which a dense
    model's log does without ever emitting a MoE line.
    """
    if kernel_backend_expected(expected_backend):
        return (
            extraction.active_moe_backend
            or extraction.active_execution_backend
            or extraction.active_attention_backend
        )
    return extraction.active_execution_backend or extraction.runtime_family


def _attach_governance_fields(ingested, record: dict, expectation: dict) -> dict:
    """The confirming evidence written back at attach (ML H2 manifest minimum)."""
    extraction = ingested.extraction
    return {
        "confirmed_backend_parser": {
            "backend": record["observed_backend"],
            "parser": record["observed_parser"],
            "backend_evidence_kind": record["backend_evidence_kind"],
            "parser_evidence_kind": record["parser_evidence_kind"],
        },
        "evidence_refs": [
            {"path": ref.relative_path, "sha256": ref.sha256, "byte_size": ref.byte_size}
            for ref in ingested.files
        ],
        "device_state_at_start": dict(ingested.device_state),
        "effective_config_diff": _effective_config_diff(
            extraction, expectation, record["observed_backend"]
        ),
    }


def _effective_config_diff(extraction, expectation: dict, observed_backend) -> dict:
    requested = {
        "backend": expectation["expected_backend"],
        "parser": expectation["expected_parser"],
        "model_revision": expectation.get("model_revision"),
        "runtime_image_digest": expectation.get("runtime_image_digest"),
    }
    effective = {
        "runtime_version": extraction.runtime_version,
        "container_release": extraction.container_release,
        "model_reference": extraction.model_reference,
        "model_revision": extraction.model_revision,
        "quantization": extraction.quantization,
        "backend": observed_backend,
        "moe_backend": extraction.active_moe_backend,
        "attention_backend": extraction.active_attention_backend,
        "linear_backend": extraction.active_linear_backend,
        "reasoning_parser": extraction.reasoning_parser,
        "tool_parser": extraction.tool_parser,
    }
    divergences = []
    if _differs(effective["backend"], requested["backend"]):
        divergences.append({"field": "backend", "requested": requested["backend"], "effective": effective["backend"]})
    if _differs(effective["tool_parser"], requested["parser"]):
        divergences.append({"field": "parser", "requested": requested["parser"], "effective": effective["tool_parser"]})
    if requested["model_revision"] and effective["model_revision"]:
        if effective["model_revision"] != requested["model_revision"]:
            divergences.append(
                {"field": "model_revision", "requested": requested["model_revision"], "effective": effective["model_revision"]}
            )
    return {"requested": requested, "effective": effective, "divergences": divergences}


def _differs(observed, expected) -> bool:
    return str(observed).casefold() != str(expected).casefold()
