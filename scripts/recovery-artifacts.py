"""Export allowlisted recovery diagnostics without document text or credentials."""

import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.request import urlopen

control = Path(sys.argv[1])
output = Path(sys.argv[2])
project = sys.argv[3]
output.mkdir(parents=True, exist_ok=True)
allowed = {
    "worker",
    "job_id",
    "document_id",
    "generation",
    "attempt",
    "stage",
    "time",
    "injected_failure",
    "paused",
    "barrier",
}
events = []
for path in sorted(control.glob("event-*.json")):
    try:
        data = json.loads(path.read_text())
        events.append(
            {
                key: value
                for key, value in data.items()
                if key in allowed and isinstance(value, (str, int, bool, type(None)))
            }
        )
    except (OSError, ValueError, AttributeError):
        events.append({"stage": "unreadable_event"})
(output / "events.json").write_text(json.dumps(events, indent=2) + "\n")

# Keep only outcome and timing fields: pytest tracebacks can contain signed URLs,
# request headers, or source content and are deliberately not persisted.
raw = control / "junit.raw.xml"
if raw.exists():
    try:
        root = ET.parse(raw).getroot()
        for element in root.iter():
            if element.tag in {"testsuite", "testsuites", "testcase"}:
                keep = {
                    k: v
                    for k, v in element.attrib.items()
                    if k
                    in {
                        "name",
                        "classname",
                        "time",
                        "tests",
                        "errors",
                        "failures",
                        "skipped",
                    }
                }
                element.attrib.clear()
                element.attrib.update(keep)
            else:
                element.attrib.clear()
            element.text = None
            element.tail = None
        ET.ElementTree(root).write(
            output / "junit.xml", encoding="utf-8", xml_declaration=True
        )
    except (ET.ParseError, OSError):
        (output / "junit-error.txt").write_text(
            "Could not parse the temporary JUnit report.\n"
        )


def command(args):
    try:
        result = subprocess.run(
            args, capture_output=True, text=True, timeout=15, check=False
        )
        return result.stdout if result.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


# Preserve only service names and lifecycle fields from Docker inspection.
ids = command(
    ["docker", "ps", "-aq", "--filter", f"label=com.docker.compose.project={project}"]
)
containers = []
containers_available = ids is not None
if ids:
    info = command(["docker", "inspect", *ids.split()])
    containers_available = info is not None
    if info:
        for item in json.loads(info):
            state = item.get("State", {})
            containers.append(
                {
                    "service": item.get("Config", {})
                    .get("Labels", {})
                    .get("com.docker.compose.service"),
                    "status": state.get("Status"),
                    "exit_code": state.get("ExitCode"),
                    "oom_killed": state.get("OOMKilled"),
                    "started_at": state.get("StartedAt"),
                    "finished_at": state.get("FinishedAt"),
                }
            )
(output / "containers.json").write_text(json.dumps(containers, indent=2) + "\n")
if not containers_available:
    (output / "containers-unavailable.txt").write_text(
        "Container metadata unavailable.\n"
    )

# Match fixed signatures and export fixed categories only; exception messages,
# SQL, URLs, and other untrusted log content never enter the artifact.
error_signatures = {
    "database_permission_denied": ("psycopg.errors.InsufficientPrivilege",),
    "database_connection_failure": (
        "psycopg.OperationalError",
        "psycopg.errors.ConnectionFailure",
        "sqlalchemy.exc.OperationalError",
    ),
    "database_authentication_failure": ("password authentication failed",),
    "migration_revision_missing": ("Can't locate revision identified by",),
    "migration_command_error": ("alembic.util.exc.CommandError",),
    "storage_connection_failure": ("botocore.exceptions.EndpointConnectionError",),
    "connection_refused": ("ConnectionRefusedError",),
    "permission_error": ("PermissionError",),
    "dependency_missing": ("ModuleNotFoundError",),
    "missing_required_table": ("psycopg.errors.UndefinedTable",),
    "memory_error": ("MemoryError",),
    "timeout": ("TimeoutError",),
}
# Summarize known diagnostics without storing arbitrary service log lines.
log_counts = []
for container in containers:
    service = container.get("service")
    if service not in {
        "worker",
        "worker-peer",
        "api",
        "init",
        "postgres",
        "qdrant",
        "seaweedfs",
    }:
        continue
    logs = command(
        [
            "docker",
            "compose",
            "-p",
            project,
            "-f",
            "compose.recovery.yml",
            "logs",
            "--no-color",
            "--tail=500",
            service,
        ]
    )
    if logs is None:
        log_counts.append({"service": service, "status": "unavailable"})
        continue
    log_counts.append(
        {
            "service": service,
            "status": "available",
            "lease_renewal_warnings": logs.count("Could not renew ingestion lease"),
            "vector_cleanup_warnings": logs.count("Vector cleanup pending"),
            "manual_cleanup_warnings": logs.count("Manual cleanup will need retry"),
            "error_categories": [
                category
                for category, signatures in error_signatures.items()
                if any(signature in logs for signature in signatures)
            ],
            "error_marker_present": "Traceback (most recent call last)" in logs
            or "FATAL:" in logs,
        }
    )
(output / "service-log-summary.json").write_text(
    json.dumps(log_counts, indent=2) + "\n"
)

# SQL selects identifiers and lifecycle metadata only, never passage text or URLs.
sql = """SELECT json_build_object('jobs', COALESCE((SELECT json_agg(row_to_json(j)) FROM (SELECT id, document_id, state, attempts, lease_token, lease_expires_at, available_at FROM ingestion_jobs) j), '[]'::json), 'documents', COALESCE((SELECT json_agg(row_to_json(d)) FROM (SELECT id, processing_status, index_run_id, chunk_count, vector_cleanup_pending, deleted_at FROM documents) d), '[]'::json));"""
metadata = command(
    [
        "docker",
        "compose",
        "-p",
        project,
        "-f",
        "compose.recovery.yml",
        "exec",
        "-T",
        "postgres",
        "psql",
        "-U",
        "hometech",
        "-d",
        "hometech",
        "-At",
        "-c",
        sql,
    ]
)
if metadata:
    try:
        (output / "database.json").write_text(
            json.dumps(json.loads(metadata), indent=2) + "\n"
        )
    except ValueError:
        (output / "database-unavailable.txt").write_text(
            "Database metadata unavailable.\n"
        )
else:
    (output / "database-unavailable.txt").write_text("Database metadata unavailable.\n")

# Record collection counts, never vector payloads or passage text.
address = os.environ.get("RECOVERY_QDRANT_ADDRESS", "")
try:
    with urlopen(f"http://{address}/collections", timeout=5) as response:
        names = [item["name"] for item in json.load(response)["result"]["collections"]]
    summaries = []
    for name in names:
        if not all(char.isalnum() or char in "_-" for char in name):
            continue
        with urlopen(f"http://{address}/collections/{name}", timeout=5) as response:
            info = json.load(response)["result"]
        summaries.append(
            {
                "collection": name,
                "points_count": info.get("points_count"),
                "status": info.get("status"),
            }
        )
    (output / "vectors.json").write_text(json.dumps(summaries, indent=2) + "\n")
except (OSError, ValueError, KeyError, TypeError):
    (output / "vectors-unavailable.txt").write_text("Vector metadata unavailable.\n")
