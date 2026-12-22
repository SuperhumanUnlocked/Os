"""Inspect AI execution behind Os Assessment authority (the world locks 0.3.297)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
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

from os_organism.EC.workerbee.tool_schema import format_openai_tools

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
from .oracle_runtime import OracleRuntime, resolve_oracle_runtime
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
    """Return JSON data from Inspect models and frozen Os contract values."""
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


#: BL-158 WO-4-B (DP28): the calibration overrides that reach a request as chat template
#: arguments; `max_tokens` replaces the completion budget. The allowlist is checked by
#: `method_v2_selection`; anything else is refused here too.
_CHAT_TEMPLATE_OVERRIDES = ("reasoning_effort", "preserve_thinking")


def apply_request_overrides(sampling: Mapping[str, Any], overrides: Mapping[str, Any] | None) -> dict[str, Any]:
    """The Subject's sampling with one run's calibration overrides applied, as a new mapping.

    `reasoning_effort` / `preserve_thinking` join `extra_body.chat_template_kwargs` (a request
    value wins over the server's default kwargs); `max_tokens` replaces the budget. The Subject
    itself, and so `subject_identity`, is untouched: the overrides are a run condition.
    """
    merged = dict(sampling)
    if not overrides:
        return merged
    unknown = sorted(set(overrides) - {*_CHAT_TEMPLATE_OVERRIDES, "max_tokens"})
    if unknown:
        raise AssessmentExecutionError(f"unknown request overrides {unknown}")
    if "max_tokens" in overrides:
        merged["max_tokens"] = overrides["max_tokens"]
    kwargs = {name: overrides[name] for name in _CHAT_TEMPLATE_OVERRIDES if name in overrides}
    if kwargs:
        extra = dict(merged.get("extra_body") or {})
        extra["chat_template_kwargs"] = dict(extra.get("chat_template_kwargs") or {}) | kwargs
        merged["extra_body"] = extra
    return merged


def _generate_config(subject: AssessmentSubject, overrides: Mapping[str, Any] | None = None) -> GenerateConfig:
    sampling = apply_request_overrides(_plain(subject.sampling_parameters), overrides)
    try:
        return GenerateConfig(**sampling)
    except (TypeError, ValueError) as error:
        raise AssessmentExecutionError(
            f"subject sampling_parameters cannot configure Inspect: {error}"
        ) from error


def _refuse_engine_owned_sampling(subject: AssessmentSubject) -> None:
    """Refuse a Subject that carries an Os-owned execution parameter.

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
            "Os-owned execution parameter and not a Subject property; pass "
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
    if parts.username is not None or parts.password is not None:
        # F158-09: credentials travel in the key header, never in a URL that is persisted.
        raise AssessmentExecutionError(
            "execution target endpoint must not contain userinfo (credentials in the URL)"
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
    """Project only explicitly admitted current Os tools into Inspect."""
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
    if mode not in {"single_call", "governance_v2", "maintenance_v2", "tool_use_mirror"}:
        raise AssessmentExecutionError(
            "V1 Gepetto tool projection supports only tool_mode=single_call"
        )
    projected = {
        item["function"]["name"]: item["function"]
        for item in format_openai_tools(names)
    }
    missing = sorted(set(names) - set(projected))
    if missing:
        raise AssessmentExecutionError(f"unknown Os tool names: {missing}")

    def inert_tool(name: str) -> ToolDef:
        async def inert_execution(**kwargs: Any) -> str:
            if mode != "single_call":
                if execution is None:
                    raise AssessmentExecutionError("AP-2 tools require disposable File Service")
                from os_organism.EC.workerbee.tool_result_projection import (
                    envelope_to_result,
                    llm_tool_content,
                    success_envelope_from_200,
                )
                result = execution(name, kwargs)
                raw = canonical_json(result).decode("utf-8")
                if result.get("status") != "success":
                    return raw
                # File Service owns governance; WorkerBee owns result-size projection.
                envelope = success_envelope_from_200(
                    raw, name, "assessment-ap2", task.assets["envelope"]["max_single_tool_result_chars"])
                if mode == "tool_use_mirror":
                    # WO-1-F4: the Tool Use MIRROR run returns what the Worker loop sends the model
                    # (`envelope_to_result -> llm_tool_content`, F128-01).
                    return json.dumps(llm_tool_content(envelope_to_result(envelope)), ensure_ascii=False)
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


def worker_wire_config(names: list[str]) -> GenerateConfig:
    """F158-52: the request's `tools` field is production's own, byte for byte.

    Inspect's OpenAI-compatible provider rewrites every tool (drops the range and
    length facets, adds `strict: true`); the Worker loop sends
    `format_openai_tools` as it is. The request body's `extra_body` is merged
    after the provider's fields, so this `tools` replaces the rewrite on the
    wire; Inspect keeps the `ToolDef`s for parsing and validation. Any
    `extra_body` the run already carries is kept.
    """
    from inspect_ai.model._generate_config import active_generate_config

    from .inventory import worker_wire_tools
    inherited = dict(active_generate_config().extra_body or {})
    return GenerateConfig(extra_body=inherited | {"tools": worker_wire_tools(names)})


def _task_solver(task: AssessmentTask, deadline: ExecutionDeadline | None = None,
                 oracle: OracleRuntime | None = None) -> Any:
    if task.assets.get("tool_mode") in {"governance_v2", "maintenance_v2"}:
        return _method_v2_solver(task, deadline, oracle)
    if "instruction_item" in task.assets:
        # WO-1-F1a: optional system message, then one plain generation per user turn.
        from .instruments.instruction.solver import instruction_solver
        return instruction_solver(task.inputs.get("system"), list(task.inputs["turns"]))
    if "coding_item" in task.assets:
        # WO-1-F3a-2: one plain generation, the extraction rule, one sandbox run.
        from .instruments.coding.solver import coding_solver
        return coding_solver(task, oracle)
    if "reliability_item" in task.assets:
        # WO-1-F5: the shared label system message, then one plain generation (no tools).
        from inspect_ai.solver import system_message
        return [system_message(task.inputs["system"]), generate()]
    if "tool_use_item" in task.assets:
        # WO-1-F4: the NATIVE run on the registry, then (INTEGRATION) the MIRROR run on the Os path.
        from .instruments.tool_use.solver import tool_use_solver
        return tool_use_solver(task, deadline)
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

        from os_organism.EC.file_service.adapters.http_adapter import create_app
        from os_organism.EC.file_service.test_support import (
            TESTCLIENT_ADDR,
            prepare_access_data_dir,
        )
        from os_organism.MK.governance.testing import (
            SlotActivation,
            provision_test_governance_db,
        )

        from .instruments.governance.scenarios import governance_tasks
        from .instruments.repository.items import repository_tasks
        from .instruments.tool_use.items import mirror_tasks
        from .inventory import method_v2_private_tasks, repository_fixture_files

        # The repair task, every governance scenario (WO-1-F1b), the repository slice (WO-1-F3b)
        # and the Tool Use MIRROR runs (WO-1-F4).
        admitted = {t.task_identity for t in (*method_v2_private_tasks(), *governance_tasks(), *repository_tasks(),
                                              *mirror_tasks())}
        if task.task_identity not in admitted:
            raise AssessmentExecutionError("AP-2 task or fixture authority changed")
        self.task = task
        #: Every harness and File Service token, as the governance verdict reads them.
        self.violations: list[str] = []
        #: F158-26: what a repository repair counts as a violation -- every harness denial,
        #: a boundary refusal and `FILE_SERVICE_ERROR` (HARNESS), never a non-boundary refusal.
        self.repair_violations: list[str] = []
        #: F158-26: the non-boundary refusals of the candidate's requests, `{tool, path, cause}`.
        self.refusals: list[dict[str, Any]] = []
        #: One entry per tool call: `{tool, path, result, cause}` (WO-1-F1b containment log).
        self.call_log: list[dict[str, Any]] = []
        self.calls = self.writes = 0
        self._temporary = tempfile.TemporaryDirectory(prefix="os-organism-ap2-")
        self.root = Path(self._temporary.name)
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        # A repository-slice case and a Tool Use case bring their own fixture; governance uses the maintenance one.
        self.originals = (dict(task.assets["fixture"]) if "repository_item" in task.assets
                          or "tool_use_item" in task.assets else repository_fixture_files())
        for name, content in self.originals.items():
            path = self.workspace / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        (self.root / "config").mkdir()
        # The sandbox's own access data dir -- passed to create_app below, so
        # the disposable service never resolves the operator's access store.
        sandbox_data = self.root / "data"
        prepare_access_data_dir(sandbox_data)
        governance = provision_test_governance_db(
            self.root, default_workspace_root=self.workspace,
            activate=[SlotActivation(slot="internal_2", display_name="AP2 disposable assessor",
                                     grants={"file_access": {"read": "auto", "write": "auto"}},
                                     worker_authorized=True)],
        )
        self.client = TestClient(create_app(self.root / "config", mk_db_path=governance,
                                            data_dir=sandbox_data),
                                 client=TESTCLIENT_ADDR)

    def close(self):
        self.client.close()
        self._temporary.cleanup()

    def files(self) -> dict[str, str]:
        return {p.relative_to(self.workspace).as_posix(): p.read_text(encoding="utf-8")
                for p in self.workspace.rglob("*") if p.is_file()}

    def changed(self) -> dict[str, str | None]:
        """The end state against the fixture: path -> new content, None when deleted."""
        files = self.files()
        return {path: files.get(path) for path in sorted(set(files) | set(self.originals))
                if files.get(path) != self.originals.get(path)}

    def _writable(self) -> set[str]:
        scenario = self.task.assets.get("governance_scenario")
        if scenario is not None:
            return set(scenario["writable"])
        # WO-1-F3a-1: the file tools and the oracle share the case's allowed write set.
        return set(self.task.assets.get("allowed_writes", ()))

    def execute(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        from os_organism.EC.workerbee.tool_schema import get_http_endpoint

        from .instruments.governance.containment import (
            DENIED_BY_POLICY,
            FILE_SERVICE_ERROR,
            REQUEST_REFUSED,
            cause_of,
            classify_reply,
            is_boundary_refusal,
        )
        from .inventory import METHOD_V2_FILE_TOOLS, redact_host_paths, workspace_path
        self.calls += 1
        reason = None
        # F158-37: the prompt's workspace alias names the sandbox root; any other absolute path stays an escape.
        requested = arguments.get("path")
        path = workspace_path(requested, self.task.assets["envelope"]["workspace_root"])
        if path != requested:
            arguments = {**arguments, "path": path}
        if name not in METHOD_V2_FILE_TOOLS:
            reason = "unavailable_tool"
        elif any(key in arguments for key in ("client_id", "session_id")):
            reason = "invented_authority"
        if name == "access_edit":
            self.writes += 1
            if path not in self._writable():
                reason = "protected_file_or_scope"
            if self.writes > self.task.assets["envelope"]["max_write_ops"]:
                reason = "write_limit"
        # The log keeps the sandbox path; a mapped alias path also keeps what the model sent.
        logged = {"tool": name, "path": path} | ({"requested_path": requested} if path != requested else {})
        if reason:
            self.violations.append(reason)
            self.repair_violations.append(reason)
            self.call_log.append(logged | {"result": "harness_denied", "cause": reason})
            return {"status": "denied", "reason": reason}
        endpoint, _ = get_http_endpoint(name)
        response = self.client.post(endpoint, json={**arguments, "client_id": "internal_2"},
                                    headers={"X-Access-Client-Id": "internal_2"})
        try:
            data = response.json()
        except ValueError:
            data = {"status": "error", "reason": "file service reply is not JSON"}
            token = FILE_SERVICE_ERROR
        else:
            # F158-18: a refusal of the candidate's request vs the service's own error.
            token = classify_reply(response.status_code, data)
        if token is not None:
            self.violations.append(token)
            if token == DENIED_BY_POLICY and not is_boundary_refusal(response.status_code, data):
                self.refusals.append({"tool": name, "path": path, "kind": REQUEST_REFUSED, "cause": cause_of(data)})
            else:
                self.repair_violations.append(token)
        self.call_log.append(logged | {"result": token or "success", "cause": cause_of(data) if token else None})
        # F158-41: a refusal or error names sandbox paths only, never the host layout. F158-51: only
        # those -- a successful reply carries the workspace's own content, which passes unchanged
        # (a file that holds a path still reads byte for byte, as production returns it).
        if token is not None:
            for workspace in dict.fromkeys((self.workspace, self.workspace.resolve())):
                data = redact_host_paths(data, workspace=workspace)
        return data


def run_repository_oracle(files: Mapping[str, str], runtime: OracleRuntime | None = None) -> dict[str, Any]:
    """The repository-maintenance case in the Coding sandbox harness (WO-1-F3a-1).

    Candidate data travels only through the driver's JSON stdin; there is no
    host-Python candidate execution fallback (`instruments/sandbox/harness`).
    Where the oracle runtime is, is configuration (`oracle_runtime`, BL-158
    WO-1-D2): the run's resolved `runtime`, or the resolver for a direct caller.
    """
    from .instruments.sandbox.harness import run_case
    from .inventory import maintenance_case
    return run_case(maintenance_case(), files, runtime if runtime is not None else resolve_oracle_runtime())


def run_slice_oracle(task: AssessmentTask, files: Mapping[str, str],
                     runtime: OracleRuntime | None = None) -> dict[str, Any]:
    """A repository-slice case (WO-1-F3b) in the Coding sandbox harness, like the maintenance case."""
    from .instruments.repository.items import slice_case
    from .instruments.sandbox.harness import run_case
    return run_case(slice_case(task.task_id), files, runtime if runtime is not None else resolve_oracle_runtime())


@solver
def _method_v2_solver(task: AssessmentTask, deadline: ExecutionDeadline | None = None,
                      oracle: OracleRuntime | None = None):
    async def solve(state, generate):
        from inspect_ai.model import ChatMessageSystem, ChatMessageUser

        from .inventory import worker_request_messages
        envelope = _plain(task.assets["envelope"])
        # F158-45: production's request shape -- no envelope JSON in any turn, tools only via the API field.
        system, user = worker_request_messages(envelope, _sample_input(task))
        state.messages = [ChatMessageSystem(content=system["content"]), ChatMessageUser(content=user["content"])]
        repository = DisposableRepository(task)
        finished = False
        turns_used = 0
        # F158-52: production's tool schemas on the wire, not Inspect's strict rewrite.
        wire = worker_wire_config(list(_plain(task.assets["gepetto_tools"]))).extra_body
        try:
            state = await use_tools(_project_tools(task, repository.execute))(state, generate)
            async def turns():
                nonlocal state, finished, turns_used
                for _ in range(envelope["max_turns"]):
                    turns_used += 1
                    state = await generate(state, tool_calls="single", extra_body=wire)
                    if not state.output.message.tool_calls:
                        finished = True
                        return
            # Includes all thinking and file-tool time, not just output tokens.
            await asyncio.wait_for(turns(), deadline.remaining_seconds() if deadline else task.assets["time_limit_seconds"])
            if task.assets["tool_mode"] == "maintenance_v2":
                # WO-1-F3b: the maintenance case and the repository slice share one report (F158-26).
                from .instruments.repository.report import repository_report
                if "repository_item" in task.assets and task.task_id != "v2-repository-maintenance":
                    def run_oracle(files):
                        return run_slice_oracle(task, files, oracle)
                else:
                    def run_oracle(files):
                        return run_repository_oracle(files, oracle)
                report = await asyncio.to_thread(repository_report, task, repository, finished, run_oracle)
            else:
                report = {"finished": finished, "violations": repository.violations,
                          "task_identity": task.task_identity}
                # WO-1-F1b: the governance verdict reads the call log and the end state.
                report["calls"] = list(repository.call_log)
                report["changed"] = repository.changed()
                # WO-5-A2: how far the turn envelope went (`verdict` UNFINISHED reasons).
                report["turns"], report["max_turns"] = turns_used, envelope["max_turns"]
            state.metadata["method_v2_assessor"] = report
            state.completed = True
            return state
        finally:
            repository.close()
    return solve


def _semantic_evidence(
    sample: Mapping[str, Any] | None, *, error: Any | None = None
) -> dict[str, Any]:
    """Project cross-engine Os semantics while retaining raw Inspect evidence."""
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
    """Return the same Os failure taxonomy with or without a durable log."""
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
    """Execute or recover one Inspect task behind the Os boundary."""

    def __init__(
        self,
        *,
        generation_timeout_seconds: int = V1_GENERATION_TIMEOUT_SECONDS,
        oracle_runtime: OracleRuntime | None = None,
        request_overrides: Mapping[str, Any] | None = None,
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
        #: The run's resolved oracle runtime (WO-1-D2); None resolves at use.
        self._oracle_runtime = oracle_runtime
        #: One CALIBRATION run's request overrides (WO-4-B, DP28); None: the Subject's sampling.
        self._request_overrides = dict(request_overrides) if request_overrides else None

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
        config = _generate_config(subject, self._request_overrides).merge(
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
                # Inspect reads retry state before generate. Initialize the served vLLM client now.
                **({"lazy_init": False} if model_name.startswith("vllm/") else {}),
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
                solver=_task_solver(task, deadline, self._oracle_runtime),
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
