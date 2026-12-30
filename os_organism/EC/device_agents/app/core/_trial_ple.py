"""Validate the one D11 argument in the shipped app without a Registry import."""

import re
import shlex

import yaml

# These are complete, canonical JSON words, including an explicit false.
# Parsing to a mapping first could lose duplicate keys or accept 0 as false.
_ARGUMENTS = frozenset({
    '{"cpu_offload":false}', '{"cpu_offload":true}',
    '{"checkpoint_mapped":true}', '{"disk_offload":true}',
})


def _reserved(name):
    key = name.lower().replace("-", "_")
    return "engram" in key or key.startswith("ple_") or key in {
        "host_file_gather", "cpu_offload", "disk_offload", "checkpoint_mapped",
    }


class _TrialLoader(yaml.SafeLoader):
    """A last-key-wins Spec could hide an earlier fixed_flags declaration."""

    def construct_mapping(self, node, deep=False):
        if any(key.tag == "tag:yaml.org,2002:merge" for key, _ in node.value):
            raise ValueError("merged Trial Spec")
        result = super().construct_mapping(node, deep=deep)
        if len(result) != len(node.value):
            raise ValueError("duplicate Trial Spec key")
        return result

    def compose_node(self, parent, index):
        if self.peek_event().anchor is not None:
            raise ValueError("aliased Trial Spec")
        return super().compose_node(parent, index)


def load_trial_spec(raw):
    return yaml.load(raw, Loader=_TrialLoader)


def _check_keys(value):
    if isinstance(value, dict):
        for name, child in value.items():
            if isinstance(name, str) and _reserved(name):
                raise ValueError("parallel PLE setting in Trial Spec")
            _check_keys(child)
    elif isinstance(value, list):
        for child in value:
            _check_keys(child)


def _legacy_overlay(container, bindings):
    """Use the manifest bindings already checked against the Spec and mount roots."""
    overlays, quant = set(), []
    for key, kind, _, _, directory, _, count in bindings:
        if kind == "overlay":
            if directory or count != 1:
                return False
            overlays.add(container["mounts"][key].split(":")[1])
        elif kind == "ple":
            if not directory:
                return False
            quant.append(container["mounts"][key].split(":")[1])
    root = "/usr/local/lib/python3.12/dist-packages/vllm"
    return overlays == {
        root + "/v1/ple_offload/worker.py",
        root + "/models/qwen3_8_flash_next/nvidia/ple_layer.py",
        root + "/v1/ple_offload/connector.py",
    } and quant == [container["env"].get("VLLM_PLE_QUANT_DIR")]


def validate_ple(spec, container, bindings=()):
    """Only the generated fixed flag carries placement. Omission stays absent."""
    _check_keys(spec)
    selected = False
    for flag in spec["qualified"].get("fixed_flags", []):
        words = shlex.split(flag)
        for index, word in enumerate(words):
            if not word.startswith("--"):
                continue
            key = re.split(r"[=.]", word[2:], maxsplit=1)[0]
            if key in {"config", "config-file"}:
                raise ValueError("external Trial configuration")
            if not _reserved(key):
                continue
            if ("composition" not in spec["metadata"] or selected or index
                    or word != "--engram-config" or len(words) != 2
                    or words[1] not in _ARGUMENTS or flag != word + " " + shlex.quote(words[1])):
                raise ValueError("invalid Trial engram_config")
            selected = True
    for name in [*container.get("env", {}), *container.get("env_names", [])]:
        upper = name.upper()
        legacy = (name == "VLLM_PLE_CPU_OFFLOAD" and not selected
                  and (container.get("env") or {}).get(name) == "1"
                  and name not in (container.get("env_names") or [])
                  and _legacy_overlay(container, bindings))
        if ("ENGRAM" in upper or upper in {"VLLM_CONFIG", "VLLM_CONFIG_FILE"}
                or upper.endswith(("HOST_FILE_GATHER", "CHECKPOINT_MAPPED", "DISK_OFFLOAD",
                                   "PLE_OFFLOAD", "PLE_STORAGE", "PLE_PLACEMENT"))
                or upper.endswith("CPU_OFFLOAD") and not legacy):
            raise ValueError("competing Trial PLE environment selector")
