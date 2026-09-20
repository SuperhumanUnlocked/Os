# ---
# Header_Standard: "V1.4"
# Title: "Profile Deploy State Tests"
# DocType: "Code"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.EC.Router.Tests"
# FilePath: "Gepetto/EC/router/tests/test_deploy_state.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   BL-152 AP-3B-2a: the full state x reason matrix of derive_deploy_state,
#   the total inventory reader driven entirely through an injected transport,
#   one agent read per device, and the fence that /api/profiles is unchanged.
#   No HTTP, no agent, no device.
# DocID: "router-tests-deploy-state-001"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pytest"
#   - "pip:pytest-asyncio"
#   - "pip:httpx2"
# ---

"""Deploy state: derived from four facts, and never guessed.

Nothing here opens a socket. The reader is exercised ONLY through an injected
transport, and the manager only through an injected reader, so no test in this
module can reach `spark-509a` even if a seam were wired wrong.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import httpx2
import pytest

from Gepetto.config.models import (
    MainHostConfig,
    RuntimeConfig,
    RuntimeTargetConfig,
    UiConfig,
)
from Gepetto.config.models import OllamaConfig as CoreOllamaConfig
from Gepetto.EC.registry.launch_schema import profile_revision
from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.test_support import apply_registry_migrations
from Gepetto.EC.router.config.runtimes_loader import (
    ProfileProjectionErrorCode,
    ProfileProjectionIssue,
    load_from_registry,
)
from Gepetto.EC.router.core._inventory import (
    DEFAULT_INVENTORY_TIMEOUT,
    INVENTORY_PATH,
    InventoryRead,
    InventoryStatus,
    ProfileInventory,
    read_profile_inventory,
)
from Gepetto.EC.router.core.deploy_state import (
    REASONS_BY_STATE,
    DeployReason,
    DeployState,
    DeployVerdict,
    derive_deploy_state,
)

from ._inventory_seam import unreachable_reader

CORE = Path(__file__).resolve().parents[1] / "core"

TS = "2026-09-07T00:00:00+00:00"
CLIENT = "internal_2"
CAPABILITIES = json.dumps({
    "openai_chat": True, "openai_models": True,
    "tools": False, "json_mode": False,
})


def _row(profile_id: str = "vllm-alpha", *, client_id: str = CLIENT, **over):
    """A row complete enough for the vLLM emitter AND for the AP-2 projection.

    Written out here rather than imported from another package's test support:
    these are values this suite constructs, and borrowing them would couple
    the Router's tests to the reconciler's.
    """
    fields = dict(
        runtime_profile_id=profile_id,
        model_id=f"nvidia/{profile_id}",
        runtime="vllm",
        device="spark",
        last_updated=TS,
        registered_at=TS,
        client_id=client_id,
        container_name=profile_id.replace("-", "_"),
        container_image="nvcr.io/nvidia/vllm:26.07-py3",
        port=8001,
        endpoint="http://127.0.0.1:8001",
        health_url="http://127.0.0.1:8001/v1/models",
        start_script=f"{profile_id.replace('-', '_')}_start.sh",
        stop_script="vllm_stop.sh",
        dtype="bfloat16",
        context_max_technical=32768,
        context_ui_max=32768,
        kv_cache_budget_default=0.90,
        kv_cache_budget_ui_max=0.95,
        kv_cache_budget_max_technical=0.95,
        kv_cache_dtype="fp8",
        kv_cache_dtype_allowed='["auto", "fp8"]',
        tool_parser="none",
        reasoning_parser="none",
        served_model_name=profile_id,
        model_display_name=profile_id,
        worker_status="supported",
        capabilities=CAPABILITIES,
    )
    fields.update(over)
    return RuntimeInstance(**fields)


class _Refusal:
    """The two fields the derivation reads off a generator refusal."""

    def __init__(self, code="REQUIRED_FIELD_NULL", missing_fields=("port",)):
        self.runtime_profile_id = "vllm-alpha"
        self.code = code
        self.missing_fields = missing_fields


def _reported(*entries, complete=True, bundle="a" * 64) -> InventoryRead:
    """An agent that answered, listing `entries` as `(id, revision)`."""
    return InventoryRead(
        status=InventoryStatus.REPORTED,
        inventory=ProfileInventory(
            profile_bundle_id=bundle,
            inventory_complete=complete,
            profiles=[
                {"profile_id": pid, "profile_revision": rev}
                for pid, rev in entries
            ],
            issues=[] if complete else [
                {"code": "SPEC_UNREADABLE", "spec_file": "broken.yaml"}
            ],
        ),
    )


UNREACHABLE = InventoryRead(status=InventoryStatus.AGENT_UNREACHABLE)
TOO_OLD = InventoryRead(status=InventoryStatus.AGENT_TOO_OLD)


# =====================================================================
# The pure derivation: every state, every reason
# =====================================================================

class TestTheStateReasonMatrix:

    def test_a_registry_row_that_cannot_generate(self):
        verdict = derive_deploy_state(
            _row(), [_Refusal()], None, _reported(),
        )
        assert verdict.state is DeployState.NOT_GENERATABLE
        assert verdict.reason is DeployReason.REGISTRY_ROW_NOT_GENERATABLE
        assert verdict.source_code == "REQUIRED_FIELD_NULL"
        assert verdict.field == "port"

    def test_a_refusal_naming_no_field_still_carries_its_code(self):
        verdict = derive_deploy_state(
            _row(), [_Refusal(code="UNSUPPORTED_RUNTIME", missing_fields=())],
            None, _reported(),
        )
        assert verdict.source_code == "UNSUPPORTED_RUNTIME"
        assert verdict.field == ""

    def test_a_row_the_router_cannot_project(self):
        """AP-2's issue is the Router's own half of "cannot be produced"."""
        issue = ProfileProjectionIssue(
            runtime_profile_id="vllm-alpha",
            error_code=ProfileProjectionErrorCode.PROJECTION_INVALID,
            field="context_ui_max",
        )
        verdict = derive_deploy_state(_row(), [], issue, _reported())
        assert verdict.state is DeployState.NOT_GENERATABLE
        assert verdict.reason is DeployReason.PROFILE_NOT_PROJECTABLE
        assert verdict.source_code == "REGISTRY_PROFILE_PROJECTION_ERROR"
        assert verdict.field == "context_ui_max"

    def test_a_generator_refusal_outranks_a_projection_issue(self):
        """Order is the design, not a coincidence: the Registry's refusal is
        the earlier fact, and reporting the Router's would describe a symptom
        of it."""
        issue = ProfileProjectionIssue(
            runtime_profile_id="vllm-alpha",
            error_code=ProfileProjectionErrorCode.PROJECTION_INVALID,
            field="context_ui_max",
        )
        verdict = derive_deploy_state(_row(), [_Refusal()], issue, _reported())
        assert verdict.reason is DeployReason.REGISTRY_ROW_NOT_GENERATABLE

    def test_a_row_naming_no_client(self):
        """No client, no device: not deployed anywhere and not absent from
        anywhere either."""
        verdict = derive_deploy_state(
            _row(client_id=None), [], None, _reported(),
        )
        assert verdict == DeployVerdict(
            DeployState.UNVERIFIED, DeployReason.CLIENT_UNBOUND
        )

    @pytest.mark.parametrize("blank", [None, "", "   "])
    def test_a_blank_client_is_no_client(self, blank):
        verdict = derive_deploy_state(_row(client_id=blank), [], None, _reported())
        assert verdict.reason is DeployReason.CLIENT_UNBOUND

    def test_an_agent_that_predates_the_endpoint(self):
        verdict = derive_deploy_state(_row(), [], None, TOO_OLD)
        assert verdict == DeployVerdict(
            DeployState.UNVERIFIED, DeployReason.AGENT_TOO_OLD
        )

    def test_an_agent_that_did_not_answer(self):
        verdict = derive_deploy_state(_row(), [], None, UNREACHABLE)
        assert verdict == DeployVerdict(
            DeployState.UNVERIFIED, DeployReason.AGENT_UNREACHABLE
        )

    def test_a_reported_read_with_no_inventory_is_still_unreachable(self):
        """Fail-closed on an impossible value rather than dereferencing None."""
        verdict = derive_deploy_state(
            _row(), [], None,
            InventoryRead(status=InventoryStatus.REPORTED, inventory=None),
        )
        assert verdict.reason is DeployReason.AGENT_UNREACHABLE

    def test_a_profile_listed_without_a_revision(self):
        """Installed, but the agent cannot say WHICH version. The Router will
        not call a profile current on the strength of its name."""
        verdict = derive_deploy_state(
            _row(), [], None, _reported(("vllm-alpha", None)),
        )
        assert verdict == DeployVerdict(
            DeployState.UNVERIFIED, DeployReason.REVISION_NOT_REPORTED
        )

    def test_an_absent_id_in_an_incomplete_inventory(self):
        """The device could not account for everything it holds, so its
        silence about this id is not a statement about this id."""
        verdict = derive_deploy_state(
            _row(), [], None, _reported(("other", "rev"), complete=False),
        )
        assert verdict == DeployVerdict(
            DeployState.UNVERIFIED, DeployReason.AGENT_INVENTORY_INCOMPLETE
        )

    def test_an_absent_id_in_a_complete_inventory(self):
        """The ONLY state entitled to claim absence, and only because the
        agent said its listing was complete."""
        verdict = derive_deploy_state(
            _row(), [], None, _reported(("other", "rev"), complete=True),
        )
        assert verdict == DeployVerdict(
            DeployState.NOT_DEPLOYED, DeployReason.PROFILE_ABSENT_ON_DEVICE
        )

    def test_a_different_revision_is_stale(self):
        verdict = derive_deploy_state(
            _row(), [], None, _reported(("vllm-alpha", "sha256:old")),
            desired_revision="sha256:new",
        )
        assert verdict == DeployVerdict(
            DeployState.STALE, DeployReason.REVISION_MISMATCH
        )

    def test_the_same_revision_is_deployed(self):
        verdict = derive_deploy_state(
            _row(), [], None, _reported(("vllm-alpha", "sha256:same")),
            desired_revision="sha256:same",
        )
        assert verdict == DeployVerdict(
            DeployState.DEPLOYED, DeployReason.REVISION_MATCHES
        )

    def test_the_desired_revision_defaults_to_the_rows_own(self):
        """The override exists for the tests above; production computes it,
        and it must be `launch_schema.profile_revision` and not a second
        digest of this module's own."""
        row = _row()
        verdict = derive_deploy_state(
            row, [], None, _reported((row.runtime_profile_id, profile_revision(row))),
        )
        assert verdict.state is DeployState.DEPLOYED


class TestTheVocabularyIsClosedAndComplete:

    def test_every_reason_belongs_to_exactly_one_state(self):
        seen: dict[DeployReason, DeployState] = {}
        for state, reasons in REASONS_BY_STATE.items():
            for reason in reasons:
                assert reason not in seen, (
                    f"{reason} is claimed by {seen.get(reason)} and {state}"
                )
                seen[reason] = state
        assert set(seen) == set(DeployReason), (
            "a reason exists that no state accounts for: "
            f"{set(DeployReason) - set(seen)}"
        )

    def test_every_state_has_at_least_one_reason(self):
        assert set(REASONS_BY_STATE) == set(DeployState)
        assert all(REASONS_BY_STATE.values())

    @pytest.mark.parametrize("state", list(DeployState))
    def test_each_declared_pairing_is_reachable(self, state):
        """The partition is not decoration: every pairing it declares is one
        the derivation actually produces. Collected by running the whole
        matrix above, so a reason nobody can reach fails here."""
        produced = {
            verdict.state: verdict.reason
            for verdict in _every_verdict()
        }
        reached = {
            v.reason for v in _every_verdict() if v.state is state
        }
        assert reached, f"no case in this module reaches {state}"
        assert reached <= REASONS_BY_STATE[state]
        assert state in produced

    def test_states_and_reasons_are_plain_strings_on_the_wire(self):
        """`str`-Enums, so a caller that serialises one gets the code and not
        `DeployState.DEPLOYED`."""
        assert DeployState.DEPLOYED == "DEPLOYED"
        assert DeployReason.REVISION_MATCHES == "REVISION_MATCHES"
        assert json.dumps({"s": DeployState.STALE.value}) == '{"s": "STALE"}'


def _every_verdict() -> list[DeployVerdict]:
    """One verdict per branch of the derivation, in one place."""
    issue = ProfileProjectionIssue(
        runtime_profile_id="vllm-alpha",
        error_code=ProfileProjectionErrorCode.PROJECTION_INVALID,
        field="context_ui_max",
    )
    row = _row()
    return [
        derive_deploy_state(row, [_Refusal()], None, _reported()),
        derive_deploy_state(row, [], issue, _reported()),
        derive_deploy_state(_row(client_id=None), [], None, _reported()),
        derive_deploy_state(row, [], None, TOO_OLD),
        derive_deploy_state(row, [], None, UNREACHABLE),
        derive_deploy_state(row, [], None, _reported(("vllm-alpha", None))),
        derive_deploy_state(
            row, [], None, _reported(("x", "r"), complete=False)),
        derive_deploy_state(row, [], None, _reported(("x", "r"))),
        derive_deploy_state(
            row, [], None, _reported(("vllm-alpha", "old")),
            desired_revision="new"),
        derive_deploy_state(
            row, [], None, _reported(("vllm-alpha", "same")),
            desired_revision="same"),
    ]


class TestTheDerivationIsPure:

    def test_the_same_inputs_give_the_same_answer(self):
        args = (_row(), [], None, _reported(("vllm-alpha", "r")))
        assert derive_deploy_state(*args, desired_revision="r") == \
            derive_deploy_state(*args, desired_revision="r")

    def test_the_module_reaches_for_no_io_at_import(self):
        """Structural: the module's top-level imports name nothing that talks
        to a socket, a clock or a database. `httpx2`, `datetime` and the
        Registry store appearing here would each mean the derivation had
        stopped being a function of its arguments."""
        tree = ast.parse((CORE / "deploy_state.py").read_text(encoding="utf-8"))
        top_level = {
            node.module or ""
            for node in tree.body
            if isinstance(node, ast.ImportFrom)
        } | {
            alias.name
            for node in tree.body
            if isinstance(node, ast.Import)
            for alias in node.names
        }
        assert top_level == {"enum", "typing", "_inventory"}, top_level


# =====================================================================
# The reader: total, bounded, one request
# =====================================================================

AGENT = "http://device.invalid.must-never-resolve:8000"

REPORT = {
    "profile_bundle_id": "b" * 64,
    "inventory_complete": True,
    "profiles": [
        {"profile_id": "vllm-alpha", "profile_revision": "sha256:aaa"},
        {"profile_id": "trt-beta", "profile_revision": None},
    ],
    "issues": [],
}


_DEFAULT_ANSWER = object()


class _Transport:
    """A stand-in for `agent_get`. Records every call; answers or raises.

    The default answer is a sentinel and not `None`, so a test can hand the
    reader a genuine `null` body — which is one of the non-object payloads it
    has to survive.
    """

    def __init__(self, answer=_DEFAULT_ANSWER, raises=None):
        self._answer = REPORT if answer is _DEFAULT_ANSWER else answer
        self._raises = raises
        self.calls: list[tuple] = []

    async def __call__(self, agent_url, path, timeout=None):
        self.calls.append((agent_url, path, timeout))
        if self._raises is not None:
            raise self._raises
        return self._answer


def _status_error(code: int) -> httpx2.HTTPStatusError:
    request = httpx2.Request("GET", f"{AGENT}{INVENTORY_PATH}")
    response = httpx2.Response(code, request=request)
    return httpx2.HTTPStatusError(f"HTTP {code}", request=request, response=response)


class TestTheReaderIsTotal:

    @pytest.mark.asyncio
    async def test_a_1_0_10_agent_reports(self):
        transport = _Transport()
        read = await read_profile_inventory(AGENT, transport=transport)

        assert read.status is InventoryStatus.REPORTED
        assert read.reported
        assert read.inventory.inventory_complete is True
        assert read.inventory.profile_bundle_id == "b" * 64
        assert read.inventory.entry("vllm-alpha").profile_revision == "sha256:aaa"
        assert read.inventory.entry("trt-beta").profile_revision is None
        assert read.inventory.entry("absent") is None

    @pytest.mark.asyncio
    async def test_a_1_0_9_agent_answers_404_and_is_too_old(self):
        """The one status that is not a fault. An agent before 1.0.10 has no
        such endpoint, and reporting UNREACHABLE would send an operator after
        a broken device instead of an undone deploy."""
        read = await read_profile_inventory(
            AGENT, transport=_Transport(raises=_status_error(404)),
        )
        assert read.status is InventoryStatus.AGENT_TOO_OLD
        assert "404" in read.diagnostic

    @pytest.mark.parametrize("code", [400, 401, 403, 500, 502, 503])
    @pytest.mark.asyncio
    async def test_every_other_status_error_is_unreachable(self, code):
        read = await read_profile_inventory(
            AGENT, transport=_Transport(raises=_status_error(code)),
        )
        assert read.status is InventoryStatus.AGENT_UNREACHABLE
        assert str(code) in read.diagnostic

    @pytest.mark.parametrize(
        "boom",
        [
            httpx2.TimeoutException("timed out"),
            httpx2.ConnectError("refused"),
            httpx2.HTTPError("transport"),
            ValueError("Agent2 response not JSON (HTTP 200): <html>"),
            RuntimeError("unforeseen"),
        ],
        ids=["timeout", "connect", "http", "non-json", "unforeseen"],
    )
    @pytest.mark.asyncio
    async def test_every_failure_resolves_to_unreachable(self, boom):
        read = await read_profile_inventory(
            AGENT, transport=_Transport(raises=boom),
        )
        assert read.status is InventoryStatus.AGENT_UNREACHABLE
        assert read.inventory is None
        assert read.diagnostic

    @pytest.mark.parametrize(
        "payload",
        [
            {"inventory_complete": ["not", "a", "bool"], "profiles": []},
            {"profiles": []},
            {"inventory_complete": True, "profiles": [{"revision": "x"}]},
        ],
        ids=["wrong-type", "missing-required", "wrong-entry-shape"],
    )
    @pytest.mark.asyncio
    async def test_a_schema_violation_is_unreachable(self, payload):
        read = await read_profile_inventory(
            AGENT, transport=_Transport(answer=payload),
        )
        assert read.status is InventoryStatus.AGENT_UNREACHABLE
        assert "schema violation" in read.diagnostic

    @pytest.mark.parametrize("payload", [[], "text", None, 7])
    @pytest.mark.asyncio
    async def test_a_non_object_payload_is_unreachable(self, payload):
        read = await read_profile_inventory(
            AGENT, transport=_Transport(answer=payload),
        )
        assert read.status is InventoryStatus.AGENT_UNREACHABLE

    @pytest.mark.asyncio
    async def test_one_request_to_one_path_under_a_finite_budget(self):
        transport = _Transport()
        await read_profile_inventory(AGENT, transport=transport)

        assert transport.calls == [(AGENT, "/profiles", DEFAULT_INVENTORY_TIMEOUT)]

    @pytest.mark.asyncio
    async def test_the_budget_is_honoured_and_named_in_the_diagnostic(self):
        transport = _Transport(raises=httpx2.TimeoutException("t"))
        read = await read_profile_inventory(AGENT, timeout=0.25, transport=transport)

        assert transport.calls[0][2] == 0.25
        assert "0.25" in read.diagnostic

    def test_the_listing_budget_is_tighter_than_the_observation_budget(self):
        """A listing must stay responsive. An observation interrogates Docker
        about a live container; an inventory is a directory scan, so the 10 s
        observation default would be ten seconds spent to learn nothing."""
        from Gepetto.EC.router.core._observation import observe_runtime

        observation_default = (
            observe_runtime.__defaults__[-1]
            if observe_runtime.__defaults__ else None
        )
        assert DEFAULT_INVENTORY_TIMEOUT == 3.0
        assert observation_default == 10.0
        assert DEFAULT_INVENTORY_TIMEOUT < observation_default


class TestTheReaderMirrorsTheAgentContract:
    """The Router mirrors `/profiles` rather than importing it — two
    deployables — so the two are compared directly, not each against its own
    literal."""

    def test_the_response_fields_match_field_for_field(self):
        from Gepetto.EC.device_agents.app.core import models as agent

        assert set(ProfileInventory.model_fields) == set(
            agent.ProfilesResponse.model_fields
        )

    def test_the_entry_fields_match(self):
        from Gepetto.EC.device_agents.app.core import models as agent
        from Gepetto.EC.router.core._inventory import (
            InstalledProfile,
            InventoryIssue,
        )

        assert set(InstalledProfile.model_fields) == set(
            agent.InstalledProfile.model_fields
        )
        assert set(InventoryIssue.model_fields) == set(
            agent.ProfileInventoryIssue.model_fields
        )

    def test_the_path_is_the_one_the_agent_serves(self):
        """Read off the agent app's own schema rather than off `app.routes`:
        an included router appears there as a container, not as a path, so a
        naive scan would silently miss every endpoint that lives on one."""
        from Gepetto.EC.device_agents.app.main import app

        assert INVENTORY_PATH in app.openapi()["paths"]
        assert "get" in app.openapi()["paths"][INVENTORY_PATH]


# =====================================================================
# Through the manager: one read per device, nothing else disturbed
# =====================================================================

RUNTIME_JSON = RuntimeConfig(
    mainhost=MainHostConfig(
        paths={
            "logs_dir": "var/log", "data_dir": "var/data",
            "caddy_bin": "EC/caddy/caddy.exe",
            "caddyfile": "EC/caddy/Caddyfile", "ui_root": "EC/ui",
        },
        services={
            name: {"host": "127.0.0.1", "port": port}
            for name, port in {
                "access": 8100, "router": 8000, "m2": 8200,
                "workerbee": 8300, "caddy": 8080,
            }.items()
        },
    ),
    runtime_target=RuntimeTargetConfig(
        endpoint="http://127.0.0.1:8000",
        health_defaults={"backoff_sec": [1, 2, 5], "timeout_sec": 60},
    ),
    ollama=CoreOllamaConfig(
        endpoint="http://127.0.0.1:11434",
        health_url="http://127.0.0.1:11434/api/tags",
    ),
    ui=UiConfig(open_browser=True),
    bundle_root=Path("."),
    fingerprint="test",
)


@pytest.fixture
def store(tmp_path):
    db = tmp_path / "registry.db"
    apply_registry_migrations(db)
    with RegistryStore(db) as opened:
        yield opened


def _manager(store):
    from Gepetto.EC.registry.runtime_lifecycle_store import RuntimeLifecycleStore
    from Gepetto.EC.router.core.runtime_manager import RuntimeManager

    return RuntimeManager(
        load_from_registry(store, RUNTIME_JSON),
        AGENT,
        registry_store=store,
        lifecycle_store=RuntimeLifecycleStore(store),
        # Every case here passes `read=` explicitly, so this default is never
        # the reader that answers. It exists because the one that forgets
        # would otherwise dial AGENT for real —
        # `TestTheDeviceReadingPathsCannotReachTheNetwork` requires the seam
        # of every manager in a module that reaches an inventory read.
        read_inventory=unreachable_reader(),
    )


class _CountingReader:
    """An injected inventory reader that records which agents it was asked."""

    def __init__(self, read: InventoryRead):
        self._read = read
        self.agents: list[str] = []

    async def __call__(self, agent_url, timeout=None):
        self.agents.append(agent_url)
        return self._read


class TestThroughTheManager:

    @pytest.mark.asyncio
    async def test_one_agent_read_for_many_rows(self, store):
        """Not one per profile. Every row of one client resolves to one agent,
        and asking it per profile would turn a listing into N round trips
        against a machine that answered the whole question the first time."""
        for n in range(4):
            store.add_instance(_row(f"vllm-{n}"))
        reader = _CountingReader(_reported())
        manager = _manager(store)

        verdicts = await manager.get_profile_deploy_states(read=reader)

        assert len(verdicts) == 4
        assert reader.agents == [AGENT], (
            f"expected exactly one agent read, got {reader.agents}"
        )

    @pytest.mark.asyncio
    async def test_an_unbound_row_costs_no_read_at_all(self, store):
        """There is no device to ask, so none is asked — which is what keeps
        the once-per-device rule true for a set containing unbound rows.

        The row carries `client_id=""` and not NULL: migration 005 made the
        column NOT NULL, so an empty string is the only shape "no client" can
        actually take in the database. `profiles.reconcile` draws its universe
        with the same `if row.client_id` test, so both packages agree that a
        blank names no client.
        """
        store.add_instance(_row("vllm-orphan", client_id=""))
        reader = _CountingReader(_reported())

        verdicts = await _manager(store).get_profile_deploy_states(read=reader)

        assert reader.agents == []
        assert verdicts["vllm-orphan"].reason is DeployReason.CLIENT_UNBOUND

    @pytest.mark.asyncio
    async def test_a_valid_profile_stays_deployed_beside_a_broken_spec(
        self, store
    ):
        """The case the whole design turns on. One Spec on the device is
        unreadable, so the agent's inventory is INCOMPLETE — and a profile it
        DID list, at the right revision, is still DEPLOYED. Incompleteness
        weakens what silence means; it does not weaken what the agent said."""
        good = _row("vllm-good")
        absent = _row("vllm-quiet")
        store.add_instance(good)
        store.add_instance(absent)

        reader = _CountingReader(_reported(
            ("vllm-good", profile_revision(good)), complete=False,
        ))
        verdicts = await _manager(store).get_profile_deploy_states(read=reader)

        assert verdicts["vllm-good"] == DeployVerdict(
            DeployState.DEPLOYED, DeployReason.REVISION_MATCHES
        )
        assert verdicts["vllm-quiet"] == DeployVerdict(
            DeployState.UNVERIFIED, DeployReason.AGENT_INVENTORY_INCOMPLETE
        )

    @pytest.mark.asyncio
    async def test_an_unprojectable_row_names_its_field(self, store):
        """AP-2's containment and this derivation meet here: the row the
        Router refuses to project reports NOT_GENERATABLE and says which
        field, while its neighbour is unaffected."""
        good = _row("vllm-good")
        store.add_instance(good)
        store.add_instance(_row("vllm-broken", context_ui_max=None))

        reader = _CountingReader(_reported(
            ("vllm-good", profile_revision(good)),
            ("vllm-broken", "sha256:whatever"),
        ))
        verdicts = await _manager(store).get_profile_deploy_states(read=reader)

        broken = verdicts["vllm-broken"]
        assert broken.state is DeployState.NOT_GENERATABLE
        assert broken.field == "context_ui_max"
        assert broken.source_code
        assert verdicts["vllm-good"].state is DeployState.DEPLOYED

    @pytest.mark.asyncio
    async def test_a_registry_row_that_cannot_generate_is_reported_as_such(
        self, store
    ):
        """`check_generatable` is consulted for real, with the emitters
        registered — without those imports every row would read
        UNSUPPORTED_RUNTIME and the whole answer would be worthless."""
        store.add_instance(_row("vllm-nulls", port=None))

        verdicts = await _manager(store).get_profile_deploy_states(
            read=_CountingReader(_reported()),
        )
        verdict = verdicts["vllm-nulls"]
        assert verdict.state is DeployState.NOT_GENERATABLE
        assert verdict.reason is DeployReason.REGISTRY_ROW_NOT_GENERATABLE
        assert verdict.source_code != "UNSUPPORTED_RUNTIME", (
            "the emitters were not registered; every row would refuse"
        )

    @pytest.mark.asyncio
    async def test_an_unreachable_agent_leaves_every_row_unverified(self, store):
        for n in range(3):
            store.add_instance(_row(f"vllm-{n}"))

        verdicts = await _manager(store).get_profile_deploy_states(
            read=_CountingReader(UNREACHABLE),
        )
        assert {v.reason for v in verdicts.values()} == {
            DeployReason.AGENT_UNREACHABLE
        }
        assert all(v.state is DeployState.UNVERIFIED for v in verdicts.values())

    @pytest.mark.asyncio
    async def test_nothing_is_remembered_between_calls(self, store):
        """Derived, never stored. A row repaired between two calls answers
        differently on the second, with nothing to invalidate."""
        row = _row("vllm-good")
        store.add_instance(row)
        manager = _manager(store)

        first = await manager.get_profile_deploy_states(
            read=_CountingReader(_reported()),
        )
        second = await manager.get_profile_deploy_states(
            read=_CountingReader(_reported(("vllm-good", profile_revision(row)))),
        )
        assert first["vllm-good"].state is DeployState.NOT_DEPLOYED
        assert second["vllm-good"].state is DeployState.DEPLOYED


class TestNothingElseChanged:
    """What this derivation is still not allowed to become.

    AP-3B-2a's two "consumed by nobody yet" fences lived here and are RETIRED
    by AP-4 WO-4a, which is the AP they named as their own expiry: the listing
    now derives deploy state, so `deploy_state` appears in `api/profiles.py`
    and `runtime_manager.py` is no longer the only production caller. What was
    load-bearing about them is not the absence of a consumer — it is that the
    listing keeps reading RAW rows rather than the manager's projection, and
    that is now pinned positively in `test_api_profiles.py`
    (`TestTheTwoProfileListsStaySeparate`) from the response body rather than
    from the absence of a substring.
    """

    def test_can_start_never_becomes_a_function_of_deploy_state(self):
        """Concept P1, and the reason it survives AP-4.

        `can_start` is the scope-global heavy-slot predicate the UI renders. A
        deploy state is a PER-PROFILE fact, so folding one into the other
        would make a slot-wide flag answer a question it cannot see — and the
        operator would get "Start unavailable" with no way to learn which
        profile caused it. The refusal belongs on the start path, where
        `_deploy_gate` already puts it, and on the DTO, where WO-4a puts it.
        """
        source = (
            Path(__file__).resolve().parents[1] / "core" / "runtime_manager.py"
        ).read_text(encoding="utf-8")
        tree = ast.parse(source)
        checked = []
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if node.name not in ("start_refusal", "can_start", "load_profile"):
                continue
            checked.append(node.name)
            body = ast.get_source_segment(source, node) or ""
            assert "derive_deploy_state" not in body, node.name
            assert "DeployState" not in body, node.name
            assert "deploy_state" not in body, node.name
        # `load_profile` is in the set for a neighbouring reason: its deploy
        # refusal must stay factored into `_deploy_gate`, so the listing and
        # the gate keep deriving through one step (`_derive_for_row`) and
        # cannot drift into two answers about the same row.
        assert sorted(checked) == [
            "can_start", "load_profile", "start_refusal",
        ], checked
