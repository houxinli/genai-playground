import time
from fastapi.testclient import TestClient
from studio.config import Settings
from studio.api import create_app
from test_api import TOKEN,AUTH,API,ingest


def test_readings_in_existing_notebook_and_due_reviews(tmp_path):
    api=create_app(Settings(data_dir=tmp_path,access_token=TOKEN))
    with TestClient(api) as raw,TestClient(api,headers=AUTH) as c:
        assert raw.get(API+"/learning").status_code==401
        assert raw.post(API+"/learning/review",json={}).status_code==401
        doc=ingest(c,text="東京の駅に着いた。")
        data={"revision_id":doc["revision_id"],"index":0,"version_id":None,"word":"東京"}
        card=c.post(API+"/documents/"+doc["id"]+"/study",json=data).json()
        item=c.get(API+"/study").json()["items"][0]
        assert item["ruby"][0]=={"text":"東京","reading":"とうきょう"}
        assert "".join(s["text"] for s in item["ruby"])==item["source"]
        action=dict(target=card["id"],event="1"*32,at=int(time.time()*1000),rating="again",mode="quiz")
        for _ in range(2):
            assert c.post(API+"/learning/review",json=action).is_success
        study=c.get(API+"/learning").json()
        assert study["words"][0]["token"]["reading"]=="とうきょう"
        assert study["reviews"][card["id"]]["mistakes"]==1
        assert study["reviews"][card["id"]]["rating"]=="again"
        for i,r in [(2,"good"),(3,"master")]:
            assert c.post(API+"/learning/review",json=action|dict(event=str(i)*32,at=action["at"]+i,rating=r)).is_success
        assert c.get(API+"/study").json()["items"][0]["mastered"]
        assert c.post(API+"/learning/review",json=action|dict(event="4"*32,at=action["at"]-5,rating="restore")).is_success
        assert c.get(API+"/study").json()["items"][0]["mastered"]
        assert c.post(API+"/learning/review",json=action|dict(event="5"*32,target="0"*32)).status_code==404


def test_language_capture_ruby_and_automatic_reopen_preserves_notes(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path,access_token=TOKEN)),headers=AUTH) as c:
        doc=ingest(c,text="🌿雨だからといって、寒いわけではない。")
        mark=dict(id="a"*32,document_id=doc["id"],revision_id=doc["revision_id"],index=0,
                  start=3,end=18,kind="syntax",label="からといって～わけではない",concept="からといって～わけではない",
                  explanation="推论",note="笔记",changed_ms=100)
        r=c.post(API+"/reading-marks",json=mark)
        assert r.status_code==200
        assert c.post(API+"/reading-marks",json=mark|dict(automatic=True,changed_ms=105,note="")).json()["item"]["note"]=="笔记"
        row=c.get(API+"/reading-marks").json()["items"][0]
        assert "".join(x["text"] for x in row["ruby"])==row["source"]
        assert any(x["reading"]=="あめ" for x in row["ruby"])
        assert c.post(API+"/learning/review",json=dict(target=mark["id"],event="1"*32,at=12345,rating="good",mode="card")).is_success
