from concurrent.futures import ThreadPoolExecutor

from studio.catalog import Catalog
from studio.jobs import JobQueue
from test_api import AUTH, API, TOKEN, client, settings, ingest


def test_catalog_groups_and_mixed_metadata(library, source):
    catalog = Catalog(library)
    def add(n, creator="10", **metadata):
        return library.ingest(source | {"creator_id": creator, "source_id": str(n), "metadata": metadata})

    add(1, series_title="冬", tags="Tokyo, 夜, 夜", published_at="2024-03-01")
    add(2, series_title="冬", tags=["ＴＯＫＹＯ", {"name":"夜景"}], published_at="2024-01-01")
    add(3, "12", series={"title":"冬", "order":2}, tags=["別"])
    add(4, "12", series={"title":"冬", "order":"1"})
    add(5, "13")
    groups = catalog.shelf({}, group="author", limit=1)["groups"]
    assert sorted(row["count"] for row in groups) == [1,2,2]
    groups = catalog.shelf({}, group="series")["groups"]
    assert len(groups) == 3
    for row in groups:
        docs = catalog.shelf({}, series=row["key"], sort="series")["items"]
        if row["key"] != "none":
            first = catalog.shelf({}, limit=1, series=row["key"], sort="series")
            assert first["sequence"] == [doc["id"] for doc in docs]
        assert [d["source_id"] for d in docs] in [["2","1"],["4","3"],["5"]]
    groups = catalog.shelf({}, group="tag", creator="10")["groups"]
    assert {row["name"].casefold(): row["count"] for row in groups} == {"tokyo": 2, "夜": 1, "夜景": 1}
    key = next(row["key"] for row in groups if row["name"]=="夜")
    assert catalog.shelf({}, tag=key, creator="10")["total"] == 1
    assert catalog.shelf({}, search="冬 tokyo")["total"] == 2
    add(1, tags="新")
    assert catalog.shelf({}, tag=key)["total"] == 0
    assert catalog.shelf({}, search="新")["total"] == 1


def test_group_routes(client):
    ingest(client, metadata={"series_title":"雨", "tags":"傘, 雨"})
    url = API + "/shelf"
    assert client.get(url+"?group=series").status_code == 401
    groups = client.post(url+"?group=series", headers=AUTH, json={"search":"傘"}).json()["groups"]
    assert groups[0]["name"] == "雨" and "segments" not in groups[0]
    assert client.get(url+"?group=unknown", headers=AUTH).status_code == 422


def test_simultaneous_codex_claims_are_bounded_and_distinct(tmp_path):
    q = JobQueue(tmp_path)
    def enqueue(doc, segment):
        return q.enqueue("translate", {"document_id": doc*64, "executor":"codex",
                          "revision_id":"d"*64, "base_version_id":"b"*64, "bundle_id":"a"*64,
                          "segment_indices":[segment]})
    a = enqueue("a",0)
    waiting = enqueue("a",1)
    b = enqueue("b",0)
    c = enqueue("c",0)
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(lambda worker: q.claim(worker,codex=True), ["first","second","third"]))
    active = {job["id"]:job["lease_owner"] for job in results if job}
    assert set(active) == {a["id"],b["id"]}
    q.fail(b["id"],active[b["id"]],"quota")
    assert q.claim("fourth",codex=True)["id"] == c["id"]
    q.fail(a["id"],active[a["id"]],"model")
    assert q.claim("fifth",codex=True)["id"] == waiting["id"]


def test_two_independent_workers_publish_overlapping_jobs(tmp_path, monkeypatch):
    from threading import Barrier
    from fastapi.testclient import TestClient
    from studio.api import create_app
    from deploy import codex_worker as worker
    from studio.codex_bridge import dispatch
    from studio.config import Settings
    from studio.library import Library

    config = Settings(data_dir=tmp_path / "data", access_token=TOKEN)
    library = Library(config.data_dir)
    with TestClient(create_app(config), headers=AUTH) as client:
        dispatch(config, {"action": "pair"})
        works = [ingest(client, source_id=str(i)) for i in range(2)]
        for doc in works:
            response = client.post(API + "/jobs", json={"kind": "translate", "payload": {
                "document_id": doc["id"], "executor": "codex"}})
            assert response.status_code == 202

    started = Barrier(2)

    def execute(_, payload, renew):
        started.wait(timeout=5)
        return {"rows": [{"index": row["index"], "src_echo": row["source"][:12],
                          "text": "中文译句" + str(row["index"])} for row in payload["segments"]],
                "title_zh": "合成作品", "names": []}

    monkeypatch.setattr(worker, "_login", lambda directory: "mock")
    monkeypatch.setattr(worker, "_rpc", lambda directory, action, **kw: dispatch(config, {"action": action, **kw}))
    monkeypatch.setattr(worker, "execute", execute)
    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(worker.run_once, [tmp_path, tmp_path])) == [0, 0]
    assert all(library.get_summary(doc["id"])["current_version_id"] for doc in works)
    assert all(job["status"] == "succeeded" for job in JobQueue(config.data_dir).list_jobs())
