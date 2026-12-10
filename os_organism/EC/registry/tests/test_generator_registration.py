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

from os_organism.EC.registry.generator import check_generatable, generate_client_release
from os_organism.EC.registry.launch_schema import profile_revision
from os_organism.EC.registry.models import RuntimeInstance

TESTS = Path(__file__).resolve().parent
REGISTRY = TESTS.parent
GENERATOR = REGISTRY / "generator"
ROOT = REGISTRY.parents[2]
PACKAGE = "os_organism.EC.registry.generator"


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
            "from os_organism.EC.registry.generator import check_generatable\n"
            "from os_organism.EC.registry.generator.core import _EMITTERS\n"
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
        `os_organism/EC/registry/` may import the PACKAGE and nothing narrower.

        Scoped to production: a test may import an emitter class to assert
        something about that emitter, which is what a test of it is for.
        """
        offenders = []
        emitters = sorted(_emitter_modules())
        for path in sorted(ROOT.glob("os_organism/**/*.py")):
            relative = path.relative_to(ROOT).as_posix()
            if relative.startswith("os_organism/EC/registry/"):
                continue
            if "/tests/" in relative or Path(relative).name.startswith("test_"):
                continue
            source = path.read_text(encoding="utf-8")
            for emitter in emitters:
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
#: release: the real rows carry their own container names (`vllm_llama70b`,
#: not `vllm_llama70b_fp4`). What the pins hold is that emitting the six does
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
#: `derive_deploy_state` compares a device's report against. A
#: change here means every deployed profile reads STALE.
TRACKED_REVISIONS = {
    "trt-gptoss120b": "b925b4f3adb6897fc284212a283d6f5da4d155976c53117fa4566fac2a680557",
    "trt-qwen30b-moe-fp4": "a47c945870dab22b9e8c25e74616a5c8481834d71255a0904c71d150c2e948b4",
    "vllm-gptoss120b": "2c50970cfc1e4cadc42ce34e46e3c65a03dd1ed698c8653e9c4887658eb07f02",
    "vllm-llama70b-fp4": "6debda139f20350e9a4c2287ca7b34c82de1ddca9a46a93144f2046afd1abecf",
    "vllm-nemotron-nano30b": "fd944f2afbae82198db59c59f1287647f138a1206c6b0fb21928f1546842baad",
    "vllm-qwen38-27b-nvfp4-nvidia": "6000efcfc786cb971bbf78d26200ef4ab0c52d7b7cc4c85b73b67ff4567ce20c",
}

#: sha256 of every artefact the six rows emit, once the two host facts above
#: are supplied. Sixteen files: one Spec plus one start script per profile,
#: one stop script per family, and the TensorRT llmargs sidecars. The banner
#: module name, the secrets path and the TensorRT in-container mount are part
#: of these bytes, so renaming any of them re-pins the bundle (BL-205 O-C6).
TRACKED_ARTEFACTS = {
    "trt-gptoss120b.yaml": "2c9c6867ec731f30fd1017ffa6ba6e8633612ca84f6d30935a94cbb994675170",
    "trt-qwen30b-moe-fp4.yaml": "1b87d055ec929c940322ffe5b532a3bc43ecb7325d056d028077db3c11e677ba",
    "trt_gptoss120b.llmargs.yaml": "c793a91abebc42e825b362ba7b1fd808dc7ae8135d08e0b3205df02f5e62361b",
    "trt_gptoss120b_start.sh": "fb331568b627c7faaaa6414b00596d1734b14ebf3ea0546c380e4ae5bf71bda5",
    "trt_qwen30b_moe_fp4.llmargs.yaml": "b64d933f98478b87b9353ed2d08974fdabcf1761972dc43cb8ac620d1c523930",
    "trt_qwen30b_moe_fp4_start.sh": "b1f2f2136308548015c208d38271e7bb471b93c2a248ac89ca68b5cb310fc236",
    "trt_stop.sh": "e49a7ef264039bc229716b2f6313f2763dd97c96bd6c00bbe48215f0580e3177",
    "vllm-gptoss120b.yaml": "73dec44a227c037a6e47aec362e2aaf89993cf9b3d89c852dea7fbfde7ed276b",
    "vllm-llama70b-fp4.yaml": "df779327627a6fdd7389b36283a2267830b37f4c3d6fc058c4ea865e12720312",
    "vllm-nemotron-nano30b.yaml": "e1ecce9f937df8754fd792f2b2650e60a16c582d70b8abf42830ef23162af34b",
    "vllm-qwen38-27b-nvfp4-nvidia.yaml": "a715a003112195cb59f4ba937538e3720b138e2365787e532471788bd6a160f0",
    "vllm_gptoss120b_start.sh": "ad715c292837adf06e9583e5e4638f5ae1939c5ef88180bee4cccfc83a695f47",
    "vllm_llama70b_fp4_start.sh": "d83e376cd13f3865069ab39dec70681a3053027c85557cdc19d7e21c4e7cf6d7",
    "vllm_nemotron_nano30b_start.sh": "e91dcf63892a29597ed46ac03a1fa1326f6975624cfd21fa32a854bfd5dcd2d9",
    "vllm_qwen38_27b_nvfp4_nvidia_start.sh": "9a63170d14268fb4b4ed7f4a5d880e42c1e7823f6bf0be07ed20fbf61eb78682",
    "vllm_stop.sh": "aaf9336a1d5ac5f8d53326dc13d8f18a7755a9a70cf065ff10481ae8e025eafb",
}

#: The bundle identity the sixteen artefacts add up to.
TRACKED_BUNDLE_ID = (
    "120980d8e367d45be1697effea1848fcfbe58f70b544892d0ce844da7d9e1661"
)


class TestTheSixTrackedProfilesAreUnchanged:
    """Moving WHERE an emitter is registered must not move WHAT it emits.

    These are the six real profiles of `internal_2`, read from the tracked
    Registry export rather than from a fixture invented for the occasion, so
    the digests below are a statement about the release the Spark actually
    receives.
    """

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
        rows = _tracked_rows()
        assert [row["runtime_profile_id"] for row in rows] == sorted(TRACKED_REVISIONS)
        assert {row["runtime"] for row in rows} == {"vllm", "tensorrt"}
        for index, row in enumerate(rows):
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
