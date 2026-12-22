"""Prepare one unpersisted EC row from a guarded Assessment intention."""

import asyncio
import hashlib
import re
import tempfile
from pathlib import Path, PurePosixPath

from os_organism.config.yaml_strict import strict_safe_load
from os_organism.EC.registry.generator import generate_client_release
from os_organism.EC.registry.intake import plan_intake
from os_organism.EC.registry.launch_schema import load_launch_json, profile_revision
from os_organism.persistence.state_root import store_dir

from ..app.core import profile_inventory, resolver
from ..app.core._asset_intake import LocalAsset, _anchor, _expected
from ..app.core.installed_assets import _bind_path, _serving_mount, _settings
from . import build
from .manifests import canonical_asset_manifest, content_id

_ROOT = Path(__file__).resolve().parents[4]
_ASSESSMENT = _ROOT / "os_organism/E3/assessment/.venv"
_CHILD = (
    "import runpy,sys; sys.path.insert(0,sys.argv.pop(1)); "
    "runpy.run_module('os_organism.E3.assessment._trial_input',run_name='__main__')"
)


def _require(value):
    if not value:
        raise ValueError("unverified Trial input")


async def _project(profile):
    """No Assessment imports in the host interpreter or ambient import paths in the child."""
    python = _ASSESSMENT / "Scripts/python.exe"
    _require(not _ASSESSMENT.is_symlink() and not _ASSESSMENT.is_junction()
             and python.resolve(strict=True) == python)
    with tempfile.TemporaryDirectory() as cwd:
        async with asyncio.timeout(60):
            proc = await asyncio.create_subprocess_exec(
                str(python), "-I", "-B", "-X", "utf8", "-c", _CHILD, str(_ROOT),
                profile, str(store_dir("assessment")), cwd=cwd, stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            try:
                # Read through EOF without buffering arbitrary diagnostic output.
                raw = bytearray()
                while block := await proc.stdout.read(65536):
                    raw.extend(block)
                    _require(len(raw) <= 256 << 10)
                _require(await proc.wait() == 0)
            finally:
                if proc.returncode is None:
                    proc.kill()
                    async with asyncio.timeout(5):
                        while await proc.stdout.read(65536):
                            pass
                        await proc.wait()
    return profile_inventory._document(bytes(raw), {"payload", "image", "revision", "device_id", "set_digest"})


def _approval(args):
    path = Path(args.approval).absolute()
    before = _anchor(path, False)
    with path.open("rb") as source:
        raw = source.read((8 << 20) + 1)
    _require(len(raw) <= 8 << 20 and before == _anchor(path, False)
             and hashlib.sha256(raw).hexdigest() == args.sha256)
    approved = load_launch_json(raw.decode("utf-8"))
    # A profile revision pins row inputs, not the emitter. Composed launch
    # bytes must be approved again when the generated listener changes.
    extra = {"expected_launch"} if approved.get("inputs") else set()
    _require(approved.keys() == {"target", "device", "device_id", "client_id", "runtime", "profile",
                                 "revision", "image", "upstream", "budget", "inputs"} | extra)
    _require(approved["target"] == args.target and approved["profile"] == args.profile)
    return approved


def device_path(value):
    _require(_bind_path(value) and not any(part.endswith(".") for part in value.split("/")))
    return PurePosixPath(value)


def _assets(approved, flags):
    inputs = approved["inputs"]
    composition = flags.get("composition")
    if composition is None:
        _require(inputs == {} and "container" not in flags)
        return None, ()
    container = flags["container"]
    serving = _serving_mount(composition, container, inputs)
    upstream = tuple(approved["upstream"])
    verified = {}
    for item in composition["assets"]:
        key = item["mount_key"]
        entry = inputs[key]
        _require(entry.keys() == {"source", "roots", "directory", "manifest", "recipe_hex", "sources"})
        source = device_path(entry["source"])
        _require(type(entry["roots"]) is list and entry["roots"])
        roots = [device_path(p) for p in entry["roots"]]
        _require(any(source.is_relative_to(root) for root in roots)
                 and container["mounts"][key].split(":")[0] == str(source))
        private = PurePosixPath(profile_inventory._AGENT.as_posix()) / "config/heavy"
        _require(all(not (p.is_relative_to(private) or private.is_relative_to(p)) for p in roots))
        _, manifest = canonical_asset_manifest(entry["manifest"])
        recipe = entry["recipe_hex"]
        local = LocalAsset(manifest.encode(), source, entry["sources"],
                           None if recipe is None else bytes.fromhex(recipe), entry["directory"])
        # Pure pin/recipe/serving checks only. The Device checks actual files.
        _expected(item, local, upstream, serving)
        verified[key] = dict(entry, manifest=manifest)
    return dict(inputs=verified, container=container, upstream=list(upstream)), tuple(
        v["manifest"] for v in verified.values())


def _generate(row, manifests):
    with tempfile.TemporaryDirectory() as staging:
        root = Path(staging)
        options = dict(client_id=row.client_id, asset_manifests=manifests, local_composition=bool(manifests))
        dry = generate_client_release([row], root, dry_run=True, **options)
        _require(dry.ok and dry.generated_profiles == (row.runtime_profile_id,))
        files = {f.path: f.content.encode("utf-8") for f in dry.files}
        expected = content_id(files.items())
        _require(expected == dry.profile_bundle_id and not any(root.iterdir()))
        written = generate_client_release([row], root, **options)
        _require(written.ok and written.profile_bundle_id == expected)
        package = build.build_trial_bundle(root, expected_launch=expected)
    data = profile_inventory._trial_package(package, hashlib.sha256(package).hexdigest())
    _require(data["expected_launch"] == expected and data["floor"] == build.AGENT_VERSION
             and {name: text.encode() for name, text in data["files"].items()} == files)
    return expected, files, data, package


def _matches_image(expected, image):
    # project_launch may add a placement tag to a digest-only image.
    if image == expected:
        return True
    name, _, digest = expected.partition("@")
    return (":" not in name and image.startswith(name + ":")
            and image.partition("@")[2] == digest)


def prepare(args, auth):
    approved = _approval(args)
    _require(auth.target == {k: approved[k] for k in ("device_id", "client_id")})
    _require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,126}", args.profile))
    selected = asyncio.run(_project(args.profile))
    payload = selected["payload"]
    plan = plan_intake(payload, created_via="assessment", now="1970-01-01T00:00:00+00:00")
    _require(plan.ok)
    row = plan.candidate
    revision = profile_revision(row)
    budget = approved["budget"]
    _require(row.device == approved["device"] and selected["device_id"] == approved["device_id"]
             and row.client_id == approved["client_id"] and row.runtime == approved["runtime"]
             and row.runtime_profile_id == args.profile and approved["revision"] == selected["revision"] == revision
             and row.container_image == approved["image"] and _matches_image(selected["image"], row.container_image)
             and approved["upstream"] == [row.model_id, row.model_revision]
             and type(budget) in (int, float) and budget == row.kv_cache_budget_default)
    flags = payload.get("cli_flags", {})
    assets, manifests = _assets(approved, flags)
    expected, files, data, package = _generate(row, manifests)
    if assets is not None:
        _require(approved["expected_launch"] == expected)
    entry = data["entry"]
    configuration = files[entry["spec"]]
    spec = strict_safe_load(configuration)
    _require(data["revision"] == revision and data["image"] == approved["image"]
             and entry["profile_id"] == args.profile and entry["start_script"] == row.start_script
             and entry["stop_script"] == row.stop_script and spec["profile"]["runtime"] == row.runtime
             and spec["profile"]["model"] == row.model_id and spec["profile"]["port"] == row.port
             and spec["qualified"]["container_name"] == row.container_name
             and spec["defaults"]["kv_cache_budget"] == budget
             and spec["metadata"].get("composition") == flags.get("composition"))
    request = resolver.ResolveRequest(profile_id=args.profile, overrides={})
    result = resolver._resolve_spec(request, spec, inspect_runtime=False)
    _require(result.validated)
    command = result.effective_launch.exec
    _require(command.script_name == row.start_script and float(command.argv[0]) == budget)
    if assets is not None:
        settings = _settings(tuple(assets["upstream"]), row.container_image, configuration,
                             flags["composition"], assets["container"])
        assets["qualified_launch"] = content_id([("launch", settings)])
    launch = dict(profile=args.profile, device=row.device, revision=revision, expected_launch=expected, image=row.container_image,
                  argv=list(command.argv), budget=budget, assets=assets)

    def revalidate():
        _require(approved == _approval(args) and selected == asyncio.run(_project(args.profile)))

    return launch, package, revalidate
