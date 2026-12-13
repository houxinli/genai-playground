from studio.library import Library


def test_warm_pages_skip_unchanged_json_but_see_worker_additions_and_updates(library, source, monkeypatch):
    from studio.catalog import Catalog
    import studio.library as store

    catalog = Catalog(library)
    assert catalog.list_documents() == []
    doc = library.ingest(source)
    assert catalog.list_documents() == [doc]

    reads = []
    read_json = store.read_json

    def observe(path):
        reads.append(path)
        return read_json(path)

    monkeypatch.setattr(store, "read_json", observe)
    assert catalog.shelf({})["total"] == 1
    assert reads == []
    worker = Library(library.data_dir)
    other = worker.ingest(source | {"source_id": "21"})
    version = worker.publish(doc["id"], doc["revision_id"], ["雨", "雪"], producer="api", expected_version_id=None)
    assert catalog.shelf({}, status="translated")["items"][0]["current_version_id"] == version["id"]
    assert catalog.shelf({}, status="untranslated")["items"][0]["id"] == other["id"]
    worker.ingest(source | {"text": "雨の日"})
    assert catalog.shelf({}, status="stale")["items"][0]["id"] == doc["id"]
    reads.clear()
    assert catalog.shelf({}, offset=1, limit=1)["total"] == 2
    assert reads == []


def test_filter_before_paging_and_return_global_creators(library, source):
    from studio.catalog import Catalog

    catalog = Catalog(library)
    for number in range(21):
        library.ingest(source | {"source_id": str(number), "metadata": {"creator_name": "Hana"}})
    other = library.ingest(source | {"provider": "local", "creator_id": "22"})
    page = catalog.shelf({}, search="  hANA 小さな  ", provider="pixiv", creator="10", offset=20)
    assert (page["total_documents"], page["total"], page["offset"], page["limit"]) == (22, 21, 20, 20)
    assert len(page["items"]) == 1
    assert page["items"][0]["reading"]["index"] is None
    assert page["creators"] == [{"id": "10", "name": "Hana"}, {"id": "22", "name": "22"}]
    assert catalog.shelf({}, search=other["id"])["items"][0]["id"] == other["id"]
    assert catalog.shelf({}, search="LOCAL 20", creator="22")["total"] == 1
    assert catalog.shelf({}, provider="pixiv", creator="22")["total"] == 0


def test_resume_skips_finished_and_changed_sources_and_preserves_favorites(library, source):
    from studio.catalog import Catalog

    catalog = Catalog(library)
    old, current, done, changed = [library.ingest(source | {"source_id": str(n)}) for n in range(4)]
    readings = {
        doc["id"]: {"revision_id": doc["revision_id"], "index": 0, "fraction": .3, "seq": 7,
                    "updated_at": f"2026-12-0{i}T00:00:00Z", "finished": doc == done, "favorite": doc == changed}
        for i, doc in enumerate((old, current, done, changed), start=1)
    }
    updated = library.ingest(source | {"source_id": "3", "text": "改訂版"})
    library.publish(current["id"], current["revision_id"], ["雨", "雪"], producer="api", expected_version_id=None)
    page = catalog.shelf(readings, reading="unread", favorite=True)
    assert [doc["id"] for doc in page["continue_reading"]] == [current["id"]]
    assert [doc["id"] for doc in page["items"]] == [changed["id"]]
    reset = page["items"][0]["reading"]
    assert reset["revision_id"] == updated["revision_id"] and reset["index"] is None and reset["updated_at"] is None
    assert reset["favorite"] is True and reset["seq"] == 7
    assert catalog.shelf(readings, reading="finished")["total"] == 1
    recent = catalog.shelf(readings, reading="reading", sort="recent")
    assert [doc["id"] for doc in recent["items"]] == [current["id"], old["id"]]
    assert recent["items"][0]["reading"]["fraction"] == .3
    assert "reading" not in catalog.list_documents()[0]


def test_first_authenticated_request_does_not_reopen_every_summary(library, source, monkeypatch):
    from fastapi.testclient import TestClient
    from studio.api import create_app
    from studio.config import Settings
    import studio.library as files

    for n in range(25):
        library.ingest(source | {"source_id": str(n)})
    app = create_app(Settings(data_dir=library.data_dir, access_token="fixture"))
    with TestClient(app) as client:
        reads = []
        read_json = files.read_json

        def observed(path):
            if path.name in {"document.json", "current.json"}:
                reads.append(path)
            return read_json(path)

        monkeypatch.setattr(files, "read_json", observed)
        result = client.get("/api/v1/shelf", headers={"Authorization":"Bearer fixture"}).json()
        assert len(result["items"]) == 20 and result["total"] == 25
        assert not reads


def test_bidirectional_time_sorts_keep_unread_last(library, source):
    from studio.catalog import Catalog
    catalog = Catalog(library)
    docs = [library.ingest(source | {"source_id":str(i)}) for i in range(4)]
    records = {docs[i]["id"]: {"revision_id":docs[i]["revision_id"],"index":1,
                               "updated_at":f"2026-11-0{3-i}T00:00:00Z"} for i in range(3)}
    def ids(sort, **params):
        return [d["id"] for d in catalog.shelf(records,sort=sort,**params)["items"]]
    assert ids("updated_asc")==ids("updated")[::-1]
    assert ids("recent_asc")==[docs[i]["id"] for i in [2,1,0,3]]
    assert ids("recent")==[d["id"] for d in docs]
    assert ids("series_desc")==ids("series")[::-1]
    assert ids("recent_asc",offset=1,limit=1)==[docs[1]["id"]]
