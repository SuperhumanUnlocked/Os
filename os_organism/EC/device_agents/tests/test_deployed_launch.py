import os
import shutil
import subprocess
import sys
from pathlib import Path

# device_agents/app (tests/ -> device_agents)
_APP_SRC = Path(__file__).resolve().parents[1] / "app"

# Runs in the staged agent-root as cwd, exactly like `uvicorn app.main:app` with
# WorkingDirectory=agent-root. Note: `import platform` MUST hit the stdlib, and
# the seam is reachable only as app.platform (never a top-level `platform`).
_PROBE = (
    "import app.main\n"
    "import platform\n"
    "assert ('lib' in platform.__file__.lower()) or ('python' in platform.__file__.lower()), platform.__file__\n"
    "from app.platform.linux import container_inspector\n"
    "print('LAUNCH_OK')\n"
)


def test_deployed_launch_context(tmp_path):
    agent_root = tmp_path / "agent"
    agent_root.mkdir()
    shutil.copytree(_APP_SRC, agent_root / "app", ignore=shutil.ignore_patterns("__pycache__"))

    # Clean env: drop PYTHONPATH so `app` resolves via cwd (sys.path[0]), not the
    # repo's fully-qualified os_organism.* package — the deployed context, not the repo.
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}

    result = subprocess.run(
        [sys.executable, "-c", _PROBE],
        cwd=str(agent_root),
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"deployed import failed:\nSTDOUT:{result.stdout}\nSTDERR:{result.stderr}"
    assert "LAUNCH_OK" in result.stdout
