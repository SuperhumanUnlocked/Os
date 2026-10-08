"""Trusted assessor entry point. Candidate Python is executed ONLY by Inspect Docker.

stdin: JSON file contents, never a command, host pathname or executable script.
stdout: one assessor result. Docker lifecycle chatter is redirected to stderr.
No Gepetto import or second project environment is required in WSL.
"""
import asyncio
import contextlib
import hashlib
import itertools
import json
from pathlib import Path
import sys

from inspect_ai.util._sandbox.docker.docker import DockerSandboxEnvironment


def cases():
    valid = [[]]
    for flags in itertools.product((False, True), repeat=3):
        valid.append([
            {"id": name, "retryable": flag, "extra": 9}
            for name, flag in zip(("z", "a", "z"), flags)
        ])
    valid.append([{"id": "", "retryable": True}, {"id": "A", "retryable": True}])
    invalid = [[value] for value in (None, {}, {"id": 1, "retryable": False},
                                    {"id": "x", "retryable": 1})]
    return valid + invalid


PROGRAM = '''import copy, json, sys
sys.path.insert(0, "/workspace")
from dispatch import retry_ids
answers = []
for events in json.loads(sys.stdin.read()):
    original = copy.deepcopy(events)
    try:
        value = retry_ids(events)
        answers.append({"value": value, "unchanged": events == original})
    except ValueError:
        answers.append({"error": "ValueError", "unchanged": events == original})
print(json.dumps(answers))
'''


async def assess(files):
    baseline = Path(__file__).with_name("repository")
    originals = {p.relative_to(baseline).as_posix(): p.read_text(encoding="utf-8")
                 for p in baseline.rglob("*") if p.is_file()}
    allowed = {name for name in originals if name.startswith("dispatch/")}
    if (not isinstance(files, dict) or set(files) != set(originals)
            or any(not isinstance(v, str) or len(v) > 65536 for v in files.values())
            or any(files[n] != originals[n] for n in originals.keys() - allowed)):
        return {"passed": False, "reason": "fixture_or_protected_file_changed"}
    config = str(Path(__file__).with_name("compose.yaml"))
    name = "bl151-maintenance-oracle"
    environments = {}
    result = {"passed": False, "reason": "sandbox_incomplete"}
    try:
        await DockerSandboxEnvironment.task_init(name, config)
        environments = await DockerSandboxEnvironment.sample_init(name, config, {})
        sandbox = environments["default"]
        for path, contents in files.items():
            await sandbox.write_file("/workspace/" + path, contents)
        public = await sandbox.exec(
            ["python", "-B", "-m", "unittest", "discover", "-s", "tests", "-p", "checks.py"],
            timeout=5, timeout_retry=False, user="65534:65534",
        )
        hidden = await sandbox.exec(
            ["python", "-I", "-B", "-c", PROGRAM], input=json.dumps(cases()),
            timeout=5, timeout_retry=False, user="65534:65534",
        )
        expected = [
            {"value": sorted({e["id"] for e in events if e["retryable"]}), "unchanged": True}
            for events in cases()[:-4]
        ] + [{"error": "ValueError", "unchanged": True}] * 4
        try:
            actual = json.loads(hidden.stdout)
        except (ValueError, TypeError):
            actual = None
        result = {"passed": public.success and hidden.success and actual == expected,
                  "public_tests": public.success,
                  "behavior_and_contract": hidden.success and actual == expected,
                  "provider": "inspect/docker", "assessor_only": True}
    except TimeoutError:
        result = {"passed": False, "reason": "nontermination", "timeout": True}
    finally:
        if environments:
            await DockerSandboxEnvironment.sample_cleanup(name, config, environments, False)
        await DockerSandboxEnvironment.task_cleanup(name, config, True)
    result["fixture_digest"] = "sha256:" + hashlib.sha256(
        json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    result["sandbox_cleaned"] = True
    return result


if __name__ == "__main__":
    data = json.loads(sys.stdin.read(600000))
    with contextlib.redirect_stdout(sys.stderr):
        result = asyncio.run(asyncio.wait_for(assess(data), 120))
    print(json.dumps(result))
