import time

import pytest
from fastapi.testclient import TestClient
from studio.api import create_app
from studio.codex_bridge import dispatch
from studio.config import Settings
from studio.jobs import JobQueue
from studio.library import Library
from studio.worker import Worker
from test_api import API, AUTH, TOKEN, ingest, job


@pytest.fixture()
def setup(tmp_path):
    s = Settings(data_dir=tmp_path, access_token=TOKEN)
    with TestClient(create_app(s)) as client:
        yield s, client, ingest(client)


def rpc(s, action, task=None, **extra):
    identity = {k: task[k] for k in ("job_id", "owner")} if task else {}
    return dispatch(s, {"action": action, **identity, **extra})


def assign(setup, **options):
    s, c, d = setup
    assert rpc(s, "claim") == {"ok": True, "task": None}
    payload = {"document_id": d["id"], "executor": "codex", **options}
    a = job(c, "translate", payload)
    assert a.status_code == 202, a.text
    assert job(c, "translate", payload).json()["id"] == a.json()["id"]
    assert not Worker(s).run_once()
    task = rpc(s, "claim")["task"]
    assert task["job_id"] == a.json()["id"]
    assert "lease_owner" not in c.get(f"{API}/jobs", headers=AUTH).text
    assert "lease_owner" not in c.get(f"{API}/jobs/{task['job_id']}", headers=AUTH).json()
    return task


def complete(s, task, **overrides):
    rows = [{"source": item["source"], "text": "译句" + str(item["index"]), "index": item["index"]}
            for item in task["segments"] if item["index"] in task["indices"]]
    values = {"bundle_id": task["bundle_id"], "rows": rows, "model": None,
              "title_zh": "庭院来信", "prompt_sha256": "f" * 64}
    return rpc(s, "finish", task, **(values | overrides))


def test_disabled_routes_reject_before_enqueue_and_retry(setup):
    s, c, d = setup
    for executor in ("api", "codex"):
        r = job(c, "translate", {"document_id": d["id"], "executor": executor})
        assert r.status_code == 422
    assert JobQueue(s.data_dir).list_jobs() == []
    q = JobQueue(s.data_dir)
    old = q.enqueue("translate", {"document_id": d["id"], "executor": "api"})
    q.cancel(old["id"])
    assert c.post(f"{API}/jobs/{old['id']}/retry", headers=AUTH).status_code == 422


def test_offline_pairing_and_protected_claim_channel(setup, monkeypatch):
    s, c, d = setup
    rpc(s, "claim")
    assert c.get(f"{API}/config", headers=AUTH).json()["codex_online"]
    assert c.post(f"{API}/codex/claim", headers=AUTH).status_code == 404
    later = time.time() + 400
    monkeypatch.setattr(time, "time", lambda: later)
    config = c.get(f"{API}/config", headers=AUTH).json()
    assert not config["codex_online"] and config["codex_paired"]
    assert job(c, "translate", {"document_id": d["id"], "executor": "codex"}).status_code == 202


def test_codex_full_publication_is_traceable_and_idempotent(setup):
    s,c,d = setup
    task = assign(setup)
    assert rpc(s, "heartbeat", task)["ok"]
    assert rpc(s, "progress", task, completed=1)["ok"]
    assert complete(s,task)["ok"]
    result = JobQueue(s.data_dir).get(task["job_id"])
    assert result["status"] == "succeeded" and result["completed"] == 2
    detail = c.get(f"{API}/documents/{d['id']}",headers=AUTH).json()
    assert detail["title_zh"] == "庭院来信" and len(detail["versions"]) == 1
    summary = detail["selected_version"]["provenance_summary"]
    assert summary["executors"] == ["codex"] and summary["unknown_model_segments"] == 2
    assert not complete(s,task)["ok"]
    assert Library(s.data_dir).get_document(d["id"])["current_version_id"] == result["result"]["version_id"]


@pytest.mark.parametrize("problem", ["cancel", "stale", "lease", "wrong_bundle", "wrong_source", "short", "reorder"])
def test_illegal_finish_never_publishes(setup, problem):
    s,c,d = setup
    task = assign(setup)
    args = {}
    if problem == "cancel":
        JobQueue(s.data_dir).cancel(task["job_id"])
    if problem == "stale":
        ingest(c,text="新しい版。")
    if problem == "lease":
        task["owner"] = "0" * 64
    if problem == "wrong_bundle":
        args["bundle_id"] = "0" * 64
    if problem in ("wrong_source","short","reorder"):
        rows = [{"index":x["index"],"source":x["source"],"text":"译文"} for x in task["segments"]]
        if problem == "wrong_source": rows[0]["source"]="别的段落"
        if problem == "short": rows.pop()
        if problem == "reorder": rows.reverse()
        args["rows"] = rows
    assert not complete(s,task,**args)["ok"]
    assert not Library(s.data_dir).get_summary(d["id"])["current_version_id"]


def test_partial_keeps_title_and_other_model_and_manual_edits(setup):
    s,c,d = setup
    assert complete(s,assign(setup),model="model-one")["ok"]
    lib = Library(s.data_dir)
    saved = lib.get_summary(d["id"])
    lib.edit(d["id"],0,"人工校对",saved["current_version_id"])
    patch = assign(setup,segment_indices=[1])
    assert complete(s,patch,model="model-two",title_zh="不要改标题")["ok"]
    detail = c.get(f"{API}/documents/{d['id']}",headers=AUTH).json()
    assert detail["title_zh"] == "庭院来信" and detail["segments"][0]["text"] == "人工校对"
    assert detail["selected_version"]["provenance_summary"]["manual_segments"] == 1


def test_lease_expiry_and_intervening_edit_fence_result(setup, monkeypatch):
    s,c,d = setup
    task = assign(setup)
    later = time.time() + 220
    monkeypatch.setattr(time, "time", lambda: later)
    # 普通 worker 只回收过期任务，不能接单。
    assert not Worker(s).run_once()
    replacement = rpc(s, "claim")["task"]
    assert replacement["job_id"] == task["job_id"]
    assert not complete(s,task)["ok"]
    assert complete(s,replacement)["ok"]
    lib = Library(s.data_dir)
    prior = lib.get_summary(d["id"])["current_version_id"]
    repeated = assign(setup)
    edit = lib.edit(d["id"], 0, "人工优先", prior)
    assert not complete(s,repeated)["ok"]
    assert lib.get_summary(d["id"])["current_version_id"] == edit["id"]


def test_manual_agent_results_include_declared_provenance(setup):
    s,c,d = setup
    route = f"{API}/documents/{d['id']}"
    bundle = c.get(route+"/bundle", headers=AUTH).json()
    data = {k: bundle[k] for k in ("schema_version","bundle_id","document_id","revision_id","base_version_id")}
    producer = {"name":"manual-agent", "model":"declared-model"}
    result = c.post(route+"/result", headers=AUTH, json={**data, "translations":["风","雨"],"producer":producer})
    assert result.status_code == 200
    v = Library(s.data_dir).get_version(d["id"],result.json()["id"])
    assert v["provenance"]["pipeline_status"] == "declared"
    assert len(v["provenance"]["segment_origins"]) == 2
    assert next(iter(v["provenance"]["origins"].values()))["bundle_id"] == bundle["bundle_id"]


def test_replay_normalizes_indices_and_protects_duplicate_keys(setup):
    s,c,d = setup
    assert complete(s,assign(setup))["ok"]
    payload = {"document_id":d["id"], "executor":"codex", "segment_indices":[1,0]}
    first = job(c,"translate",payload,idempotency_key="first")
    assert first.status_code==202
    assert job(c,"translate",payload,idempotency_key="first").json()["id"] == first.json()["id"]
    duplicate = job(c,"translate",payload,idempotency_key="second")
    assert duplicate.status_code == 409


def test_mixed_prompt_history_and_job_links(setup):
    from studio.codex_bridge import LEGACY_PROMPT
    from deploy.codex_worker import LEGACY_PROMPT as OLD

    assert LEGACY_PROMPT == OLD
    s,c,d=setup
    task=assign(setup)
    path=f"{API}/documents/{d['id']}/reading"
    assert c.put(path,headers=AUTH,json={"index":1,"fraction":.4,"expected_seq":0,"finished":False,
                                         "revision_id":d["revision_id"]}).status_code==200
    page=c.get(API+"/jobs",headers=AUTH).json()
    assert page["last_read"]=={"id":d["id"],"title":d["title"],"index":1}
    assert page["items"][0]["document_title"]==d["title"]
    assert complete(s,task,pipeline_version="v2",legacy_count=1)["ok"]
    library=Library(s.data_dir)
    version=library.get_summary(d["id"])["current_version_id"]
    p=library.get_version(d["id"],version)["provenance"]
    assert [p["origins"][keys[0]]["prompt_sha256"] for keys in p["segment_origins"]]==[OLD,"f"*64]
    assert p["pipeline_version"]=="v1+v2"


def test_diagnostic_includes_only_safe_location(setup):
    s,c,d=setup
    task=assign(setup)
    assert rpc(s,"fail",task,code="text",batch=1,start=0,end=1,index=1,diagnostic="private")["ok"]
    status=c.get(f"{API}/jobs/{task['job_id']}", headers=AUTH).json()
    assert status["document_title"]==d["title"]
    assert "第 1 批" in status["error"] and "第 2 段" in status["error"]
    assert "private" not in status["error"]


def test_server_quality_failure_locates_original_paragraph(setup):
    s,c,d=setup
    task=assign(setup)
    rows=[{"index":i,"text":"译文" if i==0 else "抱歉，无法翻译","source":seg["source"]}
          for i,seg in enumerate(task["segments"])]
    assert complete(s,task,rows=rows)=={"ok":False,"error":"quality","index":1}
    status=c.get(f"{API}/jobs/{task['job_id']}",headers=AUTH).json()
    assert status["status"]=="failed" and "第 2 段" in status["error"]
    assert Library(s.data_dir).get_summary(d["id"])["current_version_id"] is None
