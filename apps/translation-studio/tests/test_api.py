from importlib import import_module
from urllib.parse import quote

import httpx
import pytest
from fastapi.testclient import TestClient

from studio.config import Settings
from studio.worker import Worker

API = "/api/v1"
TOKEN = "synthetic-studio-access"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
UNKNOWN = "0" * 64


@pytest.fixture
def settings(tmp_path):
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    return Settings(
        data_dir=tmp_path / "studio", import_roots=[legacy], access_token=TOKEN,
        llm_model="fixture/model", llm_api_key="synthetic-model-access",
    )


@pytest.fixture
def client(settings):
    create_app = import_module("studio.api").create_app
    with TestClient(create_app(settings)) as raw:
        yield raw


def ingest(client, **changes):
    source = {
        "provider": "local", "creator_id": "fixture", "source_id": "story",
        "title": "庭の手紙", "text": "庭に手紙がある。\n風が吹く。",
    } | changes
    response = client.post(f"{API}/documents", json=source, headers=AUTH)
    assert response.status_code == 201, response.text
    return response.json()


def job(client, kind, payload, **extra):
    return client.post(f"{API}/jobs", headers=AUTH, json={"kind": kind, "payload": payload} | extra)


def test_auth_covers_reads_writes_downloads_and_openapi(client, settings):
    health = client.get("/health")
    assert health.json() == {"ok": True}
    assert "no-store" in health.headers["cache-control"]
    assert client.get("/").status_code == 200
    assert client.get("/assets/app.js").status_code == 200
    routes = client.get(f"{API}/openapi.json", headers=AUTH).json()["paths"]
    for route, entries in routes.items():
        for method in entries:
            response = client.request(method, route.replace("{document_id}", UNKNOWN)
                                      .replace("{job_id}", UNKNOWN).replace("{package_id}", UNKNOWN))
            if route.startswith(API):
                assert response.status_code == 401, (method, route)
                assert response.headers["www-authenticate"] == "Bearer"
    assert client.get(f"{API}/openapi.json").status_code == 401
    assert client.get(f"{API}/config", headers={"Authorization": "Bearer wrong"}).status_code == 401
    config = client.get(f"{API}/config", headers=AUTH)
    assert config.json() == {
        "llm_configured": True, "drive_configured": False, "pixiv_configured": False,
        "fanbox_configured": False, "model": "fixture/model",
    }
    assert all(secret not in config.text for secret in (str(settings.data_dir), TOKEN, settings.llm_api_key))


def test_requires_token_before_opening_data(tmp_path):
    create_app = import_module("studio.api").create_app
    with pytest.raises(ValueError, match="STUDIO_ACCESS_TOKEN"):
        create_app(Settings(data_dir=tmp_path / "never-created"))
    assert not (tmp_path / "never-created").exists()


@pytest.mark.parametrize("verb,path,body", [
    ("post", "documents", {"text": "private-input-marker"}),
    ("post", "jobs", {"kind": "arbitrary", "payload": {}}),
    ("post", "jobs", {"kind": "translate", "payload": {"document_id": UNKNOWN, "model": "x" * 257}}),
    ("post", "jobs", {"kind": "download", "payload": {"provider": "pixiv", "creator_id": "a", "token": "secret"}}),
    ("post", "imports/preview", {"root_id": "0", "relative_path": "../elsewhere"}),
    ("post", "imports", {"root_id": "0", "relative_path": "/absolute"}),
    ("post", "jobs", {"kind": "import", "payload": {"root_id": "0", "relative_path": "../elsewhere"}}),
    ("put", "glossary", {"items": [{"source": "", "target": "a", "scope": "global"}]}),
])
def test_validation_is_safe_and_never_queues_invalid_input(client, verb, path, body):
    response = client.request(verb, f"{API}/{path}", json=body, headers=AUTH)
    assert response.status_code == 422, response.text
    assert isinstance(response.json()["detail"], str)
    assert "private-input-marker" not in response.text
    assert client.get(f"{API}/jobs", headers=AUTH).json()["items"] == []


def test_body_limit_covers_streams_without_content_length(client):
    def stream():
        chunk = b"x" * (1024 * 1024)
        for _ in range(21):
            yield chunk

    response = client.post(f"{API}/documents", content=stream(), headers=AUTH)
    assert response.status_code == 413
    assert client.post(f"{API}/documents", content=b"{}", headers=AUTH | {
        "Content-Length": str(21 * 1024 * 1024),
    }).status_code == 413


def test_unknown_resources_return_404(client):
    for path in (f"documents/{UNKNOWN}", f"jobs/{UNKNOWN}", f"jobs/{UNKNOWN}/events",
                 f"packages/{UNKNOWN}/download"):
        assert client.get(f"{API}/{path}", headers=AUTH).status_code == 404
    assert job(client, "translate", {"document_id": UNKNOWN}).status_code == 404


def test_import_preview_never_reads_symlink_or_writes_a_report(client, settings, tmp_path):
    forbidden = tmp_path / "outside.txt"
    forbidden.write_text("outside text")
    (settings.import_roots[0] / "link.txt").symlink_to(forbidden)
    response = client.post(f"{API}/imports/preview", json={"root_id": "0", "relative_path": "link.txt"}, headers=AUTH)
    assert response.status_code == 422
    assert "outside" not in response.text
    assert client.get(f"{API}/imports", headers=AUTH).json()["items"] == []


def test_queue_freezes_source_and_version_and_rejects_client_model(client, settings):
    document = ingest(client)
    translate = {"document_id": document["id"]}
    assert job(client, "translate", translate | {"model": "unconfigured/model"}).status_code == 422
    queued = job(client, "translate", translate, idempotency_key="same")
    assert queued.status_code == 202
    entry = queued.json()
    assert entry["payload"] == translate | {
        "revision_id": document["revision_id"], "base_version_id": None, "model": "fixture/model",
    }
    assert job(client, "translate", translate, idempotency_key="same").json()["id"] == entry["id"]
    ingest(client, text="改稿。")

    def unexpected(_):
        pytest.fail("a stale task must fail before calling the model")

    with httpx.Client(transport=httpx.MockTransport(unexpected)) as http:
        assert Worker(settings, client=http).run_once()
    completed = client.get(f"{API}/jobs/{entry['id']}", headers=AUTH).json()
    assert completed["status"] == "failed"
    assert client.get(f"{API}/documents/{document['id']}", headers=AUTH).json()["current_version_id"] is None


def test_full_workflow_preview_ingest_agent_edit_restore_and_package(client, settings):
    original = "窓の外は晴れ。\n庭には花がある。"
    legacy = settings.import_roots[0] / "synthetic.txt"
    legacy.write_text(original)
    for route, status in [("import-roots", 200), ("dashboard", 200)]:
        assert client.get(f"{API}/{route}", headers=AUTH).status_code == status
    scope = {"root_id": "0", "relative_path": "synthetic.txt"}
    preview = client.post(f"{API}/imports/preview", json=scope, headers=AUTH)
    assert preview.json()["documents"] == 1
    assert client.get(f"{API}/documents", headers=AUTH).json()["items"] == []
    queued = client.post(f"{API}/imports", json=scope, headers=AUTH)
    assert queued.status_code == 202
    worker = Worker(settings)
    assert worker.run_once()
    reports = client.get(f"{API}/imports", headers=AUTH).json()["items"]
    assert reports[0]["documents"] == 1
    assert legacy.read_text() == original

    imported, = client.get(f"{API}/documents?limit=1", headers=AUTH).json()["items"]
    route = f"{API}/documents/{imported['id']}"
    detail = client.get(route + "?offset=1&limit=1", headers=AUTH).json()
    assert [(s["index"], s["text"]) for s in detail["segments"]] == [(1, None)]
    assert detail["segment_count"] == 2

    rules = [{"source": "庭", "target": "庭院", "scope": "creator", "creator_id": imported["creator_id"],
              "provider": "local", "legacy": {"entity_id": "old-term"}}]
    glossary = client.get(f"{API}/glossary", headers=AUTH).json()
    assert client.put(f"{API}/glossary", json={
        "items": rules, "expected_revision_id": glossary["revision_id"],
    }, headers=AUTH).json()["items"] == rules
    bundle = client.get(route + "/bundle", headers=AUTH).json()
    assert bundle["glossary"] == rules
    agent_result = {key: bundle[key] for key in (
        "schema_version", "bundle_id", "document_id", "revision_id", "base_version_id",
    )} | {"translations": ["窗外天晴。", "庭院里有花。"], "producer": "fixture-agent"}
    assert client.post(route + "/result", json=agent_result | {"document_id": UNKNOWN}, headers=AUTH).status_code == 422
    published = client.post(route + "/result", json=agent_result, headers=AUTH)
    assert published.status_code == 200, published.text
    first = published.json()["id"]

    change = {"text": "窗外是晴天。", "expected_version_id": first}
    edited = client.patch(route + "/segments/0", json=change, headers=AUTH)
    assert edited.status_code == 200, edited.text
    assert edited.json()["translations"][0] == change["text"]
    assert client.patch(route + "/segments/1", json=change, headers=AUTH).status_code == 409
    assert client.get(route + "/versions/" + first, headers=AUTH).json()["segments"][0]["text"] == "窗外天晴。"
    restored = client.post(route + "/restore", json={
        "version_id": first, "expected_version_id": edited.json()["id"],
    }, headers=AUTH)
    assert restored.status_code == 200
    assert client.get(route, headers=AUTH).json()["current_version_id"] == first

    spec = {"document_ids": [imported["id"]], "variant": "bilingual", "format": "txt", "title": "庭院练习"}
    package = job(client, "package", spec)
    assert package.status_code == 202
    package_id = package.json()["id"]
    assert client.post(f"{API}/jobs/{package_id}/cancel", headers=AUTH).json()["status"] == "cancelled"
    assert client.post(f"{API}/jobs/{package_id}/retry", headers=AUTH).json()["status"] == "queued"
    assert worker.run_once()
    assert client.get(f"{API}/jobs/{package_id}", headers=AUTH).json()["status"] == "succeeded"
    assert len(client.get(f"{API}/jobs/{package_id}/events", headers=AUTH).json()["items"]) >= 4
    instance, = client.get(f"{API}/packages", headers=AUTH).json()["items"]
    assert instance["documents"][0]["version_id"] == first
    file_url = f"{API}/packages/{package_id}/download"
    assert client.get(file_url).status_code == 401
    download = client.get(file_url, headers=AUTH)
    assert download.status_code == 200
    assert quote("庭院练习") in download.headers["content-disposition"]
    assert "窗外天晴。" in download.text and "窓の外は晴れ。" in download.text
    assert client.get(f"{API}/uploads", headers=AUTH).json()["items"] == []


def test_translate_request_retry_keeps_original_binding_after_current_advances(client, settings):
    work = ingest(client)
    payload = {"document_id": work["id"]}
    queued = job(client, "translate", payload, idempotency_key="original")
    assert queued.status_code == 202
    original = queued.json()

    def model(request):
        assert request.url.path == "/api/v1/chat/completions"
        return httpx.Response(200, json={"choices": [{"message": {"content": "合成测试译文。"}}]})

    with httpx.Client(transport=httpx.MockTransport(model)) as http:
        worker = Worker(settings, client=http)
        assert worker.run_once()
        changed = client.get(f"{API}/documents/{work['id']}", headers=AUTH).json()
        assert changed["current_version_id"]
        reissued = job(client, "translate", payload, idempotency_key="original")
        assert reissued.status_code == 202
        assert reissued.json()["id"] == original["id"]
        assert reissued.json()["payload"] == original["payload"]
        assert job(client, "translate", payload | {"segment_indices": [0]}, idempotency_key="original").status_code == 409
        directed = job(client, "translate", payload | {
            "revision_id": work["revision_id"], "base_version_id": changed["current_version_id"],
            "segment_indices": [0],
        })
        assert directed.status_code == 202
        assert worker.run_once()
        assert client.get(f"{API}/jobs/{directed.json()['id']}", headers=AUTH).json()["status"] == "succeeded"


def test_prefix_scope_keeps_private_endpoints_authenticated(settings):
    create_app = import_module("studio.api").create_app
    with TestClient(create_app(settings), root_path="/translation") as client:
        assert client.get("/translation/").status_code == 200
        assert client.get("/translation/assets/app.js").status_code == 200
        assert client.get("/translation/api/v1/documents").status_code == 401
        assert client.get("/translation/api/v1/documents", headers=AUTH).status_code == 200


def test_glossary_stale_editor_cannot_drop_worker_merge(client, settings):
    from studio.library import Library

    admin = Library(settings.data_dir)
    first = {"source": "庭", "target": "院子", "scope": "global"}
    added = {"source": "花", "target": "花朵", "scope": "global"}
    admin.set_glossary([first])
    editor = client.get(f"{API}/glossary", headers=AUTH).json()
    assert admin.merge_legacy_glossary([added], persist=True) == ["added"]
    new_items = [first | {"target": "庭院"}]
    stale = client.put(f"{API}/glossary", json={
        "items": new_items, "expected_revision_id": editor["revision_id"],
    }, headers=AUTH)
    assert stale.status_code == 409
    current = client.get(f"{API}/glossary", headers=AUTH).json()
    assert current["items"] == [first, added]
    assert current["revision_id"] != editor["revision_id"]
    assert client.put(f"{API}/glossary", json={"items": new_items}, headers=AUTH).status_code == 422
    saved = client.put(f"{API}/glossary", json={
        "items": new_items + [added], "expected_revision_id": current["revision_id"],
    }, headers=AUTH)
    assert saved.status_code == 200
    assert saved.json()["items"] == new_items + [added]
    assert saved.json()["revision_id"] != current["revision_id"]
