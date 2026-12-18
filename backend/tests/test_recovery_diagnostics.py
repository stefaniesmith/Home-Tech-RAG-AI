"""Recovery artifact export never persists raw exception or event details."""

import json
import os
import runpy
import subprocess
import sys
from pathlib import Path

import pytest


def test_recovery_artifacts_exclude_unapproved_content(tmp_path):
    root = Path(__file__).resolve().parents[2]
    control = tmp_path / "control"
    output = tmp_path / "output"
    control.mkdir()
    (control / "event-one.json").write_text(
        json.dumps({"stage": "claimed", "job_id": "job-1", "private": "SECRET_EVENT"})
    )
    (control / "junit.raw.xml").write_text(
        '<testsuites><testsuite name="suite" tests="1" failures="1"><testcase classname="suite" name="test_case" time="1"><failure message="SECRET_HEADER">SECRET_TRACE</failure><system-out>SECRET_LOG</system-out></testcase></testsuite></testsuites>'
    )
    env = {**os.environ, "PATH": str(tmp_path), "RECOVERY_QDRANT_ADDRESS": "127.0.0.1:1"}
    subprocess.run(
        [
            sys.executable,
            str(root / "scripts/recovery-artifacts.py"),
            str(control),
            str(output),
            "disposable-test",
        ],
        env=env,
        timeout=20,
        check=True,
    )
    artifacts = "\n".join(path.read_text() for path in output.iterdir())
    assert "job-1" in artifacts and "test_case" in artifacts
    assert (output / "containers-unavailable.txt").exists()
    assert "<failure" in artifacts
    assert all(
        secret not in artifacts
        for secret in ("SECRET_EVENT", "SECRET_HEADER", "SECRET_TRACE", "SECRET_LOG")
    )


@pytest.mark.parametrize("unavailable", ["error", "timeout"])
def test_service_logs_report_safe_error_categories_and_unavailable(
    tmp_path, monkeypatch, unavailable
):
    root = Path(__file__).resolve().parents[2]
    control = tmp_path / "control"
    output = tmp_path / "output"
    control.mkdir()
    containers = [
        {
            "Config": {"Labels": {"com.docker.compose.service": service}},
            "State": {"Status": "exited", "ExitCode": 1},
        }
        for service in ("init", "worker", "api")
    ]

    def docker(args, **kwargs):
        if args[1] == "ps":
            return subprocess.CompletedProcess(args, 0, "one\ntwo\nthree\n", "")
        if args[1] == "inspect":
            return subprocess.CompletedProcess(args, 0, json.dumps(containers), "")
        if "logs" in args:
            service = args[-1]
            if service == "worker":
                if unavailable == "timeout":
                    raise subprocess.TimeoutExpired(args, 15)
                return subprocess.CompletedProcess(args, 1, "", "SECRET_STDERR")
            if service == "init":
                return subprocess.CompletedProcess(
                    args,
                    0,
                    "Traceback (most recent call last):\nsqlalchemy.exc.OperationalError: SECRET_PASSWORD https://example.test/?signature=SECRET_URL\npsycopg.errors.InsufficientPrivilege: SECRET_SQL\n",
                    "",
                )
            return subprocess.CompletedProcess(args, 0, "normal startup", "")
        return subprocess.CompletedProcess(args, 1, "", "SECRET_SQL")

    def no_qdrant(*args, **kwargs):
        raise OSError("unavailable")

    monkeypatch.setattr(subprocess, "run", docker)
    monkeypatch.setattr("urllib.request.urlopen", no_qdrant)
    monkeypatch.setattr(
        sys, "argv", ["recovery-artifacts.py", str(control), str(output), "disposable-test"]
    )
    runpy.run_path(str(root / "scripts/recovery-artifacts.py"), run_name="__main__")
    summaries = {
        item["service"]: item
        for item in json.loads((output / "service-log-summary.json").read_text())
    }
    assert summaries["init"]["status"] == "available"
    assert set(summaries["init"]["error_categories"]) == {
        "database_connection_failure",
        "database_permission_denied",
    }
    assert summaries["init"]["error_marker_present"] is True
    assert summaries["worker"] == {"service": "worker", "status": "unavailable"}
    assert summaries["api"]["status"] == "available"
    assert summaries["api"]["error_categories"] == []
    assert summaries["api"]["lease_renewal_warnings"] == 0
    artifacts = "\n".join(path.read_text() for path in output.iterdir())
    assert all(
        secret not in artifacts
        for secret in ("SECRET_PASSWORD", "SECRET_URL", "SECRET_SQL", "SECRET_STDERR")
    )
