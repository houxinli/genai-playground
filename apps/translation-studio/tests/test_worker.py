import hashlib

import httpx

from studio.config import Settings
from studio.migration import LegacyImporter
from studio.worker import Worker


def test_import_translate_package_upload(tmp_path):
    root = tmp_path / "input"
    root.mkdir()
    (root / "chapter.txt").write_text("合成一\n合成二")
    cfg = Settings(
        data_dir=tmp_path / "studio",
        import_roots=[root],
        llm_model="model",
        llm_api_key="secret",
        google_access_token="secret",
        drive_folder_id="folder",
    )

    def handler(r):
        if r.url.path.endswith("/chat/completions"):
            return httpx.Response(200, json={"choices": [{"message": {"content": "译句"}}]})
        if r.url.path.endswith("/generateIds"):
            return httpx.Response(200, json={"ids": ["remote"]})
        if r.method == "GET":
            return httpx.Response(200, json={"files": []})
        if r.method == "POST":
            import json

            handler.props = json.loads(r.content)["appProperties"]
            return httpx.Response(200, headers={"Location": "https://www.googleapis.com/upload/session"})
        return httpx.Response(
            200,
            json={
                "id": "remote",
                "trashed": False,
                "parents": ["folder"],
                "appProperties": handler.props,
                "md5Checksum": hashlib.md5(r.content).hexdigest(),
                "size": str(len(r.content)),
            },
        )

    worker = Worker(cfg, client=httpx.Client(transport=httpx.MockTransport(handler)))

    def job(kind, payload):
        j = worker.queue.enqueue(kind, payload)
        assert worker.run_once()
        done = worker.queue.get(j["id"])
        assert done["status"] == "succeeded", done["error"]
        return done["result"]

    root_entry, = LegacyImporter(worker.library, cfg.import_roots).list_roots()
    job("import", {"root_id": root_entry["id"], "relative_path": "chapter.txt"})
    (doc,) = worker.library.list_documents()
    job("translate", {"document_id": doc["id"], "base_version_id": None, "revision_id": doc["revision_id"]})
    pkg = job("package", {"document_ids": [doc["id"]], "format": "txt", "variant": "zh", "title": "合成"})
    assert job("upload", {"package_id": pkg["id"]})["file_id"] == "remote"
    assert not worker.run_once()


def test_cancel_during_request_prevents_checkpoint_and_publication(tmp_path):
    def handler(r):
        worker.queue.cancel(job["id"])
        return httpx.Response(200, json={"choices": [{"message": {"content": "迟到"}}]})

    cfg = Settings(data_dir=tmp_path, llm_model="test", llm_api_key="secret")
    worker = Worker(cfg, client=httpx.Client(transport=httpx.MockTransport(handler)))
    doc = worker.library.ingest(
        {"provider": "local", "creator_id": "me", "source_id": "1", "title": "一", "text": "一"}
    )
    job = worker.queue.enqueue("translate", {"document_id": doc["id"]})
    assert worker.run_once()
    assert worker.queue.get(job["id"])["status"] == "cancelled"
    assert worker.library.get_document(doc["id"])["current_version_id"] is None


def test_heartbeat_renews_during_http_wait(tmp_path):
    import time

    def handler(r):
        time.sleep(0.3)
        assert worker.queue.claim("other", 1) is None
        return httpx.Response(200, json={"choices": [{"message": {"content": "译"}}]})

    cfg = Settings(data_dir=tmp_path, llm_model="test", llm_api_key="secret")
    worker = Worker(cfg, client=httpx.Client(transport=httpx.MockTransport(handler)))
    worker.lease_seconds = 0.15
    doc = worker.library.ingest(
        {"provider": "local", "creator_id": "me", "source_id": "1", "title": "一", "text": "一"}
    )
    job = worker.queue.enqueue("translate", {"document_id": doc["id"]})
    assert worker.run_once() and worker.queue.get(job["id"])["status"] == "succeeded"


def test_expired_worker_cannot_commit_after_takeover(tmp_path, monkeypatch):
    import json
    import time

    def handler(request):
        later = time.time() + 120
        monkeypatch.setattr("studio.jobs.time.time", lambda: later)
        assert worker.queue.claim("replacement")["id"] == job["id"]
        return httpx.Response(200, json={"choices": [{"message": {"content": "迟到"}}]})

    cfg = Settings(data_dir=tmp_path, llm_model="test", llm_api_key="private")
    worker = Worker(cfg, client=httpx.Client(transport=httpx.MockTransport(handler)))
    doc = worker.library.ingest(
        {"provider": "local", "creator_id": "me", "source_id": "1", "title": "一", "text": "一"}
    )
    job = worker.queue.enqueue("translate", {"document_id": doc["id"]})
    assert worker.run_once()
    assert worker.queue.get(job["id"])["lease_owner"] == "replacement"
    assert worker.library.get_document(doc["id"])["current_version_id"] is None
    checkpoint = tmp_path / "runs" / job["id"] / "checkpoint.json"
    assert json.loads(checkpoint.read_text())["completed"] == {}


def test_partial_download_replay_and_new_source_revision(tmp_path):
    text = "合成一"

    def handler(request):
        if request.url.path == "/post.listCreator":
            return httpx.Response(200, json={"body": {"items": [{"id": "1"}, {"id": "2"}]}})
        n = request.url.params["postId"]
        return httpx.Response(
            200,
            json={
                "body": {
                    "id": n,
                    "type": "text",
                    "title": "合成",
                    "creatorId": "example",
                    "body": {"text": text if n == "1" else ""},
                }
            },
        )

    worker = Worker(
        Settings(data_dir=tmp_path, fanbox_session_id="private"),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    def download():
        job = worker.queue.enqueue("download", {"provider": "fanbox", "creator_id": "example", "limit": 2})
        assert worker.run_once()
        result = worker.queue.get(job["id"])["result"]
        assert result["documents"] == 1 and result["failures"][0]["source_id"] == "2"
        (doc,) = worker.library.list_documents()
        return doc

    first = download()
    assert download()["revision_id"] == first["revision_id"]
    text = "合成二"
    latest = download()
    assert latest["id"] == first["id"] and latest["revision_id"] != first["revision_id"]


def test_waiting_for_document_lock_keeps_queue_available(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor, wait
    from contextlib import contextmanager
    from threading import Event
    from studio import library as library_module
    from studio.storage import file_lock

    cfg = Settings(data_dir=tmp_path, llm_model="model", llm_api_key="private")
    transport = httpx.MockTransport(
        lambda r: httpx.Response(200, json={"choices": [{"message": {"content": "译"}}]})
    )
    worker = Worker(cfg, client=httpx.Client(transport=transport))
    doc = worker.library.ingest(
        {"provider": "local", "creator_id": "me", "source_id": "1", "title": "一", "text": "一"}
    )
    q = worker.queue
    j = q.enqueue("translate", {"document_id": doc["id"]})
    q.claim("peer")
    translating = q.enqueue("translate", {"document_id": doc["id"]})
    waiting = Event()

    @contextmanager
    def observed_lock(path):
        waiting.set()
        with file_lock(path):
            yield

    monkeypatch.setattr(library_module, "file_lock", observed_lock)
    with ThreadPoolExecutor(3) as pool:
        with file_lock(tmp_path / "library" / doc["id"] / ".lock"):
            running = pool.submit(worker.run_once)
            assert waiting.wait(2)
            unrelated = [
                pool.submit(q.heartbeat, j["id"], "peer"),
                pool.submit(q.enqueue, "upload", {"package_id": "a" * 64}),
            ]
            done, _ = wait(unrelated, timeout=0.8)
        assert len(done) == 2
        for future in unrelated:
            future.result()
        assert running.result() and q.get(translating["id"])["status"] == "succeeded"


def test_pre_binding_persisted_import_never_guesses_root_on_retry(tmp_path):
    import apsw

    root = tmp_path / "legacy"
    root.mkdir()
    (root / "story.txt").write_text("原定目录无法确定。")
    worker = Worker(Settings(data_dir=tmp_path / "studio", import_roots=[root]))
    bound, = LegacyImporter(worker.library, [root]).list_roots()
    queued = worker.queue.enqueue("import", {"root_id": bound["id"]})
    with apsw.Connection(str(worker.settings.data_dir / "runtime.sqlite3")) as db:
        db.execute("UPDATE jobs SET payload=? WHERE id=?", ('{"root_id":"0"}', queued["id"]))
    for attempt in range(2):
        if attempt:
            worker.queue.retry(queued["id"])
        assert worker.run_once()
        done = worker.queue.get(queued["id"])
        assert done["status"] == "failed" and "预检" in done["error"]
        assert worker.library.list_documents() == []
