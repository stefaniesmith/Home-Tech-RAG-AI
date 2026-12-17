"""Control only the isolated recovery Compose project's named worker containers."""

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
SERVICES = {"worker-a": "worker", "worker-b": "worker-peer"}


def worker_action(worker, action):
    """Kill, restart, or inspect one worker in the test project's Compose stack."""
    service = SERVICES[worker]
    command = [
        "docker",
        "compose",
        "-p",
        os.environ["RECOVERY_PROJECT"],
        "-f",
        str(ROOT / "compose.recovery.yml"),
    ]
    args = {
        "kill": ["kill", "-s", "SIGKILL", service],
        "start": ["start", service],
        "status": ["ps", "-a", "-q", service],
    }[action]
    result = subprocess.run(
        command + args, cwd=ROOT, capture_output=True, text=True, timeout=30, check=True
    )
    if action != "status":
        return {}
    container_id = result.stdout.strip()
    if not container_id or "\n" in container_id:
        raise RuntimeError("Expected exactly one worker container")
    status = subprocess.run(
        ["docker", "inspect", "--format", "{{.State.Status}}", container_id],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    return {"state": status.stdout.strip()}
