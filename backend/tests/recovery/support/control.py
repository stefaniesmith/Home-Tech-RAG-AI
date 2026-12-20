"""Cross-process controls for the isolated Linux recovery test stack.

Rules are keyed by document ID and may specify a worker, embedding failure count,
and stages to pause. Workers record attempt-scoped events and wait for release
files at enabled barriers. These files are test controls, not application state.
"""

import fcntl
import json
import os
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4


class Controls:
    """Coordinate test workers through a shared directory and advisory lock."""

    def __init__(self, root: str | None = None):
        self.root = Path(root or os.environ.get("RECOVERY_CONTROL_DIR", "/control"))
        self.root.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def locked(self):
        """Serialize participating readers and writers across worker processes."""
        with (self.root / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)

    def write(self, path, value):
        """Atomically replace a JSON file; callers hold the shared lock."""
        tmp = self.root / f".{uuid4().hex}.tmp"
        tmp.write_text(json.dumps(value))
        os.replace(tmp, self.root / path)

    def configure(self, document_id, **rules):
        """Set a document's rules: worker, failures, and/or pause stage names."""
        with self.locked():
            self.write(f"rule-{document_id}.json", rules)

    def event(self, context, stage, **extra):
        """Write an event with worker, job, document, generation, and UTC time."""
        event = {**context, "stage": stage, "time": datetime.now(UTC).isoformat(), **extra}
        with self.locked():
            self.write(f"event-{uuid4().hex}.json", event)
        return event

    def events(self, document_id, stage):
        """Return matching events; filesystem iteration does not guarantee order."""
        with self.locked():
            return [
                event
                for path in self.root.glob("event-*.json")
                if (event := json.loads(path.read_text()))["document_id"] == str(document_id)
                and event["stage"] == stage
            ]

    def checkpoint(self, context, stage, timeout=100):
        """Apply a scoped failure or barrier at a worker stage.

        A matching embedding failure decrements the shared counter and raises
        RuntimeError after any configured pause. A paused stage waits for its
        document/stage release file;
        expiry records a timeout event and raises TimeoutError. Release files and
        rules persist for the lifetime of the isolated test project.
        """
        document_id = context["document_id"]
        rule_path = self.root / f"rule-{document_id}.json"
        with self.locked():
            rule = json.loads(rule_path.read_text()) if rule_path.exists() else {}
            worker = rule.get("worker")
            if worker and worker != context["worker"]:
                return
            failures = rule.get("failures", 0) if stage == "embedding_started" else 0
            if failures:
                rule["failures"] = failures - 1
                self.write(rule_path.name, rule)
            pause = stage in rule.get("pause", [])
        self.event(context, stage, injected_failure=bool(failures), paused=pause)
        if pause:
            release = self.root / f"release-{document_id}-{stage}"
            deadline = time.monotonic() + timeout
            while not release.exists():
                if time.monotonic() >= deadline:
                    self.event(context, "barrier_timeout", barrier=stage)
                    raise TimeoutError(f"Recovery barrier timed out: {stage}")
                time.sleep(0.1)
            self.event(context, "barrier_released", barrier=stage)
        if failures:
            raise RuntimeError("Injected embedding failure")

    def release(self, document_id, stage):
        """Release workers paused for this document and stage, including future arrivals."""
        (self.root / f"release-{document_id}-{stage}").touch()
