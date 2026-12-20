"""Recovery harness preserves diagnostics and cleans up after early termination."""

import os
import shlex
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from threading import Event, Thread
from types import SimpleNamespace

import pytest


def wait_for_marker(marker, process, valid, description):
    """Wait for a newline-terminated, valid marker, including after producer exit."""

    def read_valid_marker():
        try:
            contents = marker.read_text()
        except FileNotFoundError:
            return None
        if contents.endswith("\n") and valid(contents[:-1]):
            return contents[:-1]
        return None

    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        value = read_valid_marker()
        if value is not None:
            return value
        if process.poll() is not None:
            break
        time.sleep(0.05)
    # The producer may finish writing after the last read but before poll().
    value = read_valid_marker()
    if value is not None:
        return value
    pytest.fail(f"{description} did not produce a valid marker")


def test_wait_for_marker_rereads_after_producer_exits(tmp_path):
    marker = tmp_path / "marker"

    def finish_between_read_and_poll():
        marker.write_text("123\n")
        return 0

    process = SimpleNamespace(poll=finish_between_read_and_poll)
    assert wait_for_marker(marker, process, str.isdecimal, "Child") == "123"


def test_wait_for_marker_rejects_incomplete_marker_after_exit(tmp_path):
    marker = tmp_path / "marker"
    marker.write_text("123")
    with pytest.raises(pytest.fail.Exception, match="did not produce a valid marker"):
        wait_for_marker(marker, SimpleNamespace(poll=lambda: 0), str.isdecimal, "Child")


def test_wait_for_marker_ignores_incomplete_contents(tmp_path):
    marker = tmp_path / "marker"
    marker.write_text("123")
    finished = Event()

    def complete_marker():
        time.sleep(0.15)
        finished.set()
        marker.write_text("123\n")

    writer = Thread(target=complete_marker)
    writer.start()
    try:
        value = wait_for_marker(marker, SimpleNamespace(poll=lambda: None), str.isdecimal, "Child")
        assert value == "123" and finished.is_set()
    finally:
        writer.join()


@pytest.mark.parametrize("interrupted", [False, True])
def test_harness_early_exit_preserves_status_and_removes_control_dir(tmp_path, interrupted):
    root = Path(__file__).resolve().parents[2]
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_docker = fake_bin / "docker"
    fake_docker.write_text(
        "#!/bin/sh\n"
        'case " $* " in\n'
        '  *" build "*) printf "%s\\n" "$RECOVERY_CONTROL_DIR" > "$PROBE_MARKER"; '
        'if [ "$PROBE_INTERRUPT" = 1 ]; then exec sleep 60; else exit 42; fi ;;\n'
        '  *" down "*) exit 0 ;;\n'
        "  *) exit 1 ;;\n"
        "esac\n"
    )
    fake_docker.chmod(0o755)
    marker = tmp_path / "started"
    artifacts = tmp_path / "artifacts"
    env = {
        **os.environ,
        "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}",
        "RECOVERY_ARTIFACT_ROOT": str(artifacts),
        "PROBE_MARKER": str(marker),
        "PROBE_INTERRUPT": "1" if interrupted else "0",
    }
    process = subprocess.Popen(
        [str(root / "scripts/test-ingestion-recovery.sh")],
        cwd=root,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    try:
        control_dir = wait_for_marker(
            marker,
            process,
            lambda value: (
                Path(value).is_absolute() and Path(value).name.startswith("hometech-recovery.")
            ),
            "Harness",
        )
        if interrupted:
            process.send_signal(signal.SIGTERM)
        output, _ = process.communicate(timeout=20)
        expected = 143 if interrupted else 42
        assert process.returncode == expected, output.decode(errors="replace")
        assert not Path(control_dir).exists()
        runs = list(artifacts.iterdir())
        assert len(runs) == 1
        assert f"exit_status={expected}\n" in (runs[0] / "run-status.txt").read_text()
        assert (runs[0] / "events.json").exists()
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()


def test_recovery_pytest_forwards_termination_and_waits_for_child(tmp_path):
    root = Path(__file__).resolve().parents[2]
    marker = tmp_path / "child-pid"
    child = (
        "import os, pathlib, time; "
        f"pathlib.Path({str(marker)!r}).write_text(str(os.getpid()) + '\\n'); "
        "time.sleep(60)"
    )
    process = subprocess.Popen(
        [sys.executable, str(root / "scripts/recovery-pytest.py"), sys.executable, "-c", child],
        start_new_session=True,
    )
    child_pid = None
    try:
        child_pid = int(
            wait_for_marker(
                marker, process, lambda value: value.isdecimal() and int(value) > 0, "Child"
            )
        )
        process.terminate()
        assert process.wait(timeout=15) == 143
        with pytest.raises(ProcessLookupError):
            os.kill(child_pid, 0)
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
                if child_pid is not None:
                    try:
                        os.killpg(child_pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass


def test_harness_forwards_targeted_term_during_pytest(tmp_path):
    root = Path(__file__).resolve().parents[2]
    harness = tmp_path / "project"
    scripts = harness / "scripts"
    scripts.mkdir(parents=True)
    for filename in ("test-ingestion-recovery.sh", "recovery-pytest.py", "recovery-artifacts.py"):
        shutil.copy2(root / "scripts" / filename, scripts / filename)
    bin_dir = harness / "backend" / ".venv" / "bin"
    bin_dir.mkdir(parents=True)
    python = bin_dir / "python"
    python.write_text(
        '#!/bin/sh\nif [ "$1" = "-" ]; then cat >/dev/null; exit 0; fi\n'
        f'exec {shlex.quote(sys.executable)} "$@"\n'
    )
    python.chmod(0o755)
    marker = tmp_path / "pytest-pid"
    pytest_executable = bin_dir / "pytest"
    pytest_executable.write_text(
        f'#!/bin/sh\nprintf "%s\\n" "$$" > {shlex.quote(str(marker))}\nwhile :; do sleep 60; done\n'
    )
    pytest_executable.chmod(0o755)
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_docker = fake_bin / "docker"
    fake_docker.write_text(
        '#!/bin/sh\ncase " $* " in\n'
        '  *" port "*) printf "127.0.0.1:1\\n" ;;\n'
        '  *" ps -q worker "*) printf "fake-worker\\n" ;;\n'
        "  *) : ;;\nesac\n"
    )
    fake_docker.chmod(0o755)
    artifacts = tmp_path / "artifacts"
    env = {
        **os.environ,
        "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}",
        "RECOVERY_ARTIFACT_ROOT": str(artifacts),
    }
    process = subprocess.Popen(
        [str(scripts / "test-ingestion-recovery.sh")],
        cwd=harness,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    child_pid = None
    child_stopped = False
    try:
        child_pid = int(
            wait_for_marker(
                marker, process, lambda value: value.isdecimal() and int(value) > 0, "Pytest"
            )
        )
        # Signal the harness PID only, not its process group or pytest wrapper.
        process.send_signal(signal.SIGTERM)
        output, _ = process.communicate(timeout=20)
        assert process.returncode == 143, output.decode(errors="replace")
        with pytest.raises(ProcessLookupError):
            os.kill(child_pid, 0)
        child_stopped = True
        runs = list(artifacts.iterdir())
        assert len(runs) == 1
        assert "exit_status=143\n" in (runs[0] / "run-status.txt").read_text()
        assert (runs[0] / "events.json").exists()
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
        if child_pid is not None and not child_stopped:
            try:
                os.killpg(child_pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
