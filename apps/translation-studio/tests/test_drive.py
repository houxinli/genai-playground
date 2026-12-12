import hashlib
import json

import httpx
import pytest

from studio.config import Settings
from studio.drive import DriveClient
from studio.errors import StudioError


def setup_drive(tmp_path, handler):
    path = tmp_path / "generated.txt"
    path.write_bytes(b"synthetic")
    manifest = {
        "id": "e" * 64,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "size": 9,
        "filename": path.name,
    }
    config = Settings(
        data_dir=tmp_path,
        drive_folder_id="folder_id",
        google_client_id="id",
        google_client_secret="private",
        google_refresh_token="refresh",
        google_access_token="expired",
    )
    svc = DriveClient(config, httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True))
    return svc, path, manifest, tmp_path / "uploads" / ("e" * 64 + ".json")


def test_refresh_upload_ambiguous_recovery(tmp_path):
    calls, found = [], []

    def handler(r):
        calls.append(r)
        if r.url.host == "oauth2.googleapis.com":
            assert b"refresh_token=refresh" in r.content
            return httpx.Response(200, json={"access_token": "fresh"})
        if r.headers["Authorization"] == "Bearer expired":
            return httpx.Response(401, text="private")
        assert r.headers["Authorization"] == "Bearer fresh"
        if r.method == "GET" and r.url.path.endswith("/files"):
            q = r.url.params["q"]
            assert "folder_id" in q and manifest["id"] in q and manifest["sha256"] in q
            return httpx.Response(200, json={"files": found})
        if r.url.path.endswith("/generateIds"):
            return httpx.Response(200, json={"ids": ["file"]})
        if r.method == "POST":
            meta = json.loads(r.content)
            assert (
                meta["id"] == "file"
                and meta["parents"] == ["folder_id"]
                and manifest["sha256"] in meta["appProperties"].values()
            )
            return httpx.Response(200, headers={"Location": "https://www.googleapis.com/resumable?id=abc"})
        if r.method == "PUT":
            assert r.content == b"synthetic"
            found.append({"id": "file", "name": path.name})
            raise httpx.ReadTimeout("private URL")
        if r.url.path.endswith("/file"):
            return httpx.Response(
                200,
                json={
                    "id": "file",
                    "name": path.name,
                    "size": "9",
                    "trashed": False,
                    "parents": ["folder_id"],
                    "appProperties": {"package_id": manifest["id"], "sha256": manifest["sha256"]},
                    "md5Checksum": hashlib.md5(b"synthetic").hexdigest(),
                },
            )
        pytest.fail(str(r.url))

    svc, path, manifest, receipt = setup_drive(tmp_path, handler)
    result = svc.upload(path, manifest, receipt_path=receipt)
    assert json.loads(receipt.read_text()) == result and result["file_id"] == "file"
    assert len([r for r in calls if r.method == "PUT"]) == 1
    assert "fresh" not in receipt.read_text()


@pytest.mark.parametrize("scenario", ["forged", "checksum", "local"])
def test_failure_no_receipt(tmp_path, scenario):
    def handler(r):
        assert scenario != "local" and r.url.host == "www.googleapis.com"
        if r.url.path.endswith("/generateIds"):
            return httpx.Response(200, json={"ids": ["file"]})
        if r.method == "GET":
            files = (
                [{"id": "existing", "size": "9", "md5Checksum": "wrong"}] if scenario == "checksum" else []
            )
            return httpx.Response(200, json={"files": files})
        return httpx.Response(200, headers={"Location": "https://www.googleapis.com.attacker.invalid/path"})

    svc, path, manifest, receipt = setup_drive(tmp_path, handler)
    if scenario == "local":
        path.write_bytes(b"tampered")
    with pytest.raises(StudioError):
        svc.upload(path, manifest, receipt_path=receipt)
    assert not receipt.exists()


def test_replay_conflict_uses_durable_id_despite_list_delay(tmp_path):
    allocated, created = [], []

    def handler(r):
        if r.url.path.endswith("/generateIds"):
            allocated.append(1)
            return httpx.Response(200, json={"ids": ["reserved"]})
        if r.method == "GET" and r.url.path.endswith("/files"):
            return httpx.Response(200, json={"files": []})
        if r.method == "POST":
            created.append(json.loads(r.content))
            if len(created) == 1:
                return httpx.Response(200, headers={"Location": "https://www.googleapis.com/session"})
            return httpx.Response(409)
        if r.method == "PUT":
            return httpx.Response(400)
        assert r.url.path.endswith("/files/reserved")
        return httpx.Response(
            200,
            json={
                "id": "reserved",
                "trashed": False,
                "parents": ["folder_id"],
                "size": "9",
                "md5Checksum": hashlib.md5(b"synthetic").hexdigest(),
                "appProperties": created[0]["appProperties"],
            },
        )

    svc, path, manifest, receipt = setup_drive(tmp_path, handler)
    with pytest.raises(StudioError):
        svc.upload(path, manifest, receipt_path=receipt)
    assert not receipt.exists()
    assert svc.upload(path, manifest, receipt_path=receipt)["file_id"] == "reserved"
    assert len(allocated) == 1 and [m["id"] for m in created] == ["reserved", "reserved"]


def test_concurrent_jobs_only_publish_one_cloud_object(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier, Lock

    barrier = Barrier(2)
    lock = Lock()
    allocated, creates = [], []

    def handler(r):
        if r.url.path.endswith("/generateIds"):
            with lock:
                identity = f"id_{len(allocated)}"
                allocated.append(identity)
            barrier.wait(timeout=3)
            return httpx.Response(200, json={"ids": [identity]})
        if r.method == "GET" and r.url.path.endswith("/files"):
            return httpx.Response(200, json={"files": []})
        if r.method == "POST":
            with lock:
                meta = json.loads(r.content)
                creates.append(meta["id"])
                first = len(creates) == 1
            return (
                httpx.Response(200, headers={"Location": "https://www.googleapis.com/session"})
                if first
                else httpx.Response(409)
            )
        return httpx.Response(
            200,
            json={
                "id": creates[0],
                "trashed": False,
                "parents": ["folder_id"],
                "size": "9",
                "md5Checksum": hashlib.md5(b"synthetic").hexdigest(),
                "appProperties": {"package_id": manifest["id"], "sha256": manifest["sha256"]},
            },
        )

    svc, path, manifest, receipt = setup_drive(tmp_path, handler)
    with ThreadPoolExecutor(2) as pool:
        results = list(
            pool.map(
                lambda i: svc.upload(path, manifest, receipt_path=receipt.with_name(str(i) + ".json")), [1, 2]
            )
        )
    assert len(creates) == 2 and len(set(creates)) == 1
    assert results[0]["file_id"] == results[1]["file_id"] == creates[0]


def test_receipt_requires_expected_parent_and_properties(tmp_path):
    def handler(r):
        return httpx.Response(
            200,
            json={
                "files": [
                    {
                        "id": "file",
                        "trashed": False,
                        "parents": ["elsewhere"],
                        "size": "9",
                        "md5Checksum": hashlib.md5(b"synthetic").hexdigest(),
                        "appProperties": {"package_id": manifest["id"], "sha256": manifest["sha256"]},
                    }
                ]
            },
        )

    svc, path, manifest, receipt = setup_drive(tmp_path, handler)
    with pytest.raises(StudioError):
        svc.upload(path, manifest, receipt_path=receipt)
    assert not receipt.exists()


def test_partial_upload_resumes_at_acknowledged_offset(tmp_path):
    chunks = []

    def handler(r):
        if r.url.path.endswith("/generateIds"):
            return httpx.Response(200, json={"ids": ["reserved"]})
        if r.method == "GET":
            return httpx.Response(200, json={"files": []})
        if r.method == "POST":
            return httpx.Response(200, headers={"Location": "https://www.googleapis.com/session"})
        if r.headers.get("Content-Range") == "bytes */9":
            return httpx.Response(308, headers={"Range": "bytes=0-3"})
        chunks.append(r.content)
        if len(chunks) == 1:
            raise httpx.ReadTimeout("body hidden")
        assert r.headers["Content-Range"] == "bytes 4-8/9"
        return httpx.Response(
            200,
            json={
                "id": "reserved",
                "trashed": False,
                "parents": ["folder_id"],
                "size": "9",
                "md5Checksum": hashlib.md5(b"synthetic").hexdigest(),
                "appProperties": {"package_id": manifest["id"], "sha256": manifest["sha256"]},
            },
        )

    svc, path, manifest, receipt = setup_drive(tmp_path, handler)
    assert svc.upload(path, manifest, receipt_path=receipt)["file_id"] == "reserved"
    assert chunks == [b"synthetic", b"hetic"]


def test_cancellation_between_401_and_retry_stops_remote_io(tmp_path):
    cancelled = False
    calls = []

    def handler(r):
        nonlocal cancelled
        calls.append((r.method, r.url.path))
        if r.url.path.endswith("/generateIds"):
            return httpx.Response(200, json={"ids": ["reserved"]})
        if r.url.path.endswith("/files") and r.method == "GET":
            return httpx.Response(200, json={"files": []})
        if r.url.path == "/token":
            return httpx.Response(200, json={"access_token": "fresh"})
        if r.method == "POST":
            return httpx.Response(200, headers={"Location": "https://www.googleapis.com/resume"})
        cancelled = True
        return httpx.Response(401)

    svc, path, manifest, receipt = setup_drive(tmp_path, handler)
    svc.cancelled = lambda: cancelled
    with pytest.raises(StudioError):
        svc.upload(path, manifest, receipt_path=receipt)
    assert calls.count(("PUT", "/resume")) == 1 and ("POST", "/token") not in calls
    assert not receipt.exists()


def test_409_rejects_trashed_reserved_file(tmp_path):
    def handler(r):
        if r.url.path.endswith("/generateIds"):
            return httpx.Response(200, json={"ids": ["reserved"]})
        if r.url.path.endswith("/files/reserved"):
            return httpx.Response(
                200,
                json={
                    "id": "reserved",
                    "trashed": True,
                    "parents": ["folder_id"],
                    "size": "9",
                    "md5Checksum": hashlib.md5(b"synthetic").hexdigest(),
                    "appProperties": {"package_id": manifest["id"], "sha256": manifest["sha256"]},
                },
            )
        if r.method == "GET":
            return httpx.Response(200, json={"files": []})
        return httpx.Response(409)

    svc, path, manifest, receipt = setup_drive(tmp_path, handler)
    with pytest.raises(StudioError):
        svc.upload(path, manifest, receipt_path=receipt)
    assert not receipt.exists()


def test_httpx_logging_hides_private_session(tmp_path, caplog):
    import logging

    caplog.set_level(logging.INFO, logger="httpx")

    def handler(r):
        if r.url.path.endswith("/generateIds"):
            return httpx.Response(200, json={"ids": ["reserved"]})
        if r.method == "GET":
            return httpx.Response(200, json={"files": []})
        if r.method == "POST":
            return httpx.Response(
                200, headers={"Location": "https://www.googleapis.com/session?upload_id=private-marker"}
            )
        return httpx.Response(403)

    svc, path, manifest, receipt = setup_drive(tmp_path, handler)
    with pytest.raises(StudioError):
        svc.upload(path, manifest, receipt_path=receipt)
    assert "private-marker" not in caplog.text
