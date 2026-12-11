import concurrent.futures
import threading
import time

import pytest

from studio.errors import ConflictError, StudioError, ValidationError
from studio.jobs import JobQueue


def payload():
    return {"document_ids": ["a" * 64], "variant": "zh", "format": "txt", "title": "合成"}


def test_claim_recovery_idempotency_restart(tmp_path):
    q = JobQueue(tmp_path)
    job = q.enqueue("package", payload(), "one")
    assert q.enqueue("package", payload(), "one") == job
    with pytest.raises(ConflictError):
        q.enqueue("package", dict(payload(), title="不同"), "one")
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        jobs = list(pool.map(lambda w: JobQueue(tmp_path).claim(w, 0.05), ["a", "b"]))
    (claimed,) = [j for j in jobs if j]
    old = claimed["lease_owner"]
    time.sleep(0.07)
    next_job = q.claim("new")
    assert next_job["attempt"] == 2
    for operation in (
        lambda: q.progress(job["id"], old, 1, 1, "ok"),
        lambda: q.finish(job["id"], old, {}),
        lambda: q.fail(job["id"], old, "error"),
    ):
        with pytest.raises(ConflictError):
            operation()
    with q.commit_guard(job["id"], "new"):
        pass
    q.finish(job["id"], "new", {"count": 1})
    assert JobQueue(tmp_path).get(job["id"])["result"] == {"count": 1}
    events = q.events(job["id"])
    assert [e["seq"] for e in events] == sorted(e["seq"] for e in events)


def test_cancel_retry_fence(tmp_path):
    q = JobQueue(tmp_path)
    j = q.enqueue("package", payload())["id"]
    assert q.cancel(j)["status"] == "cancelled"
    assert q.retry(j)["status"] == "queued"
    q.claim("w")
    q.cancel(j)
    assert q.is_cancelled(j, "w")
    with pytest.raises(ConflictError), q.commit_guard(j, "w"):
        pytest.fail("cancelled commit")
    q.fail(j, "w", "cancelled")
    assert q.get(j)["status"] == "cancelled"


def test_active_fence_blocks_takeover(tmp_path):
    q = JobQueue(tmp_path)
    j = q.enqueue("package", payload())["id"]
    q.claim("old", 0.15)
    started = threading.Event()

    def claim():
        started.set()
        return q.claim("new")

    with concurrent.futures.ThreadPoolExecutor() as pool:
        with q.commit_guard(j, "old"):
            time.sleep(0.16)
            future = pool.submit(claim)
            assert started.wait(1)
            assert not future.done()
        assert future.result(timeout=3)["lease_owner"] == "new"


@pytest.mark.parametrize(
    "name", ["runtime.sqlite3", "runtime.sqlite3-wal", "runtime.sqlite3-shm", "runtime.sqlite3-journal"]
)
def test_sqlite_rejects_symlinks(tmp_path, name):
    legacy = tmp_path / "legacy"
    legacy.write_bytes(b"preserve")
    root = tmp_path / "studio"
    root.mkdir()
    (root / name).symlink_to(legacy)
    with pytest.raises(StudioError):
        JobQueue(root)
    assert legacy.read_bytes() == b"preserve"


def test_queue_rejects_extra_secret_fields(tmp_path):
    with pytest.raises(ValidationError):
        JobQueue(tmp_path).enqueue("package", dict(payload(), api_key="never-save"))


def test_events_hide_credentials_and_expired_retry_budget(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDIO_LLM_API_KEY", "private-example-value")
    q = JobQueue(tmp_path)
    j = q.enqueue("package", payload())["id"]
    now = [time.time()]
    monkeypatch.setattr("studio.jobs.time.time", lambda: now[0])
    for attempt in range(1, 4):
        assert q.claim("w", 1)["attempt"] == attempt
        q.progress(j, "w", 0, 1, "Authorization: Bearer private-example-value")
        now[0] += 2
    assert q.claim("w") is None and q.get(j)["error"] == "worker_lost"
    assert "private-example-value" not in str(q.events(j)) + str(q.get(j))
    assert q.retry(j)["status"] == "queued" and q.claim("w")["attempt"] == 4


def test_other_process_sees_durable_queue(tmp_path):
    import subprocess
    import sys
    from pathlib import Path

    q = JobQueue(tmp_path)
    j = q.enqueue("package", payload())
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            "from studio.jobs import JobQueue; import sys; print(JobQueue(sys.argv[1]).claim('child')['id'])",
            str(tmp_path),
        ],
        cwd=Path(__file__).resolve().parents[1],
        check=True,
        capture_output=True,
        text=True,
    )
    assert result.stdout.strip() == j["id"] and q.get(j["id"])["lease_owner"] == "child"
