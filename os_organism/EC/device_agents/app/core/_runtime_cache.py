"""Agent-owned composed launch paths. Cache contents never authorize a launch."""

import json
import logging
import os
import re
import shutil
from pathlib import Path, PurePosixPath

from . import profile_inventory as inv
from .installed_assets import CACHE_REDIRECTS, _bind_path

LOG = logging.getLogger(__name__)
TARGET = "/os-runtime-cache"
PATHS = {
    "VLLM_CACHE_ROOT": "vllm", "TORCH_HOME": "torch", "TORCHINDUCTOR_CACHE_DIR": "inductor",
    "TRITON_CACHE_DIR": "triton", "TORCH_EXTENSIONS_DIR": "extensions",
    "FLASHINFER_WORKSPACE_BASE": "flashinfer", "XDG_CACHE_HOME": "xdg", "CUDA_CACHE_PATH": "cuda",
}
LIMITS = {"OS_CACHE_WARN_GIB": 100, "OS_CACHE_MIN_GIB": 50}
KEY = re.compile(r"(trial|productive)-([a-f0-9]{64})-[a-f0-9]{64}")
REDIRECTS = CACHE_REDIRECTS | {
    "HOME", "TMP", "TEMP", "TMPDIR", "PYTHONPATH", "PYTHONHOME", "LD_PRELOAD", "LD_LIBRARY_PATH",
    "FLASHINFER_WORKSPACE_BASE", "FLASHINFER_JIT_DIR", "TRITON_HOME", "TRITON_DUMP_DIR",
    "TRITON_OVERRIDE_DIR", "TORCH_HOME", "TORCH_EXTENSIONS_DIR", "VLLM_CONFIG_ROOT",
}


def limits():
    config = inv._AGENT / "config"
    inv._directory(config)
    path = config / "agent.env"
    values = {}
    if inv._existing(path) is not None:
        for line in inv._regular(path, 65536).decode("utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith(("#", ";")):
                continue
            name, _, value = line.partition("=")
            if "OS_CACHE_" not in line.upper():
                continue
            if (name not in LIMITS or name in values or not re.fullmatch("[1-9][0-9]{0,8}", value)):
                raise ValueError("invalid runtime cache setting")
            values[name] = int(value)
    result = LIMITS | values
    if result["OS_CACHE_MIN_GIB"] >= result["OS_CACHE_WARN_GIB"]:
        raise ValueError("invalid runtime cache thresholds")
    return result


def overlap(a, b):
    return a.is_relative_to(b) or b.is_relative_to(a)


def image_paths(env, volumes, mounts=()):
    if env is not None and (not isinstance(env, list) or any(
            not isinstance(pair, str) or "=" not in pair for pair in env)):
        raise ValueError("invalid image environment")
    if volumes is not None and not isinstance(volumes, dict):
        raise ValueError("invalid image volumes")
    for name in volumes or {}:
        if not _bind_path(name) or any(overlap(PurePosixPath(name), PurePosixPath(dest))
                                      for dest in (TARGET, *mounts)):
            raise ValueError("conflicting image volume")
    for pair in env or ():
        name, _, value = pair.partition("=")
        if (name.upper() in PATHS or name.upper() in CACHE_REDIRECTS
                or name.upper() in {"TRITON_DUMP_DIR", "TRITON_OVERRIDE_DIR", "FLASHINFER_JIT_DIR"}
                or re.search("CACHE_(DIR|PATH|ROOT)$", name.upper())
                or name.upper().startswith(("FLASHINFER_WORKSPACE", "TRITON_HOME"))
                or TARGET in value):
            raise ValueError("image redirects runtime cache")


def root():
    return inv._AGENT / "cache" / "runtime"


def _owned(info):
    if os.name == "posix" and (info.st_uid not in (0, os.geteuid()) or info.st_mode & 0o022):
        raise PermissionError("unsafe runtime cache ownership")


def directory(path):
    info = inv._directory(path)
    _owned(info)
    if os.path.ismount(path) or info.st_dev != path.parent.stat().st_dev:
        raise ValueError("unexpected cache mount")
    return info


def _mounts():
    # st_dev alone misses a same-filesystem bind. Linux exposes the mount
    # target and its backing subtree independently of symlink resolution.
    if os.name == "posix":
        with open("/proc/self/mountinfo", encoding="utf8") as stream:
            for line in stream:
                fields = line.split()
                yield tuple(Path(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), field))
                            for field in fields[3:5])


def layout():
    for backing, target in _mounts():
        if target.is_relative_to(root()) or (backing != Path("/") and overlap(backing, root())):
            raise ValueError("aliased cache mount")


def _prepare(path):
    layout()
    inv._directory(inv._AGENT)
    for part in (root().parent, root(), path):
        part.mkdir(mode=0o700, exist_ok=True)
        directory(part)
    if {p.name for p in path.iterdir()} - {"entries"}:
        raise ValueError("unexpected runtime cache layout")
    path = path / "entries"
    path.mkdir(mode=0o700, exist_ok=True)
    directory(path)
    for name in PATHS.values():
        if inv._existing(path / name) is not None:
            directory(path / name)
    # Check the actual write path even on a warm launch. Never truncate a member.
    probe = path / ".agent-write"
    with probe.open("xb") as stream:
        stream.write(b"1")
    probe.unlink()


def _key(device, namespace, reference, overlays):
    digest = inv._hex(reference.split("@sha256:")[1])
    identity = inv._sha(inv._canonical([str(inv._AGENT), device, sorted(overlays)]))
    return f"{namespace}-{digest}-{identity}"


def _arguments(serve):
    trusted = True
    for i, word in enumerate(serve):
        option = word.partition("=")[0].replace("_", "-")
        if TARGET in word or option in {"--download-dir", "--config", "--cache-dir", "--mount", "--tmpfs"}:
            raise ValueError("conflicting runtime cache argument")
        if option in {"--compilation-config", "--speculative-config"}:
            value = json.loads(serve[i + 1])
            normalized = json.dumps(value, ensure_ascii=False).lower().replace("-", "_")
            if (TARGET.replace("-", "_") in normalized
                    or re.search(r"cache_?(dir|path|root)|workspace_?(base|dir)|debug_dump_path", normalized)):
                raise ValueError("structured runtime cache redirect")
            if re.search(r"plugin|custom_op|worker_cls|trust_remote_code|backend_extension", normalized):
                trusted = False
        elif option == "--distributed-executor-backend":
            trusted &= serve[i + 1] in ("mp", "uni")
        elif option.startswith("--") and option not in {
            "--host", "--port", "--revision", "--served-model-name", "--max-model-len", "--max-num-seqs",
            "--max-num-batched-tokens", "--gpu-memory-utilization", "--kv-cache-dtype", "--mamba-ssm-cache-dtype",
            "--load-format", "--safetensors-load-strategy", "--enable-chunked-prefill", "--enable-auto-tool-choice",
            "--default-chat-template-kwargs", "--generation-config", "--language-model-only", "--engram-config",
            "--tensor-parallel-size", "--dtype", "--enforce-eager", "--tool-call-parser", "--reasoning-parser",
        }:
            trusted = False
    return trusted


def frame(device, namespace, spec, proof, env, serve):
    """Called only after D5 approval and pinned-image verification under both locks."""
    mounts = proof["container"]["mounts"]
    installations = (root(), *(Path("/opt") / base / "device-agent/cache/runtime"
                               for base in ("os_organism", "os_organism-dev")))
    overlays = []
    trusted = _arguments(serve)
    seen = set()
    for name, value in env.items():
        key = name.upper()
        if (key in seen or key in PATHS or key in REDIRECTS
                or ("CACHE" in key and name != "TIKTOKEN_RS_CACHE_DIR")
                or TARGET in value or any(ord(c) < 32 for c in value)):
            raise ValueError("conflicting runtime cache environment")
        seen.add(key)
        if name in {"TIKTOKEN_RS_CACHE_DIR", "VLLM_PLE_QUANT_DIR", "HF_HOME"} and not _bind_path(value):
            raise ValueError("aliased input directory")
        if name == "VLLM_GDN_DECODE_KERNEL" and value == "triton":
            continue
        if name not in {"HF_HOME", "VLLM_PLE_QUANT_DIR", "VLLM_PLE_CPU_OFFLOAD", "TIKTOKEN_RS_CACHE_DIR"}:
            trusted = False
    targets = []
    hf_targets = set()
    for key, kind, digest, source, folder, roots, count in proof["bindings"]:
        host, dest, mode = mounts[key].split(":")
        target = PurePosixPath(dest)
        if (mode != "ro" or not _bind_path(host) or not _bind_path(dest)
                or any(overlap(target, old) for old in [PurePosixPath(TARGET), *targets])
                or any(overlap(reserved, path) for reserved in installations
                       for path in (Path(source), Path(source).resolve(strict=True), *map(Path, roots)))):
            raise ValueError("runtime cache overlaps read-only material")
        targets.append(target)
        if kind == "cache":
            hf_targets.add(dest)
        if kind == "overlay":
            if folder or count != 1:
                trusted = False
            overlays.append((dest, digest))
        elif kind not in {"cache", "model_view", "ple", "mtp"}:
            trusted = False
    if len(targets) != len(mounts):
        raise ValueError("incomplete cache mount evidence")
    if "HF_HOME" in env and env["HF_HOME"] not in hf_targets:
        raise ValueError("unbound HF_HOME")
    env.update({key: f"{TARGET}/{sub}" for key, sub in PATHS.items()})
    settings = limits()
    if not trusted:
        LOG.info("private runtime cache tmpfs %s limits=%s", TARGET, settings)
        return ["--tmpfs", TARGET + ":rw,exec,nosuid,nodev,mode=1777"]
    path = root() / _key(device, namespace, spec["profile"]["image"], overlays)
    LOG.info("persistent runtime cache %s limits=%s", path, settings)
    try:
        _prepare(path)
    except (ValueError, OSError):
        LOG.error("runtime cache unsafe or write failed at %s", path)
        raise
    return ["--mount", f"type=bind,src={path / 'entries'},dst={TARGET}"]


class Refused(ValueError):
    """No Docker dispatch has occurred."""


def admit(command):
    """Last filesystem check before the supervisor releases the launch worker."""
    try:
        if "--mount" not in command:
            if "--tmpfs" in command:
                limits()
            return
        binding = command[command.index("--mount") + 1]
        path = Path(binding.removeprefix("type=bind,src=").split(",")[0])
        if (path.parent.parent != root() or path.name != "entries" or not KEY.fullmatch(path.parent.name)
                or binding != f"type=bind,src={path},dst={TARGET}"):
            raise ValueError("foreign cache path")
        layout()
        directory(path.parent)
        directory(path)
        settings = limits()
        free = shutil.disk_usage(path).free
        if type(free) is not int or free < settings["OS_CACHE_MIN_GIB"] << 30:
            raise ValueError("insufficient cache space")
        LOG.info("runtime cache path=%s available=%d limits=%s", path, free, settings)
        if free <= settings["OS_CACHE_WARN_GIB"] << 30:
            LOG.warning("low runtime cache space path=%s available=%d limits=%s", path, free, settings)
    except (ValueError, OSError, IndexError, AttributeError, TypeError) as exc:
        LOG.error("runtime cache admission refused: %s", exc)
        raise Refused from exc
