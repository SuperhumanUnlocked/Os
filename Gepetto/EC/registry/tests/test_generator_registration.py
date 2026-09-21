# ---
# Header_Standard: "V1.4"
# Title: "Generator Emitter Registration Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.Tests"
# FilePath: "Gepetto/EC/registry/tests/test_generator_registration.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   BL-152 AP-4 (F152-09): the generator PACKAGE owns emitter registration, so
#   one import of it is complete on its own, no consumer names a concrete
#   emitter, and the six tracked profiles emit byte-identical artefacts.
# DocID: "reg-generator-registration-001"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pytest"
# ---

"""Who is responsible for a registered emitter.

Registration happens as an import side effect of an emitter module. Until
BL-152 AP-4 every consumer performed that import itself, which made the answer
to "would this row generate?" a function of what the CALLER remembered to
import — and made the Router name `vllm` and `tensorrt` in its own source for a
question it asks precisely so it does not have to know.

The package owns it now. These tests hold the three halves of that: the import
is complete on its own (proved in a FRESH interpreter, because an import
performed by an earlier test would mask exactly the defect this is about), the
package's explicit list covers every emitter module it ships, and no consumer
outside the Registry names a concrete emitter.

Nothing here writes: `generate_client_release` runs `dry_run=True`.
"""

from __future__ import annotations

import ast
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from Gepetto.EC.registry.generator import check_generatable, generate_client_release
from Gepetto.EC.registry.launch_schema import profile_revision
from Gepetto.EC.registry.models import RuntimeInstance

TESTS = Path(__file__).resolve().parent
REGISTRY = TESTS.parent
GENERATOR = REGISTRY / "generator"
ROOT = REGISTRY.parents[2]
PACKAGE = "Gepetto.EC.registry.generator"


# =====================================================================
# The package owns registration
# =====================================================================

def _emitter_modules() -> set[str]:
    """Package modules that register an emitter at import time.

    Found by looking for a module-level `register_emitter(...)` statement
    rather than by a name convention, so a third emitter enrols itself in this
    scan by doing the one thing that makes it an emitter.
    """
    found = set()
    for path in sorted(GENERATOR.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if (
                isinstance(node, ast.Expr)
                and isinstance(node.value, ast.Call)
                and isinstance(node.value.func, ast.Name)
                and node.value.func.id == "register_emitter"
            ):
                found.add(path.stem)
    return found


def _modules_imported_by_init() -> set[str]:
    """Submodules `generator/__init__.py` imports, by any spelling."""
    tree = ast.parse((GENERATOR / "__init__.py").read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == PACKAGE:
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith(PACKAGE + "."):
                    imported.add(alias.name[len(PACKAGE) + 1:].split(".")[0])
    return imported


class TestThePackageOwnsRegistration:

    def test_a_consumer_importing_only_the_package_sees_every_emitter(self):
        """MUST 2. A FRESH interpreter, because that is the only place the
        claim means anything: inside this session a dozen earlier imports have
        already populated the table, so an in-process check would pass over a
        package that registers nothing at all.

        The consumer below is written the way a consumer now may be written —
        one import of the package, no emitter named — and it must still see
        every emitter the package ships.
        """
        consumer = (
            "import json, sys\n"
            "from Gepetto.EC.registry.generator import check_generatable\n"
            "from Gepetto.EC.registry.generator.core import _EMITTERS\n"
            "sys.stdout.write(json.dumps(sorted(_EMITTERS)))\n"
        )
        completed = subprocess.run(
            [sys.executable, "-c", consumer],
            cwd=ROOT, capture_output=True, text=True, timeout=120,
        )
        assert completed.returncode == 0, completed.stderr
        registered = set(json.loads(completed.stdout))

        assert registered == _emitter_modules(), (
            "a fresh consumer of the package did not see every emitter module "
            f"it ships: registered={sorted(registered)} "
            f"shipped={sorted(_emitter_modules())}"
        )
        # Non-vacuity: the scan must actually have found the two that exist.
        assert registered >= {"tensorrt", "vllm"}, sorted(registered)

    def test_the_package_init_imports_every_emitter_module(self):
        """Explicit, never discovered — `core.register_emitter` says why: a
        family without an emitter must refuse loudly, not be silently skipped
        by a scan that found no plugin. The price of an explicit list is that
        it can be forgotten, and this is what makes forgetting fail here
        rather than as an `UNSUPPORTED_RUNTIME` on a perfectly good row."""
        missing = _emitter_modules() - _modules_imported_by_init()
        assert missing == set(), (
            f"emitter modules the package does not import: {sorted(missing)}. "
            "Add them to generator/__init__.py; a consumer must never have to."
        )

    def test_the_scanner_would_notice_a_new_emitter_module(self):
        """Non-vacuity of the scan itself, on both halves."""
        assert _emitter_modules() == {"tensorrt", "vllm"}, _emitter_modules()
        assert {"tensorrt", "vllm"} <= _modules_imported_by_init()

        # A module that registers at import time is detected; one that only
        # defines the call inside a function is not a registration site.
        registering = ast.parse("register_emitter(X())")
        deferred = ast.parse("def f():\n    register_emitter(X())\n")
        detect = lambda tree: any(  # noqa: E731
            isinstance(n, ast.Expr) and isinstance(n.value, ast.Call)
            and isinstance(n.value.func, ast.Name)
            and n.value.func.id == "register_emitter"
            for n in tree.body
        )
        assert detect(registering)
        assert not detect(deferred)

    def test_no_consumer_outside_the_registry_names_a_concrete_emitter(self):
        """The F152-09 boundary, held positively.

        PL declined to certify `Router ← generator/{core,vllm,tensorrt}.py`:
        the Router must not know which runtime families exist (CI-4/CI-9), and
        a third emitter would have read `UNSUPPORTED_RUNTIME` on every row
        wherever someone forgot the import. Production code outside
        `Gepetto/EC/registry/` may import the PACKAGE and nothing narrower.

        Scoped to production: a test may import an emitter class to assert
        something about that emitter, which is what a test of it is for.
        """
        offenders = []
        for path in sorted(ROOT.glob("Gepetto/**/*.py")):
            relative = path.relative_to(ROOT).as_posix()
            if relative.startswith("Gepetto/EC/registry/"):
                continue
            if "/tests/" in relative or Path(relative).name.startswith("test_"):
                continue
            source = path.read_text(encoding="utf-8")
            for emitter in sorted(_emitter_modules()):
                if f"{PACKAGE}.{emitter}" in source:
                    offenders.append(f"{relative} -> {emitter}")

        assert offenders == [], (
            f"production modules naming a concrete emitter: {offenders}. "
            "Import `check_generatable` / `generate_client_release` from the "
            "package; registration is the package's responsibility."
        )


# =====================================================================
# The six tracked profiles are byte-identical
# =====================================================================

#: The launch columns the tracked export omits because they are HOST facts,
#: not profile facts: which container the MainHost runs the profile in, which
#: port it binds, and — since F152-14 — the two lifecycle-script columns,
#: which are derived from the container name and which a row must state
#: correctly to be generatable at all. Supplied here, deterministically, so
#: the six REAL rows can be emitted; every other value below comes from the
#: tracked baseline verbatim.
#:
#: These four are inside `GENERATOR_RELEVANT_PROFILE_FIELDS`, so the digests
#: pinned below are digests of THIS reconstruction, not of the productive
#: release: the real rows carry their own container names (`vllm_qwen32b`,
#: not `vllm_qwen32b_fp4`). What the pins hold is that emitting the six does
#: not move unless an emitter does. The productive release itself is proven
#: unchanged against a copy of the production Registry, outside the suite.
def _host_facts(profile_id: str, index: int) -> dict:
    container = profile_id.replace("-", "_")
    family = "vllm" if profile_id.startswith("vllm") else "trt"
    return {
        "container_name": container,
        "port": 8001 + index,
        "start_script": f"{container}_start.sh",
        "stop_script": f"{family}_stop.sh",
    }


#: `registered_at` / `last_updated` are NOT NULL on the model and absent from
#: the export. They are lifecycle stamps: no emitter reads them, and
#: `profile_revision` is unchanged by them (pinned by the digests below, which
#: would move if that were untrue).
_STAMPS = {
    "last_updated": "2026-01-01T00:00:00Z",
    "registered_at": "2026-01-01T00:00:00Z",
}


def _tracked_rows() -> list[dict]:
    seed = json.loads(
        (REGISTRY / "seeds" / "registry_baseline.json").read_text(encoding="utf-8")
    )
    rows = seed["tables"]["runtime_instances"]["rows"]
    return sorted(rows, key=lambda row: row["runtime_profile_id"])


#: `profile_revision` of each tracked row EXACTLY as exported — the identity
#: `derive_deploy_state` compares a device's report against (BL-152 D3). A
#: change here means every deployed profile reads STALE.
TRACKED_REVISIONS = {
    "trt-gptoss120b": "b925b4f3adb6897fc284212a283d6f5da4d155976c53117fa4566fac2a680557",
    "trt-qwen30b-moe-fp4": "a47c945870dab22b9e8c25e74616a5c8481834d71255a0904c71d150c2e948b4",
    "vllm-gptoss120b": "17790da630f4999196d31428bcdacd0f18625f41f4f4f082ea95cef47fc541ed",
    "vllm-llama70b-fp4": "6debda139f20350e9a4c2287ca7b34c82de1ddca9a46a93144f2046afd1abecf",
    "vllm-nemotron-nano30b": "fd944f2afbae82198db59c59f1287647f138a1206c6b0fb21928f1546842baad",
    "vllm-qwen32b-fp4": "a855cfbe7299d60e14c746111b8aed1fb56ac195fad9968fb341269e87445ef3",
}

#: sha256 of every artefact the six rows emit, once the two host facts above
#: are supplied. Sixteen files: one Spec plus one start script per profile,
#: one stop script per family, and the TensorRT llmargs sidecars.
TRACKED_ARTEFACTS = {
    "trt-gptoss120b.yaml": "8f522de9333c6508efca3fbb5df857b1c8844ea091bb3828c7e22e22d433e60f",
    "trt-qwen30b-moe-fp4.yaml": "b7323ef11ed3de176a7ff26db035f17e9dfcecdb8bc363e23eec9cb5fd503422",
    "trt_gptoss120b.llmargs.yaml": "e36ac60918d4d94273302b519e27df8942e5f6d67751ff34b77fc9f3970faaaa",
    "trt_gptoss120b_start.sh": "f3ada0a52b74628a2822e1d2302aeb2afe08eaf06baadadbc9a801125e7c0bf1",
    "trt_qwen30b_moe_fp4.llmargs.yaml": "de32be6e8d7c6d90906a254b8bb9c7c92642dd6a73a155e581070a9485173939",
    "trt_qwen30b_moe_fp4_start.sh": "6a176a3ea63c4389d049b5e8f4308a1858cd2a81b9e9bdf5b1198ee3602d88a0",
    "trt_stop.sh": "16a4fc51194cb242a7f51bf4079e54f74dd4fa6754fa412a028449048b99c228",
    "vllm-gptoss120b.yaml": "b93ecaf4d01082b61b968f127fe7673a054174acc22ead3380eda99e622997d9",
    "vllm-llama70b-fp4.yaml": "df779327627a6fdd7389b36283a2267830b37f4c3d6fc058c4ea865e12720312",
    "vllm-nemotron-nano30b.yaml": "e1ecce9f937df8754fd792f2b2650e60a16c582d70b8abf42830ef23162af34b",
    "vllm-qwen32b-fp4.yaml": "d548053571c4ec4627d572567c7e262aa923a921d9a1bba42d162c7ec82a367c",
    "vllm_gptoss120b_start.sh": "d1d38df3f55ff372300092fa29400e6a9414a7f3679ff1c07e12e0ca26de8bda",
    "vllm_llama70b_fp4_start.sh": "6ee791ab088afa6b5607d6dd448ccc0680280399086bb5025dc5564ec4793a69",
    "vllm_nemotron_nano30b_start.sh": "b688011af89d720a6884759f8769ba7be2dfe36a7e5852b013a9050ecc66206e",
    "vllm_qwen32b_fp4_start.sh": "0a1b1773860fbe88de8c172b46f7dd9254dec4ca481fc410de74fdebe3df179d",
    "vllm_stop.sh": "b2ee2b116e14f95c9dcbe3c6e8e744a590bc92eff90fce7c18d9775c30b60763",
}

#: The bundle identity the sixteen artefacts add up to.
TRACKED_BUNDLE_ID = (
    "4cd8b5cb0d13651b0c8328ae7565caab1aa0adf2f73180c530727c5b42b6ce55"
)


class TestTheSixTrackedProfilesAreUnchanged:
    """Moving WHERE an emitter is registered must not move WHAT it emits.

    These are the six real profiles of `internal_2`, read from the tracked
    Registry export rather than from a fixture invented for the occasion, so
    the digests below are a statement about the release the Spark actually
    receives.
    """

    def test_the_baseline_still_carries_exactly_six(self):
        rows = _tracked_rows()
        assert [row["runtime_profile_id"] for row in rows] == sorted(
            TRACKED_REVISIONS
        )
        assert {row["runtime"] for row in rows} == {"vllm", "tensorrt"}

    @pytest.mark.parametrize("profile_id", sorted(TRACKED_REVISIONS))
    def test_profile_revision_is_unchanged(self, profile_id):
        row = next(
            r for r in _tracked_rows() if r["runtime_profile_id"] == profile_id
        )
        instance = RuntimeInstance(**{**_STAMPS, **row})
        assert profile_revision(instance) == TRACKED_REVISIONS[profile_id]

    def test_every_tracked_row_generates(self):
        """The rows are complete apart from the two host facts; a refusal here
        would mean the emitter's required set moved, not that the export did."""
        for index, row in enumerate(_tracked_rows()):
            instance = RuntimeInstance(**{
                **_STAMPS, **row,
                **_host_facts(row["runtime_profile_id"], index),
            })
            assert check_generatable(instance) == [], instance.runtime_profile_id

    def test_generated_bytes_are_unchanged(self, tmp_path):
        instances = [
            RuntimeInstance(**{
                **_STAMPS, **row,
                **_host_facts(row["runtime_profile_id"], index),
            })
            for index, row in enumerate(_tracked_rows())
        ]
        result = generate_client_release(instances, tmp_path, dry_run=True)

        assert result.refusals == []
        produced = {
            f.path: hashlib.sha256(f.content.encode("utf-8")).hexdigest()
            for f in result.files
        }
        assert produced == TRACKED_ARTEFACTS
        assert result.profile_bundle_id == TRACKED_BUNDLE_ID
        # dry_run writes nothing, and this WO must not have made it write.
        assert list(tmp_path.iterdir()) == []
