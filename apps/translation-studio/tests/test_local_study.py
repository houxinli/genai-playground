from concurrent.futures import ThreadPoolExecutor
import time

import pytest
from fastapi.testclient import TestClient

from studio import close_reading
from studio.api import create_app
from studio.config import Settings
from studio.library import Library
from studio.reading_store import ReadingStore
from test_api import API, AUTH, TOKEN, ingest


@pytest.fixture
def selection(tmp_path,monkeypatch):
    monkeypatch.delenv("STUDIO_OPENAI_API_KEY",raising=False)
    monkeypatch.delenv("STUDIO_OPENAI_KEY_FILE",raising=False)
    with TestClient(create_app(Settings(data_dir=tmp_path,access_token=TOKEN)),headers=AUTH) as client:
        doc=ingest(client,text="前"*200+"瞠目結舌"+"後"*200+"\nprivate")
        data={"revision_id":doc["revision_id"],"index":0,"start":200,"end":204}
        yield client,API+"/documents/"+doc["id"]+"/explain",data,ReadingStore(Library(tmp_path))


def test_offline_does_not_consume_quota(selection):
    client,url,data,store=selection
    reply=client.post(url,json=data)
    assert reply.status_code==422 and "Mac" in reply.json()["detail"]
    with store.db() as db:
        assert not list(db.execute("SELECT * FROM reading_requests"))


def test_mac_requested_selection_only_once_and_result_cached(selection):
    from studio.reading_session import check_in, take, finish
    client,url,data,store=selection
    check_in(store)
    assert take(store) is None
    with ThreadPoolExecutor(max_workers=1) as pool:
        job=pool.submit(client.post,url,json=data)
        for _ in range(60):
            task=take(store)
            if task or job.done():break
            time.sleep(.025)
        assert task and take(store) is None
        assert task["selection"]=={"选区":"瞠目結舌","前文":"前"*120,"后文":"後"*120}
        response={k:"说明" for k in close_reading.FIELDS}
        response["kana"]="どうもくけつぜつ"
        finish(store,task,{"answer":response})
        assert job.result().json()["kana"]==response["kana"]
    assert client.post(url,json=data).json()["cached"] is True
    assert take(store) is None
    with store.db() as db:
        assert len(list(db.execute("SELECT * FROM reading_requests")))==1


def test_local_client_fixed_fields_limit_and_error_sanitizing(tmp_path):
    from deploy import local_study
    sent=[]
    task={"selection":{"选区":"本","前文":"","后文":""}}
    def generate(key,selection):
        sent.append(selection)
        raise RuntimeError("sensitive-data")
    assert local_study.respond(tmp_path,task,"example",generate)["error"]=="generation"
    assert len(sent)==1
    for value in ({"选区":"x"*1201,"前文":"","后文":""},{"instructions":"other"}):
        assert local_study.respond(tmp_path,{"selection":value},"example",generate)["error"]=="invalid"
    assert len(sent)==1

def test_private_mac_installation_no_key_in_plist(tmp_path,monkeypatch):
    from pathlib import Path
    import plistlib
    from deploy.install_local_study import stage
    ssh=tmp_path/"vps_ssh.sh"
    ssh.write_text("exit 0")
    monkeypatch.setenv("OPENAI_API_KEY","sk-proj-"+"x"*40)
    root,plist=stage(tmp_path,Path("/usr/bin/python3"),ssh)
    assert root.stat().st_mode & 0o777 == 0o700
    assert (root/"openai").stat().st_mode & 0o777 == 0o600
    assert (root/"studio"/"reading_model.py").is_file()
    assert "sk-proj-" not in plist.read_text()
    assert plistlib.loads(plist.read_bytes())["ProgramArguments"][-1].endswith("local_study.py")
    monkeypatch.setenv("OPENAI_API_KEY","sk-proj-"+"y"*40)
    with pytest.raises(ValueError):
        stage(tmp_path,Path("/usr/bin/python3"),ssh)
