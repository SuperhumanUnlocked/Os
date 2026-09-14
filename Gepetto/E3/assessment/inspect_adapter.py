# ---
# Header_Standard: "V1.4"
# Title: "E3 Inspect Assessment Adapter"
# DocType: "Code"
# CodeType: "Adapter"
# System: "Gepetto"
# Component: "Gepetto.E3.InspectAssessmentAdapter"
# FilePath: "Gepetto/E3/assessment/inspect_adapter.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Thin Inspect AI execution and evidence mapping for E3 Assessment."
# DocID: "bl052-inspect-assessment-adapter-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.AssessmentExecution", "Gepetto.E3.AssessmentContracts"]
# DependsOn: ["pip:inspect-ai"]
# ---

"""Inspect AI 0.3.258 execution behind Gepetto Assessment authority."""

from __future__ import annotations

import hashlib
import json
from importlib.metadata import version
from pathlib import Path
from typing import Any, Mapping, Sequence
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlsplit
from urllib.request import Request, url2pathname, urlopen

from inspect_ai import Task
from inspect_ai import eval as inspect_eval
from inspect_ai.dataset import MemoryDataset, Sample
from inspect_ai.log import list_eval_logs, read_eval_log
from inspect_ai.model import GenerateConfig, get_model
from inspect_ai.solver import generate, use_tools
from inspect_ai.tool import ToolDef, ToolParams

from Gepetto.EC.workerbee.tool_schema import format_openai_tools

from .contracts import (
    AssessmentResult,
    AssessmentSubject,
    AssessmentTask,
    canonical_json,
)
from .execution import (
    AssessmentExecutionError,
    AssessmentExecutionTarget,
    AssessmentRecovery,
)
from .records import FailureOrigin

_ENGINE_NAME = "inspect_ai"
_OPENAI_COMPATIBLE_NO_AUTH_KEY = "not-required"
_MODEL_INVENTORY_LIMIT = 1024 * 1024
_PREFLIGHT_TIMEOUT_SECONDS = 10.0
_FILE_URI_PREFIX = "file://"
# BL-134 AP-11b WO-24. The wall-clock budget one V1 generation gets, and the one
# execution parameter this engine owns. It travels on the engine and never
# inside `subject_identity`, because it changes how a measurement is taken and
# never what is measured.
#
# Why it has to exist here at all. This engine passed Inspect no request timeout,
# so Inspect's own default fired instead -- a 600 s HTTP deadline on the model
# client. A generation that ran longer came back as `openai.APITimeoutError` with
# an empty completion, and an empty completion scores as a wrong answer. That
# turns "this build is slower" into "this build is less capable", which is a
# measurement defect twice over: throughput is already its own metric, and the
# quality number loses points for something it does not measure. WO-23 closed
# that on the catalog route; the six PRIVATE V1 tasks run this one and were left
# open, so the same defect was still reachable by the same endpoint.
#
# The value is `catalog_engine.QUALITY_GENERATION_TIMEOUT_SECONDS`, unchanged,
# because the binding constraint is the same one and is subject-wide rather than
# route-wide: `max_tokens` is 65536, the slowest decode rate measured anywhere in
# the campaign is 8.868 tok/s, so a full-length completion needs 65536 / 8.868 =
# 7390 s, and ~7845 s once the longest measured prefill is charged on top.
# 18000 s is 5 hours -- 2.3x that worst case, which is the margin that makes the
# claim hold for a build slower than any measured so far. The longest V1 sample
# on record is 210.7 s, so on this route the budget is two orders of magnitude
# clear of normal and only ever fires when something is already wrong. Deriving a
# tighter V1-only value from the 210.7 s figure would be deriving a budget from
# the FASTEST route rather than the slowest generation, which is the reasoning
# that produced the 600 s default being fixed here.
#
# Stated here rather than imported: `catalog_engine` imports this module, so the
# dependency runs the other way and importing it back at module scope would be a
# cycle. The two are held equal by test.
V1_GENERATION_TIMEOUT_SECONDS = 18000


def _plain(value: Any) -> Any:
    """Return JSON data from Inspect models and frozen Gepetto contract values."""
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json", exclude_none=False)
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def _identity(domain: str, payload: Mapping[str, Any]) -> str:
    framed = domain.encode("ascii") + b"\0" + canonical_json(payload)
    return f"sha256:{hashlib.sha256(framed).hexdigest()}"


def _durable_log_path(name: Any) -> Path:
    """Resolve one Inspect listing name, which is a file URI, to a local path."""
    if not isinstance(name, str) or not name:
        raise AssessmentExecutionError(
            "Inspect durable evidence listing has no location"
        )
    if not name.lower().startswith(_FILE_URI_PREFIX):
        if "://" in name:
            raise AssessmentExecutionError(
                f"Inspect durable evidence is not on a local filesystem: {name}"
            )
        return Path(name)
    parts = urlsplit(name)
    return Path(url2pathname(unquote(f"{parts.netloc}{parts.path}")))


def _read_durable_log(log_path: Path) -> Any:
    """Read the one persisted representation both execution and recovery map."""
    try:
        return read_eval_log(str(log_path))
    except Exception as error:
        raise AssessmentExecutionError(
            f"Inspect durable log cannot be read: {log_path}: {error}"
        ) from error


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return f"sha256:{digest.hexdigest()}"


def _sample_input(task: AssessmentTask) -> str:
    prompt = task.inputs.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise AssessmentExecutionError(
            "Inspect V1 projection requires task.inputs.prompt as a non-empty string"
        )
    return prompt


def _sample_target(task: AssessmentTask) -> str | list[str]:
    expected = _plain(task.expected)
    if expected is None:
        return ""
    if isinstance(expected, str):
        return expected
    if isinstance(expected, list) and all(isinstance(item, str) for item in expected):
        return expected
    return canonical_json(expected).decode("utf-8")


def _generate_config(subject: AssessmentSubject) -> GenerateConfig:
    sampling = _plain(subject.sampling_parameters)
    try:
        return GenerateConfig(**sampling)
    except (TypeError, ValueError) as error:
        raise AssessmentExecutionError(
            f"subject sampling_parameters cannot configure Inspect: {error}"
        ) from error


def _refuse_engine_owned_sampling(subject: AssessmentSubject) -> None:
    """Refuse a Subject that carries a Gepetto-owned execution parameter.

    `sampling_parameters` is inside `subject_identity`, so a generation budget
    declared there makes two runs of one Subject at two budgets look like two
    Subjects -- and makes a harness knob change a measurement identity. The
    budget has its own channel now (`V1_GENERATION_TIMEOUT_SECONDS`), so the old
    back-door is closed rather than merely out-prioritised. Refusing it matters
    even though the engine's merge would win: a Subject that declared it would
    still be CARRYING it inside `subject_identity`, which is the failure being
    closed.

    The key set is `catalog_engine`'s own, used and not restated, so the two
    engines refuse exactly the same keys and a third key is added in one place.
    The import is function-local because `catalog_engine` imports this module at
    load time; by the time this runs the cycle is already resolved.
    """
    from .catalog_engine import _ENGINE_OWNED_SAMPLING_KEYS

    sampling = _plain(subject.sampling_parameters)
    if not isinstance(sampling, Mapping):
        return
    owned = sorted(_ENGINE_OWNED_SAMPLING_KEYS.intersection(sampling))
    if owned:
        raise AssessmentExecutionError(
            f"subject.sampling_parameters declares {owned!r}, which is a "
            "Gepetto-owned execution parameter and not a Subject property; pass "
            "it to InspectExecutionEngine(generation_timeout_seconds=...) "
            "instead so it stays out of subject_identity"
        )


def _provider_prefix(subject: AssessmentSubject) -> str:
    """Name the Inspect provider that reaches this runtime's served model.

    The two closed entries are the runtimes whose Inspect provider is not the
    generic OpenAI-compatible one. Every other runtime is reached over the
    OpenAI-compatible route, so it maps generically instead of requiring a new
    closed entry before a runtime can be assessed at all. The service token is
    lowercased because Inspect derives the per-service credential environment
    variable from it, which is why the closed `TensorRT-LLM` entry is already
    spelled `tensorrt-llm`. A runtime that cannot be a service token is still
    refused: a malformed value must fail here rather than become half of a
    model name.
    """
    if subject.runtime == "vllm":
        return "vllm"
    if subject.runtime == "TensorRT-LLM":
        return "openai-api/tensorrt-llm"
    service = subject.runtime.strip().lower()
    token = service.replace("-", "").replace("_", "").replace(".", "")
    if not token or not (token.isascii() and token.isalnum()):
        raise AssessmentExecutionError(
            f"Inspect adapter cannot derive a provider service from runtime "
            f"{subject.runtime!r}"
        )
    return f"openai-api/{service}"


def _inspect_model_name(
    subject: AssessmentSubject,
    target: AssessmentExecutionTarget,
) -> str:
    """Map a preflight-bound provider-local id into the Inspect provider name."""
    provider_model_id = target.provider_model_id
    if not isinstance(provider_model_id, str) or not provider_model_id:
        raise AssessmentExecutionError(
            "execution target has no preflight-bound provider model id"
        )
    return f"{_provider_prefix(subject)}/{provider_model_id}"


def _models_url(endpoint: str) -> str:
    parts = urlsplit(endpoint)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise AssessmentExecutionError(
            "execution target endpoint must be an absolute HTTP(S) URL"
        )
    if parts.query or parts.fragment:
        raise AssessmentExecutionError(
            "execution target endpoint must not contain query or fragment data"
        )
    return endpoint.rstrip("/") + "/models"


def _live_model_inventory(
    target: AssessmentExecutionTarget,
) -> dict[str, Mapping[str, Any]]:
    headers = {"Accept": "application/json"}
    if target.api_key is not None:
        headers["Authorization"] = f"Bearer {target.api_key}"
    request = Request(_models_url(target.endpoint), headers=headers, method="GET")
    try:
        with urlopen(request, timeout=_PREFLIGHT_TIMEOUT_SECONDS) as response:
            payload_bytes = response.read(_MODEL_INVENTORY_LIMIT + 1)
    except HTTPError as error:
        raise AssessmentExecutionError(
            f"model inventory preflight returned HTTP {error.code}"
        ) from error
    except (URLError, OSError, TimeoutError) as error:
        raise AssessmentExecutionError(
            f"model inventory preflight could not reach endpoint: {error}"
        ) from error
    if len(payload_bytes) > _MODEL_INVENTORY_LIMIT:
        raise AssessmentExecutionError("model inventory preflight response is too large")
    try:
        payload = json.loads(payload_bytes.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as error:
        raise AssessmentExecutionError(
            f"model inventory preflight returned invalid JSON: {error}"
        ) from error
    data = payload.get("data") if isinstance(payload, Mapping) else None
    if not isinstance(data, list) or not data:
        raise AssessmentExecutionError(
            "model inventory preflight returned no model records"
        )
    inventory: dict[str, Mapping[str, Any]] = {}
    for item in data:
        model_id = item.get("id") if isinstance(item, Mapping) else None
        if not isinstance(model_id, str) or not model_id.strip():
            raise AssessmentExecutionError(
                "model inventory preflight contains an invalid model id"
            )
        if model_id in inventory:
            raise AssessmentExecutionError(
                "model inventory preflight contains duplicate model ids"
            )
        inventory[model_id] = item
    return inventory


def _positive_model_length(value: Any, *, field: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise AssessmentExecutionError(f"{field} must be a positive integer")
    return value


def _bind_live_model(
    subject: AssessmentSubject,
    target: AssessmentExecutionTarget,
    live_models: Mapping[str, Mapping[str, Any]],
) -> AssessmentExecutionTarget:
    launch = _plain(subject.effective_launch_parameters)
    declared = launch.get("served_model_name") if isinstance(launch, Mapping) else None
    if declared is not None and (
        not isinstance(declared, str) or not declared.strip()
    ):
        raise AssessmentExecutionError(
            "subject served_model_name must be a non-empty string when declared"
        )
    live_model_ids = tuple(live_models)
    if declared is not None:
        if declared not in live_models:
            raise AssessmentExecutionError(
                f"declared served_model_name {declared!r} is absent from live "
                f"model inventory {list(live_model_ids)!r}"
            )
        provider_model_id = declared
    elif subject.model_artifact in live_models:
        provider_model_id = subject.model_artifact
    else:
        raise AssessmentExecutionError(
            f"model_artifact {subject.model_artifact!r} is absent from live model "
            "inventory and subject declares no matching served_model_name"
        )
    declared_max = _positive_model_length(
        launch.get("max_model_len") if isinstance(launch, Mapping) else None,
        field="subject effective_launch_parameters.max_model_len",
    )
    live_max = _positive_model_length(
        live_models[provider_model_id].get("max_model_len"),
        field="live model max_model_len",
    )
    if declared_max is not None and live_max is not None and declared_max != live_max:
        raise AssessmentExecutionError(
            f"declared max_model_len {declared_max} conflicts with live value {live_max}"
        )
    provider_max_model_len = live_max if live_max is not None else declared_max
    if (
        target.provider_model_id is not None
        and target.provider_model_id != provider_model_id
    ):
        raise AssessmentExecutionError(
            "existing provider model binding conflicts with live preflight"
        )
    if (
        target.provider_max_model_len is not None
        and target.provider_max_model_len != provider_max_model_len
    ):
        raise AssessmentExecutionError(
            "existing provider maximum model length conflicts with live preflight"
        )
    return AssessmentExecutionTarget(
        endpoint=target.endpoint,
        api_key=target.api_key,
        provider_model_id=provider_model_id,
        provider_max_model_len=provider_max_model_len,
    )


def _inspect_api_key(
    subject: AssessmentSubject, target: AssessmentExecutionTarget
) -> str | None:
    """Bind explicit credentials or satisfy no-auth OpenAI client construction."""
    if target.api_key is not None:
        return target.api_key
    if subject.runtime == "TensorRT-LLM":
        return _OPENAI_COMPATIBLE_NO_AUTH_KEY
    return None


def _error_evidence(log: Any, sample: Any | None) -> Any | None:
    sample_error = getattr(sample, "error", None) if sample is not None else None
    error = sample_error or getattr(log, "error", None)
    return _plain(error) if error is not None else None


def _project_tools(task: AssessmentTask) -> list[ToolDef]:
    """Project only explicitly admitted current Gepetto tools into Inspect."""
    names = _plain(task.assets).get("gepetto_tools")
    mode = task.assets.get("tool_mode")
    if names is None:
        if mode is not None:
            raise AssessmentExecutionError("tool_mode requires gepetto_tools")
        return []
    if (
        not isinstance(names, list)
        or not names
        or any(not isinstance(name, str) or not name for name in names)
        or len(set(names)) != len(names)
    ):
        raise AssessmentExecutionError(
            "task.assets.gepetto_tools must be unique non-empty tool names"
        )
    if mode != "single_call":
        raise AssessmentExecutionError(
            "V1 Gepetto tool projection supports only tool_mode=single_call"
        )
    projected = {
        item["function"]["name"]: item["function"]
        for item in format_openai_tools(names)
    }
    missing = sorted(set(names) - set(projected))
    if missing:
        raise AssessmentExecutionError(f"unknown Gepetto tool names: {missing}")

    def inert_tool(name: str) -> ToolDef:
        async def inert_execution(**kwargs: Any) -> str:
            return canonical_json(
                {
                    "arguments": kwargs,
                    "assessment_inert_tool": True,
                    "tool": name,
                }
            ).decode("utf-8")

        return ToolDef(
            inert_execution,
            name=name,
            description=projected[name]["description"],
            parameters=ToolParams.model_validate(projected[name]["parameters"]),
        )

    return [inert_tool(name) for name in names]


def _task_solver(task: AssessmentTask) -> Any:
    tools = _project_tools(task)
    if not tools:
        return generate()
    return [use_tools(tools, tool_choice="auto"), generate(tool_calls="single")]


def _semantic_evidence(
    sample: Mapping[str, Any] | None, *, error: Any | None = None
) -> dict[str, Any]:
    """Project cross-engine Gepetto semantics while retaining raw Inspect evidence."""
    if sample is None:
        return {
            "schema_version": 1,
            "assistant_text": None,
            "tool_calls": [],
            "tool_results": [],
            "stop_reason": None,
            "timing": {"total_seconds": None, "working_seconds": None},
            "usage": {name: None for name in (
                "input_tokens", "output_tokens", "total_tokens",
                "input_tokens_cache_write", "input_tokens_cache_read",
                "reasoning_tokens", "total_cost",
            )},
            "failure": _failure_semantics(error),
        }
    messages = sample.get("messages") or []
    output = sample.get("output") or {}
    calls: list[dict[str, Any]] = []
    results: list[dict[str, Any]] = []
    for message in messages:
        if not isinstance(message, Mapping):
            continue
        if message.get("role") == "assistant":
            for call in message.get("tool_calls") or []:
                if isinstance(call, Mapping):
                    calls.append(
                        {
                            "call_id": call.get("id"),
                            "name": call.get("function"),
                            "arguments": _plain(call.get("arguments")),
                        }
                    )
        elif message.get("role") == "tool":
            content = _plain(message.get("content"))
            tool_error = _plain(message.get("error"))
            execution_status = (
                "not_executed"
                if isinstance(tool_error, Mapping)
                and tool_error.get("type") == "parsing"
                else "failed" if tool_error is not None else "completed"
            )
            results.append(
                {
                    "call_id": message.get("tool_call_id"),
                    "name": message.get("function"),
                    "content": content,
                    "content_available": tool_error is None and content not in (None, ""),
                    "execution_status": execution_status,
                    "error": tool_error,
                }
            )
    choices = output.get("choices") or []
    stop_reason = (
        choices[0].get("stop_reason")
        if choices and isinstance(choices[0], Mapping)
        else None
    )
    assistant_text = output.get("completion")
    if not isinstance(assistant_text, str):
        assistant_text = None
    usage = output.get("usage") or {}
    model_usage = sample.get("model_usage") or {}
    if isinstance(model_usage, Mapping) and model_usage:
        aggregate = next(iter(model_usage.values()))
        if isinstance(aggregate, Mapping):
            usage = aggregate
    return {
        "schema_version": 1,
        "assistant_text": assistant_text,
        "tool_calls": calls,
        "tool_results": results,
        "stop_reason": stop_reason,
        "timing": {
            "total_seconds": sample.get("total_time"),
            "working_seconds": sample.get("working_time"),
        },
        "usage": {
            name: usage.get(name) if isinstance(usage, Mapping) else None
            for name in (
                "input_tokens", "output_tokens", "total_tokens",
                "input_tokens_cache_write", "input_tokens_cache_read",
                "reasoning_tokens", "total_cost",
            )
        },
        "failure": _failure_semantics(error),
    }


def _failure_semantics(error: Any | None) -> dict[str, Any] | None:
    """Classify Inspect execution evidence without hiding its raw representation."""
    if error is None:
        return None
    origin, timeout, message = _classify_failure(error)
    return {"origin": origin.value, "timeout": timeout, "message": message}


def _is_timeout_failure(value: Any) -> bool:
    if isinstance(value, TimeoutError):
        return True
    plain = _plain(value)
    if isinstance(plain, Mapping):
        if plain.get("timeout") is True:
            return True
        return any(
            _is_timeout_failure(plain[key])
            for key in ("message", "detail", "type", "code", "name", "error")
            if key in plain
        )
    if isinstance(plain, (list, tuple)):
        return any(_is_timeout_failure(item) for item in plain)
    if isinstance(plain, str):
        rendered = plain.lower()
        return "timeout" in rendered or "timed out" in rendered
    if isinstance(value, Exception):
        rendered = f"{type(value).__name__}: {value}".lower()
        return "timeout" in rendered or "timed out" in rendered
    return False


def _classify_failure(error: Any) -> tuple[FailureOrigin, bool, str]:
    """Return the same Gepetto failure taxonomy with or without a durable log."""
    plain = _plain(error)
    rendered = (
        canonical_json(plain).decode("utf-8").lower()
        if isinstance(plain, (Mapping, list, tuple, str, int, float, bool))
        or plain is None
        else str(error).lower()
    )
    timeout = _is_timeout_failure(error)
    markers = (
        "provider", "connection", "unavailable", "cuda", "out of memory",
        "oom", "runtime", "timeout", "timed out", "http", "status_code",
        "model does not exist",
    )
    origin = (
        FailureOrigin.TRANSPORT_RUNTIME
        if any(item in rendered for item in markers)
        else FailureOrigin.HARNESS
    )
    message = plain.get("message") if isinstance(plain, Mapping) else str(error)
    if not isinstance(message, str):
        message = canonical_json(message).decode("utf-8")
    return origin, timeout, message


class InspectExecutionEngine:
    """Execute or recover one Inspect task behind the Gepetto boundary."""

    def __init__(
        self,
        *,
        generation_timeout_seconds: int = V1_GENERATION_TIMEOUT_SECONDS,
    ) -> None:
        if (
            isinstance(generation_timeout_seconds, bool)
            or not isinstance(generation_timeout_seconds, int)
            or generation_timeout_seconds <= 0
        ):
            raise AssessmentExecutionError(
                "engine.generation_timeout_seconds must be a positive integer"
            )
        self._generation_timeout_seconds = generation_timeout_seconds

    @property
    def generation_timeout_seconds(self) -> int:
        """The wall-clock budget this engine gives one generation, in seconds."""
        return self._generation_timeout_seconds

    def preflight_target(
        self,
        *,
        subject: AssessmentSubject,
        target: AssessmentExecutionTarget,
    ) -> AssessmentExecutionTarget:
        """Reach the endpoint and bind its provider-local model before a run."""
        self.validate_target(subject=subject, target=target)
        return _bind_live_model(subject, target, _live_model_inventory(target))

    def validate_target(
        self,
        *,
        subject: AssessmentSubject,
        target: AssessmentExecutionTarget,
    ) -> None:
        """Fail before execution when subject/runtime/target cannot bind to Inspect."""
        if not isinstance(subject, AssessmentSubject):
            raise AssessmentExecutionError("subject must be an AssessmentSubject")
        if not isinstance(target, AssessmentExecutionTarget):
            raise AssessmentExecutionError(
                "target must be an AssessmentExecutionTarget"
            )
        _generate_config(subject)
        _provider_prefix(subject)

    def recover_completed(
        self,
        *,
        subject: AssessmentSubject,
        task: AssessmentTask,
        target: AssessmentExecutionTarget,
        evidence_dir: Path,
    ) -> AssessmentRecovery | None:
        """Remap exactly one completed, identity-bound Inspect log if present."""
        self.validate_target(subject=subject, target=target)
        if not isinstance(task, AssessmentTask):
            raise AssessmentExecutionError("task must be an AssessmentTask")
        evidence_dir = Path(evidence_dir)
        if not evidence_dir.exists():
            return None
        if not evidence_dir.is_dir():
            raise AssessmentExecutionError(
                f"Inspect evidence path is not a directory: {evidence_dir}"
            )
        try:
            logs = list_eval_logs(str(evidence_dir), recursive=True, descending=False)
        except Exception as error:
            raise AssessmentExecutionError(
                f"Inspect durable evidence listing failed: {error}"
            ) from error

        candidates: list[tuple[Any, Path]] = []
        for info in sorted(logs, key=lambda item: item.name):
            log_path = _durable_log_path(getattr(info, "name", None))
            log = _read_durable_log(log_path)
            status = getattr(log, "status", None)
            status_value = getattr(status, "value", status)
            if status_value == "started":
                continue
            if status_value not in {"success", "error"}:
                raise AssessmentExecutionError(
                    f"Inspect durable log has unsupported completed status "
                    f"{status_value!r}: {log_path}"
                )
            metadata = _plain(getattr(log, "metadata", {}))
            if (
                not isinstance(metadata, Mapping)
                or metadata.get("assessment_subject") != subject.to_dict()
                or metadata.get("assessment_task_identity") != task.task_identity
            ):
                raise AssessmentExecutionError(
                    f"Inspect durable evidence conflicts with task scope: {log_path}"
                )
            candidates.append((log, log_path))

        if not candidates:
            return None
        if len(candidates) != 1:
            locations = sorted(str(item[1]) for item in candidates)
            raise AssessmentExecutionError(
                f"Inspect durable evidence is ambiguous for {task.task_id}: {locations}"
            )
        log, log_path = candidates[0]
        result = self._map_result(
            subject=subject,
            task=task,
            log=log,
            log_path=log_path,
        )
        return AssessmentRecovery(
            result=result,
            source_location=log_path.resolve(),
        )

    def execute(
        self,
        *,
        subject: AssessmentSubject,
        task: AssessmentTask,
        target: AssessmentExecutionTarget,
        evidence_dir: Path,
    ) -> AssessmentResult:
        self.validate_target(subject=subject, target=target)
        if not isinstance(task, AssessmentTask):
            raise AssessmentExecutionError("task must be an AssessmentTask")
        # A precondition on the caller's Subject, checked before anything is
        # built: the Subject owns sampling, the engine owns run control. It sits
        # in `execute` and not in `validate_target` on purpose -- `validate_target`
        # is what `CatalogExecutionEngine` delegates its own validation to, and
        # refusing there would move the catalog engine's refusal earlier and
        # change the error it raises. This engine refuses on its own route only.
        _refuse_engine_owned_sampling(subject)

        config = _generate_config(subject).merge(
            GenerateConfig(
                # The retry deadline, and the whole of the retry decision.
                # Inspect documents `timeout` as the budget for an entire request
                # *including retries*, and implements it as the stop condition on
                # the retry loop -- not as a deadline on any one attempt.
                #
                # Setting it to the same budget the single attempt gets is what
                # stops a timeout from being retried: an attempt that exhausts
                # the budget has, by construction, also exhausted the retry
                # loop's, so the stop condition fires and the first timeout is
                # the result. A regenerated attempt starts from an empty KV cache
                # and cannot be faster than the one that just ran out of time, so
                # retrying a timeout buys nothing and spends the budget again.
                # The timeout instead reaches the record through the existing
                # `timeout` field that `_classify_failure` already sets.
                timeout=self._generation_timeout_seconds,
            )
        )
        sample_input = _sample_input(task)
        sample_target = _sample_target(task)
        evidence_dir = Path(evidence_dir)
        evidence_dir.mkdir(parents=True, exist_ok=True)
        model_name = _inspect_model_name(subject, target)
        try:
            model = get_model(
                model_name,
                base_url=target.endpoint,
                api_key=_inspect_api_key(subject, target),
                config=config,
                # The attempt deadline, and the half of this that actually stops
                # the defect. `GenerateConfig.timeout` above never reaches the
                # model client -- it only bounds the retry loop -- so on its own
                # it would leave the 600 s default on the HTTP client in place
                # and the `APITimeoutError` would still fire. `client_timeout` is
                # the provider-level budget: both routes `_provider_prefix` can
                # produce take it as a named argument (`vllm`, and `openai-api/*`
                # through `OpenAICompatibleAPI`), and each stamps it on both the
                # httpx client and the OpenAI SDK client.
                #
                # One value drives both because they are one budget seen twice:
                # the longest a generation may take, and -- since a timed-out
                # attempt is never retried -- the longest the request containing
                # it may take.
                client_timeout=float(self._generation_timeout_seconds),
                memoize=False,
            )
            sample = Sample(
                id=task.task_identity,
                input=sample_input,
                target=sample_target,
                metadata={
                    "assessment_subject_identity": subject.subject_identity,
                    "assessment_task": task.to_dict(),
                },
            )
            inspect_task = Task(
                dataset=MemoryDataset(
                    samples=[sample],
                    name=f"gepetto-{task.task_id}-{task.task_version}",
                ),
                model=model,
                config=config,
                solver=_task_solver(task),
                name=task.task_id,
                version=task.task_version,
                metadata={
                    "assessment_subject": subject.to_dict(),
                    "assessment_task_identity": task.task_identity,
                },
            )
            logs = inspect_eval(
                inspect_task,
                model=model,
                display="none",
                log_dir=str(evidence_dir),
                log_format="json",
                log_samples=True,
            )
        except Exception as error:
            if isinstance(error, AssessmentExecutionError):
                raise
            origin, timeout, _message = _classify_failure(error)
            raise AssessmentExecutionError(
                f"Inspect execution failed before a durable result was returned: {error}",
                failure_origin=origin,
                timeout=timeout,
            ) from error

        if len(logs) != 1:
            raise AssessmentExecutionError(
                f"Inspect returned {len(logs)} logs for one assessment task"
            )
        location = getattr(logs[0], "location", None)
        if not isinstance(location, str) or not location:
            raise AssessmentExecutionError("Inspect result has no durable log location")
        log_path = _durable_log_path(location)
        if not log_path.is_absolute():
            log_path = evidence_dir / log_path
        if not log_path.is_file():
            raise AssessmentExecutionError(
                f"Inspect durable log does not exist: {log_path}"
            )
        return self._map_result(
            subject=subject,
            task=task,
            log=_read_durable_log(log_path),
            log_path=log_path,
        )

    def _map_result(
        self,
        *,
        subject: AssessmentSubject,
        task: AssessmentTask,
        log: Any,
        log_path: Path,
    ) -> AssessmentResult:
        """Map one persisted Inspect EvalLog without exposing Inspect to callers."""
        samples: Sequence[Any] = getattr(log, "samples", None) or ()
        status = getattr(log, "status", None)
        if len(samples) > 1 or (len(samples) == 0 and status != "error"):
            raise AssessmentExecutionError(
                "Inspect log must contain one sample, or zero samples for a log error"
            )
        sample = samples[0] if samples else None
        eval_spec = getattr(log, "eval", None)
        stats = getattr(log, "stats", None)
        if eval_spec is None or stats is None:
            raise AssessmentExecutionError("Inspect log lacks eval or stats identity")

        run_id = getattr(eval_spec, "run_id", None)
        started_at = (
            getattr(sample, "started_at", None) if sample is not None else None
        ) or getattr(stats, "started_at", None)
        completed_at = (
            getattr(sample, "completed_at", None) if sample is not None else None
        ) or getattr(stats, "completed_at", None)
        if not all(
            isinstance(item, str) and item
            for item in (run_id, started_at, completed_at)
        ):
            raise AssessmentExecutionError(
                "Inspect log lacks canonical run or timing identity"
            )

        log_path = Path(log_path)
        if not log_path.is_file():
            raise AssessmentExecutionError(f"Inspect log does not exist: {log_path}")
        log_identity = _file_digest(log_path)
        error = _error_evidence(log, sample)
        engine_version = version("inspect-ai")
        execution_payload = {
            "engine": _ENGINE_NAME,
            "engine_version": engine_version,
            "log_identity": log_identity,
            "run_id": run_id,
            "subject_identity": subject.subject_identity,
            "task_identity": task.task_identity,
        }
        error_identity = (
            _identity(
                "assessment-execution-error-v1",
                {**execution_payload, "error": error},
            )
            if error is not None
            else None
        )
        sample_data = _plain(sample) if sample is not None else None
        output = sample_data.get("output") if sample_data is not None else None
        observation = {
            "status": status,
            "semantic_evidence": _semantic_evidence(sample_data, error=error),
            "sample": sample_data,
            "error": error,
            "error_identity": error_identity,
        }
        provenance = {
            "engine": {"name": _ENGINE_NAME, "version": engine_version},
            "execution_identity": _identity(
                "assessment-execution-v1", execution_payload
            ),
            "inspect": {
                "eval": _plain(eval_spec),
                "plan": _plain(getattr(log, "plan", None)),
                "results": _plain(getattr(log, "results", None)),
                "stats": _plain(stats),
                "metadata": _plain(getattr(log, "metadata", {})),
            },
            "log": {
                "format": log_path.suffix.lstrip(".") or "unknown",
                "identity": log_identity,
                "name": log_path.name,
            },
            "subject": {
                "hardware_provenance": _plain(subject.hardware_provenance),
                "model_revision": subject.model_revision,
                "container_identity": subject.container_identity,
            },
            "reasoning_content": {
                "separately_supported": False,
                "basis": "not established by the AP-3 live parser proof",
            },
        }
        return AssessmentResult.create(
            subject=subject,
            task=task,
            observation=observation,
            output=output,
            run_id=run_id,
            started_at=started_at,
            completed_at=completed_at,
            provenance=provenance,
        )
