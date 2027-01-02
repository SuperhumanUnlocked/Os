"""Agent-owned composed launch paths. Cache contents never authorize a launch."""

import json
import os
import re
import shutil
import stat
import time
from pathlib import Path, PurePosixPath

from . import profile_inventory as inv
from .installed_assets import CACHE_REDIRECTS, _bind_path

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


TOKENIZER_DEFAULTS = {"TIKTOKEN_CACHE_DIR", "TIKTOKEN_RS_CACHE_DIR"}


def _tokenizer_path(value):
    # Container namespace, never resolve against the Agent filesystem.
    if (not _bind_path(value) or len(value) >= 4096 or any(len(part) > 255 for part in value.split("/"))
            or TARGET in value):
        raise ValueError("invalid tokenizer cache path")
    return PurePosixPath(value)


def image_paths(env, volumes, mounts=(), *, overrides=()):
    """Validate pinned image defaults against the effective composed launch."""
    if env is not None and (not isinstance(env, list) or any(
            not isinstance(pair, str) or "=" not in pair for pair in env)):
        raise ValueError("invalid image environment")
    if volumes is not None and not isinstance(volumes, dict):
        raise ValueError("invalid image volumes")
    for name in volumes or {}:
        if not _bind_path(name) or any(overlap(PurePosixPath(name), PurePosixPath(dest))
                                      for dest in (TARGET, *mounts)):
            raise ValueError("conflicting image volume")
    native = {}
    for pair in env or ():
        name, _, value = pair.partition("=")
        if name.upper() in TOKENIZER_DEFAULTS:
            if name not in TOKENIZER_DEFAULTS or name in native:
                raise ValueError("ambiguous tokenizer cache default")
            native[name] = _tokenizer_path(value)
            continue
        if (name.upper() in PATHS or name.upper() in CACHE_REDIRECTS
                or name.upper() in {"TRITON_DUMP_DIR", "TRITON_OVERRIDE_DIR", "FLASHINFER_JIT_DIR"}
                or re.search("CACHE_(DIR|PATH|ROOT)$", name.upper())
                or name.upper().startswith(("FLASHINFER_WORKSPACE", "TRITON_HOME"))
                or TARGET in value):
            raise ValueError("image redirects runtime cache")

    # frame() admits only an explicit RS override. Never inherit a host value.
    overridden = False
    for pair in overrides:
        name, sep, value = pair.partition("=")
        if name.upper() in TOKENIZER_DEFAULTS:
            if name != "TIKTOKEN_RS_CACHE_DIR" or not sep or overridden:
                raise ValueError("ambiguous tokenizer cache override")
            native[name] = _tokenizer_path(value)
            overridden = True
    protected = (TARGET, "/proc", "/dev", "/sys", *mounts, *(volumes or {}))
    for path in native.values():
        if any(overlap(path, PurePosixPath(dest)) for dest in protected):
            raise ValueError("conflicting tokenizer cache path")
    return sorted(native)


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


def _positive(value):
    return type(value) is int and value > 0


def _compilation(key, value):
    if key in {"level", "mode"}:
        return type(value) is int and 0 <= value <= 3
    if key == "backend":
        return value in ("", "inductor", "eager")
    if key == "cudagraph_mode":
        return value in ("NONE", "PIECEWISE", "FULL", "FULL_DECODE_ONLY", "FULL_AND_PIECEWISE")
    if key in {"use_inductor", "use_cudagraph", "cudagraph_copy_inputs", "cudagraph_specialize_lora",
               "full_cuda_graph", "use_inductor_graph_partition", "use_cudagraph_with_debug"}:
        return type(value) is bool
    if key in {"compile_sizes", "cudagraph_capture_sizes", "compile_ranges_endpoints"}:
        return isinstance(value, list) and all(_positive(n) or n == "cudagraph_capture_sizes" for n in value)
    if key == "cudagraph_num_of_warmups":
        return type(value) is int and value >= 0
    if key == "max_cudagraph_capture_size":
        return _positive(value)
    if key == "inductor_compile_config":
        return isinstance(value, dict) and all(
            k in {"max_autotune", "coordinate_descent_tuning", "epilogue_fusion", "triton.cudagraphs"}
            and type(v) is bool for k, v in value.items())
    return False


def _mtp(key, value, targets):
    if key == "method":
        return value == "mtp"
    if key == "model":
        return isinstance(value, str) and value in targets
    if key in {"num_speculative_tokens", "n", "draft_tensor_parallel_size", "max_model_len"}:
        return _positive(value)
    if key == "draft":
        return (isinstance(value, dict) and value.keys() == {"tensor_parallel_size"}
                and _positive(value["tensor_parallel_size"]))
    if key in {"enforce_eager", "disable_padded_drafter_batch", "use_local_argmax_reduction"}:
        return type(value) is bool
    return False


def _structured(option, raw, targets):
    # Never infer a writer from a missing keyword. Every nested value must
    # have a known data-only meaning or an identified built-in implementation.
    value = json.loads(raw, object_pairs_hook=inv._unique)
    if not isinstance(value, dict) or not value:
        raise ValueError("invalid structured runtime option")
    normalized = json.dumps(value, ensure_ascii=False).lower().replace("-", "_")
    if (TARGET.replace("-", "_") in normalized
            or re.search(r"cache[_.]?(dir|path|root)|workspace[_.]?(base|dir)|debug_dump_path", normalized)):
        raise ValueError("structured runtime cache redirect")
    if option == "--compilation-config":
        return all(_compilation(k, v) for k, v in value.items())
    if option == "--speculative-config":
        return value.get("method") == "mtp" and all(_mtp(k, v, targets) for k, v in value.items())
    return all((k in {"enable_thinking", "preserve_thinking"} and type(v) is bool)
               or (k == "reasoning_effort" and v in ("low", "medium", "high")) for k, v in value.items())


def _arguments(serve, targets=()):
    trusted = True
    for i, word in enumerate(serve):
        flag, inline, argument = word.partition("=")
        option = flag.replace("_", "-")
        if TARGET in word or option in {"--download-dir", "--config", "--cache-dir", "--mount", "--tmpfs"}:
            raise ValueError("conflicting runtime cache argument")
        if option in {"--compilation-config", "--speculative-config", "--default-chat-template-kwargs"}:
            trusted &= _structured(option, argument if inline else serve[i + 1], targets)
        elif option == "--load-format":
            trusted &= (argument if inline else serve[i + 1]) in ("auto", "safetensors", "fastsafetensors", "pt")
        elif option == "--distributed-executor-backend":
            trusted &= (argument if inline else serve[i + 1]) in ("mp", "uni")
        elif option.startswith("--") and option not in {
            "--host", "--port", "--revision", "--served-model-name", "--max-model-len", "--max-num-seqs",
            "--max-num-batched-tokens", "--gpu-memory-utilization", "--kv-cache-dtype", "--mamba-ssm-cache-dtype",
            "--safetensors-load-strategy", "--enable-chunked-prefill", "--enable-auto-tool-choice",
            "--generation-config", "--language-model-only", "--engram-config",
            "--tensor-parallel-size", "--dtype", "--enforce-eager", "--tool-call-parser", "--reasoning-parser",
        }:
            trusted = False
    return trusted


def frame(device, namespace, spec, proof, env, serve, scratch_bytes):
    """Called only after D5 approval and pinned-image verification under both locks."""
    mounts = proof["container"]["mounts"]
    installations = (root().parent, *(Path("/opt") / base / "device-agent/cache"
                               for base in ("os_organism", "os_organism-dev")))
    overlays = []
    trusted = True
    mtp_targets = set()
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
        if name in {"HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"} and value == "1":
            continue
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
        if kind == "mtp":
            mtp_targets.add(dest)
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
    trusted &= _arguments(serve, mtp_targets)
    env.update({key: f"{TARGET}/{sub}" for key, sub in PATHS.items()})
    try:
        settings = limits()
    except (OSError, ValueError):
        _report("invalid-settings")
        raise
    if not trusted:
        if not _positive(scratch_bytes):
            raise ValueError("invalid private cache allowance")
        return ["--tmpfs", f"{TARGET}:rw,exec,nosuid,nodev,mode=1777,size={scratch_bytes}"]
    path = root() / _key(device, namespace, spec["profile"]["image"], overlays)
    try:
        _prepare(path)
    except (ValueError, OSError):
        _report("unsafe-or-write-failed", settings)
        raise
    return ["--mount", f"type=bind,src={path / 'entries'},dst={TARGET}"]


class Refused(ValueError):
    """No Docker dispatch has occurred."""


def _report(status, settings=None, free=None):
    # Both launch locks are held. Only publish before the worker is released,
    # never from a running watchdog or through the caller's framed channel.
    base = root().parent
    try:
        inv._directory(inv._AGENT)
        base.mkdir(mode=0o700, exist_ok=True)
        directory(base)
        path = base / "last-admission.json"
        previous = inv._existing(path)
        if previous is not None:
            _owned(previous)
            if not stat.S_ISREG(previous.st_mode) or previous.st_nlink != 1 or previous.st_size > 512:
                raise ValueError("unsafe cache diagnostic")
        pending = path.with_suffix(".pending")
        data = inv._canonical(dict(time_ns=time.time_ns(), status=status, limits=settings,
                                   available_bytes=free, installation="development" if inv.DEVELOPMENT else "production"))
        if len(data) > 512:
            raise ValueError("oversized cache diagnostic")
        # Exclusive creation refuses pre-existing links, FIFOs and interrupted
        # writes. Replacement never opens the destination or waits on a reader.
        with open(pending, "xb", opener=lambda p, flags: os.open(p, flags, 0o600)) as stream:
            stream.write(data)
        os.replace(pending, path)
    except (ValueError, OSError):
        raise Refused("cache diagnostic unavailable") from None


def admit(command):
    """Final disk decision. A failed publication cannot silently admit a writer."""
    if "--mount" not in command and "--tmpfs" not in command:
        return
    try:
        settings = limits()
    except (ValueError, OSError):
        _report("invalid-settings")
        raise Refused("invalid runtime cache settings") from None
    if "--mount" not in command:
        _report("private-scratch", settings)
        return
    try:
        binding = command[command.index("--mount") + 1]
        path = Path(binding.removeprefix("type=bind,src=").split(",")[0])
        if (path.parent.parent != root() or path.name != "entries" or not KEY.fullmatch(path.parent.name)
                or binding != f"type=bind,src={path},dst={TARGET}"):
            raise ValueError("foreign cache path")
        layout()
        directory(path.parent)
        directory(path)
        free = shutil.disk_usage(path).free
        if type(free) is not int or not 0 <= free < 1 << 80:
            raise ValueError("invalid available space")
    except (ValueError, OSError, IndexError, AttributeError, TypeError, OverflowError):
        _report("refused-unknown-space", settings)
        raise Refused("cache space unavailable") from None
    if free < settings["OS_CACHE_MIN_GIB"] << 30:
        _report("refused-low-space", settings, free)
        raise Refused("insufficient cache space")
    low = free <= settings["OS_CACHE_WARN_GIB"] << 30
    _report("warning-low-space" if low else "ok", settings, free)
