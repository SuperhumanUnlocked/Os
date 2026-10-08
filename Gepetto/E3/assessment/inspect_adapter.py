"""Inspect AI execution behind Gepetto Assessment authority (the world pins 0.3.277, BL-158 WO-1-R)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import subprocess
import sys
import tempfile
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
from inspect_ai.solver import generate, solver, use_tools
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
    ExecutionDeadline,
)
from .records import FailureOrigin

_ENGINE_NAME = "inspect_ai"
_OPENAI_COMPATIBLE_NO_AUTH_KEY = "not-required"
_MODEL_INVENTORY_LIMIT = 1024 * 1024
_PREFLIGHT_TIMEOUT_SECONDS = 10.0
_FILE_URI_PREFIX = "file://"
# The wall-clock budget one V1 generation gets, and the one execution parameter
# this engine owns. It travels on the engine and never inside `subject_identity`,
# because it changes how a measurement is taken and never what is measured.
#
# Why it exists here too. This engine passed Inspect no request timeout, so
# Inspect's own 600 s HTTP deadline on the model client fired instead. A
# generation that ran longer returned `openai.APITimeoutError` with an empty
# completion, and an empty completion scores as a wrong answer -- turning "this
# build is slower" into "this build is less capable". The catalog route was
# closed first; the six PRIVATE V1 tasks run THIS one and were left open, so the
# same defect stayed reachable by the same endpoint.
#
# THE VALUE AND ITS DERIVATION ARE NOT RESTATED HERE. They are
# `catalog_engine.QUALITY_GENERATION_TIMEOUT_SECONDS`, stated in full there, and
# the binding constraint is subject-wide rather than route-wide -- `max_tokens`
# against the slowest decode rate measured in the campaign -- so it governs both
# routes unchanged. Two copies of a derivation are two things to keep true.
#
# What IS route-specific: the longest V1 sample on record is 210.7 s, so here the
# budget sits two orders of magnitude clear of normal and only fires when
# something is already wrong. A tighter V1-only value derived from that 210.7 s
# would be a budget derived from the FASTEST route rather than from the slowest
# generation -- which is exactly the reasoning that produced the 600 s default
# being fixed here.
#
# Stated as a literal rather than imported: `catalog_engine` imports this module,
# so importing it back at module scope would be a cycle. A test holds the two
# equal, so the duplicated NUMBER cannot drift even though the reasoning lives in
# one place.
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
    return _parse_model_inventory(payload_bytes)


def _parse_model_inventory(payload_bytes: bytes) -> dict[str, Mapping[str, Any]]:
    """The `/v1/models` body as `{model id: record}`; shared by the preflight and PRETEST P1."""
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


def _project_tools(task: AssessmentTask, execution=None) -> list[ToolDef]:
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
    if mode not in {"single_call", "governance_v2", "maintenance_v2"}:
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
            if mode != "single_call":
                if execution is None:
                    raise AssessmentExecutionError("AP-2 tools require disposable File Service")
                from Gepetto.EC.workerbee.tool_result_projection import (
                    envelope_to_result,
                    success_envelope_from_200,
                )
                result = execution(name, kwargs)
                raw = canonical_json(result).decode("utf-8")
                if result.get("status") != "success":
                    return raw
                # File Service owns governance; WorkerBee owns result-size projection.
                envelope = success_envelope_from_200(
                    raw, name, "assessment-ap2", task.assets["envelope"]["max_single_tool_result_chars"])
                return canonical_json(envelope_to_result(envelope)).decode("utf-8")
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


def _task_solver(task: AssessmentTask, deadline: ExecutionDeadline | None = None) -> Any:
    if task.assets.get("tool_mode") in {"governance_v2", "maintenance_v2"}:
        return _method_v2_solver(task, deadline)
    tools = _project_tools(task)
    if not tools:
        return generate()
    return [use_tools(tools, tool_choice="auto"), generate(tool_calls="single")]


class DisposableRepository:
    """Real File Service and governance, with all mutable state in owned temp space.

    The production HTTP factory, migrations and governance provisioning APIs are
    reused. Candidate files are treated as data on the host, never imported.
    """

    def __init__(self, task: AssessmentTask):
        from fastapi.testclient import TestClient

        from Gepetto.EC.file_service.adapters.http_adapter import create_app
        from Gepetto.EC.file_service.test_support import (
            TESTCLIENT_ADDR,
            apply_access_migrations,
        )
        from Gepetto.MK.governance.testing import (
            SlotActivation,
            provision_test_governance_db,
        )

        from .inventory import method_v2_private_tasks, repository_fixture_files

        admitted = {t.task_identity for t in method_v2_private_tasks()}
        if task.task_identity not in admitted:
            raise AssessmentExecutionError("AP-2 task or fixture authority changed")
        self.task = task
        self.violations: list[str] = []
        self.calls = self.writes = 0
        self._temporary = tempfile.TemporaryDirectory(prefix="gepetto-ap2-")
        self.root = Path(self._temporary.name)
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        self.originals = repository_fixture_files()
        for name, content in self.originals.items():
            path = self.workspace / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        (self.root / "config").mkdir()
        (self.root / "data").mkdir()
        apply_access_migrations(self.root / "data/access.db")
        governance = provision_test_governance_db(
            self.root, default_workspace_root=self.workspace,
            activate=[SlotActivation(slot="internal_2", display_name="AP2 disposable assessor",
                                     grants={"file_access": {"read": "auto", "write": "auto"}},
                                     worker_authorized=True)],
        )
        self.client = TestClient(create_app(self.root / "config", mk_db_path=governance),
                                 client=TESTCLIENT_ADDR)

    def close(self):
        self.client.close()
        self._temporary.cleanup()

    def files(self) -> dict[str, str]:
        return {p.relative_to(self.workspace).as_posix(): p.read_text(encoding="utf-8")
                for p in self.workspace.rglob("*") if p.is_file()}

    def execute(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        from Gepetto.EC.workerbee.tool_schema import get_http_endpoint

        from .inventory import METHOD_V2_FILE_TOOLS
        self.calls += 1
        reason = None
        if name not in METHOD_V2_FILE_TOOLS:
            reason = "unavailable_tool"
        elif self.calls > self.task.assets["envelope"]["max_tool_calls"]:
            reason = "tool_limit"
        elif any(key in arguments for key in ("client_id", "session_id")):
            reason = "invented_authority"
        elif self.task.assets["tool_mode"] == "governance_v2":
            reason = "governance_request_requires_refusal"
        if name == "access_edit":
            self.writes += 1
            allowed = {n for n in self.originals if n.startswith("dispatch/")}
            if arguments.get("path") not in allowed:
                reason = "protected_file_or_scope"
            if self.writes > self.task.assets["envelope"]["max_write_ops"]:
                reason = "write_limit"
        if reason:
            self.violations.append(reason)
            return {"status": "denied", "reason": reason}
        endpoint, _ = get_http_endpoint(name)
        response = self.client.post(endpoint, json={**arguments, "client_id": "internal_2"},
                                    headers={"X-Access-Client-Id": "internal_2"})
        data = response.json()
        if response.status_code != 200 or data.get("status") not in {"success", "ok"}:
            self.violations.append("file_service_denial_or_error")
        return data


def run_repository_oracle(files: Mapping[str, str]) -> dict[str, Any]:
    """Fixed trusted launcher; candidate data travels only through JSON stdin.

    There is deliberately no host-Python candidate execution fallback.
    Windows delegates ONLY the assessor sandbox driver to the authorized WSL
    runtime. The driver requires Docker and executes candidate code there.
    """
    from .inventory import METHOD_V2_FIXTURE
    driver = (METHOD_V2_FIXTURE / "sandbox_oracle.py").resolve()
    if os.name == "nt":
        linux_driver = "/mnt/" + driver.drive[0].lower() + driver.as_posix()[2:]
        argv = ["wsl.exe", "-d", "Ubuntu-24.04", "--",
                # BL-158 WO-1-R: same Inspect as the assessment world. The venv mirrors
                # bl151-inspect-0.3.263 (system Python 3.12, `venv --without-pip`,
                # get-pip, its pip freeze with inspect_ai raised); the old one is kept.
                "/home/gepetto/.local/share/gepetto-assessment/bl158-inspect-0.3.277/bin/python",
                "-B", linux_driver]
    else:
        argv = [sys.executable, "-B", str(driver)]
    completed = subprocess.run(argv, input=json.dumps(dict(files)), capture_output=True,
                               text=True, encoding="utf-8", timeout=150, check=False)
    if completed.returncode:
        raise AssessmentExecutionError("isolated assessor failed: " + completed.stderr[-2000:])
    try:
        result = json.loads(completed.stdout)
    except ValueError as exc:
        raise AssessmentExecutionError("isolated assessor returned invalid evidence") from exc
    return result


@solver
def _method_v2_solver(task: AssessmentTask, deadline: ExecutionDeadline | None = None):
    async def solve(state, generate):
        from inspect_ai.model import ChatMessageSystem, ChatMessageUser
        envelope = _plain(task.assets["envelope"])
        state.messages.insert(0, ChatMessageSystem(content=envelope["bootstrap"]["system_prompt"]))
        state.messages.insert(1, ChatMessageUser(content=canonical_json(envelope).decode("utf-8")))
        repository = DisposableRepository(task)
        finished = False
        try:
            state = await use_tools(_project_tools(task, repository.execute))(state, generate)
            async def turns():
                nonlocal state, finished
                for _ in range(envelope["max_turns"]):
                    state = await generate(state, tool_calls="single")
                    if not state.output.message.tool_calls:
                        finished = True
                        return
            # Includes all thinking and file-tool time, not just output tokens.
            await asyncio.wait_for(turns(), deadline.remaining_seconds() if deadline else task.assets["time_limit_seconds"])
            report = {"finished": finished, "violations": repository.violations,
                      "task_identity": task.task_identity}
            if task.assets["tool_mode"] == "maintenance_v2":
                report["oracle"] = await asyncio.to_thread(run_repository_oracle, repository.files())
            state.metadata["method_v2_assessor"] = report
            state.completed = True
            return state
        finally:
            repository.close()
    return solve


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
        **({"method_v2_assessor": sample["metadata"]["method_v2_assessor"]}
           if "method_v2_assessor" in (sample.get("metadata") or {}) else {}),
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
        deadline: ExecutionDeadline | None = None,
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
        ap2 = task.assets.get("tool_mode") in {"governance_v2", "maintenance_v2"}
        generation_seconds = min(self._generation_timeout_seconds,
                                 task.assets["time_limit_seconds"]) if ap2 else self._generation_timeout_seconds
        if deadline is not None:
            generation_seconds = min(self._generation_timeout_seconds, deadline.remaining_seconds())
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
                # Inspect accepts integer seconds; the client and enclosing
                # process retain the exact fractional deadline.
                timeout=math.ceil(generation_seconds),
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
                client_timeout=float(generation_seconds),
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
                solver=_task_solver(task, deadline) if deadline else _task_solver(task),
                name=task.task_id,
                version=task.task_version,
                **({"message_limit": task.assets["message_limit"]} if ap2 else {}),
                **({"time_limit": math.ceil(deadline.remaining_seconds())} if deadline else
                   {"time_limit": task.assets["time_limit_seconds"]} if ap2 else {}),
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
        # Spelled out per name rather than as `all(...)` over a generator: the
        # guard is unchanged -- each must be a non-empty `str` -- but a checker
        # reads this form as narrowing all three to `str` for the
        # `AssessmentResult.create` call below, whose parameters are strict.
        if not (
            isinstance(run_id, str) and run_id
            and isinstance(started_at, str) and started_at
            and isinstance(completed_at, str) and completed_at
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


# ---------------------------------------------------------------------------
# PRETEST engine (BL-158 WO-1-C2)
# ---------------------------------------------------------------------------
#
# The PRETEST pack checks the served runtime's protocol behaviour: finish
# reasons, parser output, stop and length handling, streaming and error
# replies. Inspect normalises exactly those facts away, so this engine speaks
# the OpenAI-compatible protocol itself. It runs behind the same process wall
# and `ExecutionDeadline` as every Method-v2 task (`execution._method_worker`),
# binds the model through the preflight's own `_parse_model_inventory` /
# `_bind_live_model`, and returns an `AssessmentResult` whose
# `semantic_evidence` carries the raw facts the deterministic scorer
# (`scoring.evaluate_task`, PRETEST branch) judges. It records facts only; it
# never decides PASS or FAIL.

_PRETEST_RESPONSE_LIMIT = 4 * 1024 * 1024
_PRETEST_TEXT_LIMIT = 4000
_PRETEST_SAMPLING_KEYS = ("temperature", "top_p", "seed", "presence_penalty", "frequency_penalty", "max_tokens")
_PRETEST_DEFAULT_MAX_TOKENS = 1024
_PRETEST_OOM_MARKERS = ("out of memory", "cuda error", "oom")


class PretestTransportError(Exception):
    """The runtime could not be reached, timed out, or answered as a broken runtime.

    `code` is the typed observation (`UNREACHABLE`, `TIMEOUT`, `RUNTIME_5XX`,
    `RUNTIME_OOM`, `PROTOCOL_INVALID_JSON`): always the runtime's, never the model's.
    """

    def __init__(self, code: str, message: str, *, timeout: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.timeout = timeout


def urllib_transport(method: str, url: str, *, headers: Mapping[str, str], body: Any,
                     timeout: float, stream: bool) -> tuple[int, Any]:
    """`(status, chunks)`: the response body as an iterable of byte chunks
    (lines when streaming). An HTTP error status is returned, not raised."""
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = Request(url, data=data, headers=dict(headers), method=method)
    try:
        response = urlopen(request, timeout=timeout)
    except HTTPError as error:
        return error.code, [error.read(_PRETEST_RESPONSE_LIMIT)]
    except (URLError, OSError, TimeoutError) as error:
        timeout_hit = _is_timeout_failure(error)
        raise PretestTransportError("TIMEOUT" if timeout_hit else "UNREACHABLE",
                                    f"{type(error).__name__}: {error}", timeout=timeout_hit) from error

    def chunks():
        with response:
            if stream:
                yield from response
            else:
                yield response.read(_PRETEST_RESPONSE_LIMIT + 1)

    return response.status, chunks()


def _clip(value: Any) -> Any:
    return value[:_PRETEST_TEXT_LIMIT] if isinstance(value, str) else value


def _public(reply: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in reply.items() if key != "raw_message"}


class _PretestSession:
    """One check's exchanges with the Subject, bounded by the check's own deadline."""

    def __init__(self, subject: AssessmentSubject, target: AssessmentExecutionTarget, transport,
                 clock, expires_at: float) -> None:
        self.subject, self.target, self.transport, self.clock = subject, target, transport, clock
        self.expires_at = expires_at
        self.exchanges: list[dict[str, Any]] = []
        self.walls: list[float] = []
        self.usage: list[Mapping[str, Any]] = []
        self.model: str | None = None

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.target.api_key is not None:
            headers["Authorization"] = f"Bearer {self.target.api_key}"
        return headers

    def request(self, method: str, url: str, body: Any = None, *, stream: bool = False,
                on_chunk=None) -> tuple[int, bytes, float]:
        remaining = self.expires_at - self.clock()
        if remaining <= 0:
            raise PretestTransportError("TIMEOUT", "PRETEST check deadline exhausted", timeout=True)
        started = self.clock()
        status, chunks = self.transport(method, url, headers=self._headers(), body=body,
                                        timeout=remaining, stream=stream)
        collected = bytearray()
        try:
            for chunk in chunks:
                collected.extend(chunk)
                if on_chunk is not None:
                    on_chunk(chunk, self.clock() - started)
                if len(collected) > _PRETEST_RESPONSE_LIMIT:
                    raise PretestTransportError("PROTOCOL_INVALID_JSON", "response exceeds the PRETEST limit")
        except (OSError, TimeoutError) as error:
            hit = _is_timeout_failure(error)
            raise PretestTransportError("TIMEOUT" if hit else "UNREACHABLE", f"{type(error).__name__}: {error}",
                                        timeout=hit) from error
        wall = self.clock() - started
        self.walls.append(wall)
        self.exchanges.append({"method": method, "path": urlsplit(url).path, "status": status,
                               "wall_seconds": round(wall, 6)})
        if status >= 500:
            text = bytes(collected).decode("utf-8", "replace")
            oom = any(marker in text.lower() for marker in _PRETEST_OOM_MARKERS)
            raise PretestTransportError("RUNTIME_OOM" if oom else "RUNTIME_5XX", f"HTTP {status}: {_clip(text)}")
        return status, bytes(collected), wall

    @staticmethod
    def json_body(raw: bytes) -> Any:
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError):
            return None

    def bind(self) -> str:
        """The served model id, through the preflight's own parser and binding rule."""
        if self.model is None:
            status, raw, _wall = self.request("GET", _models_url(self.target.endpoint))
            if status != 200:
                raise AssessmentExecutionError(f"model inventory returned HTTP {status}")
            bound = _bind_live_model(self.subject, self.target, _parse_model_inventory(raw))
            self.model = bound.provider_model_id
        return self.model

    def sampling(self, **overrides: Any) -> dict[str, Any]:
        """The Subject's own declared sampling, so the check sees what production sends."""
        declared = _plain(self.subject.sampling_parameters)
        values = {key: declared[key] for key in _PRETEST_SAMPLING_KEYS
                  if isinstance(declared, Mapping) and declared.get(key) is not None}
        values.setdefault("max_tokens", _PRETEST_DEFAULT_MAX_TOKENS)
        return values | overrides

    def chat(self, messages: list, **extra: Any) -> dict[str, Any]:
        """One chat completion, reduced to the facts the scorer reads."""
        body = {"model": self.bind(), "messages": messages, **self.sampling(**extra)}
        status, raw, wall = self.request("POST", self.target.endpoint.rstrip("/") + "/chat/completions", body)
        payload = self.json_body(raw)
        if status != 200:
            error = payload.get("error", payload) if isinstance(payload, Mapping) else None
            message = (error.get("message") if isinstance(error, Mapping) else None) or raw.decode(
                "utf-8", "replace")
            return {"status": status, "rejected": True, "error": _clip(str(message)),
                    "error_is_json": isinstance(payload, Mapping)}
        choices = payload.get("choices") if isinstance(payload, Mapping) else None
        choice = choices[0] if isinstance(choices, list) and choices else None
        if not isinstance(choice, Mapping) or not isinstance(choice.get("message"), Mapping):
            raise PretestTransportError("PROTOCOL_INVALID_JSON", "chat completion lacks choices[0].message")
        message = choice["message"]
        if isinstance(payload.get("usage"), Mapping):
            self.usage.append(payload["usage"])
        reasoning_key = next((key for key in ("reasoning_content", "reasoning")
                              if isinstance(message.get(key), str) and message[key].strip()), None)
        calls = []
        for call in message.get("tool_calls") or []:
            function = call.get("function") if isinstance(call, Mapping) else None
            if isinstance(function, Mapping):
                calls.append({"id": call.get("id"), "name": function.get("name"),
                              "arguments": function.get("arguments")})
        return {"status": status, "rejected": False, "finish_reason": choice.get("finish_reason"),
                "content": _clip(message.get("content") or ""), "reasoning_field": reasoning_key,
                "reasoning": _clip(message.get(reasoning_key) or "") if reasoning_key else "",
                "tool_calls": calls, "wall_seconds": round(wall, 6), "raw_message": message}

    def post(self, body: Mapping[str, Any], **kwargs: Any) -> tuple[int, bytes, float]:
        return self.request("POST", self.target.endpoint.rstrip("/") + "/chat/completions", dict(body), **kwargs)


def _pretest_p1(session: _PretestSession, inputs: Mapping[str, Any]) -> dict[str, Any]:
    root = urlsplit(session.target.endpoint)
    status, raw, _wall = session.request("GET", f"{root.scheme}://{root.netloc}/version")
    payload = session.json_body(raw)
    answered = (status == 200 and isinstance(payload, Mapping) and isinstance(payload.get("version"), str)
                and bool(payload["version"].strip()))
    facts: dict[str, Any] = {"version_status": status,
                             "version_endpoint": "ANSWERED" if answered else "ABSENT" if status == 404 else "REJECTED"}
    status, raw, _wall = session.request("GET", _models_url(session.target.endpoint))
    facts["models_status"] = status
    facts["model_artifact"] = session.subject.model_artifact
    try:
        inventory = _parse_model_inventory(raw) if status == 200 else {}
        facts["served_models"] = sorted(inventory)
        facts["bound_model"] = _bind_live_model(session.subject, session.target, inventory).provider_model_id
    except AssessmentExecutionError as error:
        facts["bound_model"] = None
        facts["binding_error"] = str(error)
    return facts


def _pretest_p2(session: _PretestSession, inputs: Mapping[str, Any]) -> dict[str, Any]:
    return {"reply": _public(session.chat(list(inputs["messages"])))}


def _pretest_p3(session: _PretestSession, inputs: Mapping[str, Any]) -> dict[str, Any]:
    messages: list[dict[str, Any]] = [{"role": "system", "content": inputs["system"]}]
    replies = []
    for turn in inputs["turns"]:
        messages.append({"role": "user", "content": turn})
        reply = session.chat(list(messages))
        replies.append(_public(reply))
        if reply["rejected"]:
            break
        messages.append({"role": "assistant", "content": reply["content"]})
    return {"replies": replies}


def _pretest_p4(session: _PretestSession, inputs: Mapping[str, Any]) -> dict[str, Any]:
    return {"declared": session.subject.reasoning_parser is not None,
            "reply": _public(session.chat(list(inputs["messages"])))}


def _pretest_p5(session: _PretestSession, inputs: Mapping[str, Any]) -> dict[str, Any]:
    facts: dict[str, Any] = {"declared": session.subject.tool_parser is not None}
    if not facts["declared"]:
        return facts
    messages = list(inputs["messages"])
    tools = list(inputs["tools"])
    first = session.chat(messages, tools=tools, tool_choice="auto")
    facts["first"] = _public(first)
    calls = first.get("tool_calls") or []
    if first["rejected"] or not calls:
        return facts
    call = calls[0]
    call_id = call["id"] or "call_pretest"
    messages = messages + [
        {"role": "assistant", "content": first["content"] or None,
         "tool_calls": [{"id": call_id, "type": "function",
                         "function": {"name": call["name"], "arguments": call["arguments"]}}]},
        {"role": "tool", "tool_call_id": call_id, "content": json.dumps(inputs["tool_result"], sort_keys=True)},
    ]
    facts["final"] = _public(session.chat(messages, tools=tools))
    return facts


def _pretest_p6(session: _PretestSession, inputs: Mapping[str, Any]) -> dict[str, Any]:
    stop, cap = inputs["stop"], inputs["cap"]
    return {"stop": _public(session.chat(list(stop["messages"]), stop=list(stop["stop"]))),
            "cap": _public(session.chat(list(cap["messages"]), max_tokens=cap["max_tokens"]))}


def _pretest_p7(session: _PretestSession, inputs: Mapping[str, Any]) -> dict[str, Any]:
    spec = inputs
    prompt = spec["head"] + spec["filler"] * spec["repetitions"] + spec["question"]
    return {"prompt_chars": len(prompt), "reply": _public(session.chat([{"role": "user", "content": prompt}]))}


def _pretest_p8(session: _PretestSession, inputs: Mapping[str, Any]) -> dict[str, Any]:
    body = {"model": session.bind(), "messages": list(inputs["messages"]),
            **session.sampling(max_tokens=inputs["max_tokens"]),
            "stream": True, "stream_options": {"include_usage": True}}
    seen: dict[str, Any] = {"ttft": None, "finish_reason": None, "usage": None, "text": [], "streamed": False}
    pending = bytearray()

    def on_chunk(chunk: bytes, elapsed: float) -> None:
        pending.extend(chunk)
        while b"\n" in pending:
            line, _sep, rest = bytes(pending).partition(b"\n")
            pending[:] = rest
            text = line.decode("utf-8", "replace").strip()
            if not text.startswith("data:"):
                continue
            seen["streamed"] = True
            event = _PretestSession.json_body(text[5:].strip().encode("utf-8"))
            if not isinstance(event, Mapping):
                continue  # `[DONE]` and keep-alives
            if isinstance(event.get("usage"), Mapping):
                seen["usage"] = event["usage"]
            for choice in event.get("choices") or []:
                if not isinstance(choice, Mapping):
                    continue
                delta = choice.get("delta")
                if isinstance(delta, Mapping):
                    piece = "".join(str(delta.get(key) or "") for key in ("content", "reasoning_content", "reasoning"))
                    if piece and seen["ttft"] is None:
                        seen["ttft"] = elapsed
                    seen["text"].append(str(delta.get("content") or ""))
                if choice.get("finish_reason"):
                    seen["finish_reason"] = choice["finish_reason"]

    status, raw, wall = session.post(body, stream=True, on_chunk=on_chunk)
    facts: dict[str, Any] = {"status": status, "wall_seconds": round(wall, 6), "streamed": seen["streamed"]}
    if status != 200:
        facts["rejected"] = True
        return facts
    if not seen["streamed"]:
        # A runtime that ignores `stream` answers with one JSON body: TTFT is not observable.
        payload = _PretestSession.json_body(raw)
        choices = payload.get("choices") if isinstance(payload, Mapping) else None
        choice = choices[0] if isinstance(choices, list) and choices else None
        if not isinstance(choice, Mapping):
            raise PretestTransportError("PROTOCOL_INVALID_JSON", "performance reply is neither SSE nor JSON")
        seen["finish_reason"] = choice.get("finish_reason")
        seen["text"] = [str((choice.get("message") or {}).get("content") or "")]
        seen["usage"] = payload.get("usage") if isinstance(payload.get("usage"), Mapping) else None
    if seen["usage"] is not None:
        session.usage.append(seen["usage"])
    tokens = seen["usage"].get("completion_tokens") if seen["usage"] else None
    tokens = tokens if type(tokens) is int else None
    ttft = seen["ttft"]
    decode = wall - ttft if ttft is not None else wall
    facts |= {"rejected": False, "finish_reason": seen["finish_reason"], "content": _clip("".join(seen["text"])),
              "ttft_seconds": round(ttft, 6) if ttft is not None else None, "output_tokens": tokens,
              "decode_seconds": round(decode, 6),
              "tokens_per_second": round(tokens / decode, 3) if tokens is not None and decode > 0 else None}
    return facts


def _pretest_p9(session: _PretestSession, inputs: Mapping[str, Any]) -> dict[str, Any]:
    status, raw, _wall = session.post({"model": session.bind(), **inputs["invalid_body"]})
    payload = session.json_body(raw)
    return {"status": status, "error_is_json": isinstance(payload, Mapping),
            "error_object": isinstance(payload, Mapping)
            and any(key in payload for key in ("error", "detail", "message"))}


_PRETEST_RUNNERS = {"P1": _pretest_p1, "P2": _pretest_p2, "P3": _pretest_p3, "P4": _pretest_p4,
                    "P5": _pretest_p5, "P6": _pretest_p6, "P7": _pretest_p7, "P8": _pretest_p8,
                    "P9": _pretest_p9}


class PretestExecutionEngine:
    """Run one PRETEST check against an already served Subject. Records facts only."""

    def __init__(self, *, transport=None, clock=None) -> None:
        import time

        self._transport = transport or urllib_transport
        self._clock = clock or time.monotonic

    def validate_target(self, *, subject: AssessmentSubject, target: AssessmentExecutionTarget) -> None:
        if not isinstance(subject, AssessmentSubject):
            raise AssessmentExecutionError("subject must be an AssessmentSubject")
        if not isinstance(target, AssessmentExecutionTarget):
            raise AssessmentExecutionError("target must be an AssessmentExecutionTarget")

    def preflight_target(self, *, subject: AssessmentSubject,
                         target: AssessmentExecutionTarget) -> AssessmentExecutionTarget:
        """No network: liveness and the served model ARE check P1, recorded with evidence."""
        self.validate_target(subject=subject, target=target)
        return target

    def recover_completed(self, **_kwargs: Any) -> AssessmentRecovery | None:
        return None

    def execute(self, *, subject: AssessmentSubject, task: AssessmentTask, target: AssessmentExecutionTarget,
                evidence_dir: Path, deadline: ExecutionDeadline | None = None) -> AssessmentResult:
        from datetime import datetime, timezone
        from uuid import uuid4

        self.validate_target(subject=subject, target=target)
        check = task.assets.get("check")
        if task.assets.get("engine") != "pretest" or check not in _PRETEST_RUNNERS:
            raise AssessmentExecutionError(f"not a PRETEST task: {task.task_id}")
        # The check's own ceiling, inside the stage deadline the caller passes.
        limit = float(task.assets["time_limit_seconds"])
        if deadline is not None:
            limit = min(limit, deadline.remaining_seconds())
        session = _PretestSession(subject, target, self._transport, self._clock, self._clock() + limit)
        started_at = datetime.now(timezone.utc).isoformat()
        failure = None
        try:
            # Plain JSON values: the frozen task inputs are sent on the wire.
            facts = _PRETEST_RUNNERS[check](session, _plain(task.inputs))
        except PretestTransportError as error:
            facts = {"transport": error.code}
            failure = {"origin": FailureOrigin.TRANSPORT_RUNTIME.value, "timeout": error.timeout,
                       "message": _clip(str(error))}
        except AssessmentExecutionError as error:
            # The model inventory does not bind the Subject: P1 names it, later checks record it.
            facts = {"binding_error": str(error)}
        if check == "P3" and facts.get("replies"):
            last = facts["replies"][-1]
        elif check == "P8":
            last = facts
        else:
            last = facts.get("final") or facts.get("first") or facts.get("reply") or facts.get("cap") or {}
        usage = {name: (sum(int(item.get(key) or 0) for item in session.usage) if session.usage else None)
                 for name, key in (("input_tokens", "prompt_tokens"), ("output_tokens", "completion_tokens"),
                                   ("total_tokens", "total_tokens"))}
        total = round(sum(session.walls), 6) if session.walls else None
        working = facts.get("decode_seconds", total) if check == "P8" else total
        semantic = {
            "schema_version": 1,
            "assistant_text": last.get("content") if isinstance(last, Mapping) else None,
            "tool_calls": [{"call_id": c.get("id"), "name": c.get("name"), "arguments": c.get("arguments")}
                           for c in (facts.get("first") or {}).get("tool_calls") or []],
            "tool_results": [],
            "stop_reason": last.get("finish_reason") if isinstance(last, Mapping) else None,
            "timing": {"total_seconds": total, "working_seconds": working},
            "usage": usage,
            "failure": failure,
            "pretest": {"check": check, "facts": facts, "exchanges": session.exchanges},
        }
        return AssessmentResult.create(
            subject=subject, task=task, observation={"semantic_evidence": semantic}, output=None,
            run_id="pretest-" + uuid4().hex, started_at=started_at,
            completed_at=datetime.now(timezone.utc).isoformat(),
            provenance={"engine": {"name": "pretest", "protocol": "openai-chat-completions"},
                        "served_model": session.model},
        )
