from fastapi.testclient import TestClient
from studio.api import create_app
from studio.config import Settings
from test_api import API, AUTH, TOKEN, ingest


def test_sentence_mark_bound_to_revision_and_shared_between_devices(tmp_path):
    settings = Settings(data_dir=tmp_path, access_token=TOKEN)
    url=API+"/reading-marks"
    text="🌿嫌いなわけではない。"
    with TestClient(create_app(settings),headers=AUTH) as a, TestClient(create_app(settings),headers=AUTH) as b:
        doc=ingest(a,text=text)
        mark=dict(id="a"*32,document_id=doc["id"],revision_id=doc["revision_id"],index=0,
                  start=text.index("わけ"),end=len(text)-1,kind="grammar",label="わけではない",
                  explanation="并非完全否定",note="语气委婉",changed_ms=100)
        assert a.post(url,json=mark).status_code==200
        assert a.post(url,json=mark).status_code==200
        seen=b.get(url).json()["items"]
        assert len(seen)==1 and seen[0]["quote"]=="わけではない"
        assert seen[0]["source"]==text and seen[0]["title"]==doc["title"]
        assert b.post(url,json=mark|{"mastered":True,"changed_ms":200}).json()["item"]["mastered"]
        assert a.post(url,json=mark|{"note":"过期","changed_ms":101}).json()["item"]["note"]=="语气委婉"
        assert a.get(url).json()["items"][0]["mastered"]
        assert b.post(url,json=mark|{"kind":"syntax","changed_ms":201}).status_code==409
        assert b.post(url,json=mark|{"id":"b"*32,"kind":"syntax","start":0,"end":len(text)}).is_success
        assert b.post(url,json=mark|{"id":"c"*32,"kind":"usage"}).is_success
        assert b.post(url,json=mark|{"id":"d"*32,"source":"fake"}).status_code==422
        assert b.post(url,json=mark|{"id":"d"*32,"end":300}).status_code==422
        assert len(a.get(url).json()["items"])==3
        assert b.post(url,json=mark|{"deleted":True,"changed_ms":204}).is_success
        assert a.post(url,json=mark).json()["deleted"] is True
        assert len(a.get(url).json()["items"])==2
        assert a.get(API+"/study").json()["total"]==0
        ingest(a,text="新しい内容。")
        assert b.post(url,json=mark|{"id":"d"*32}).status_code==409
        assert b.post(url,json=mark|{"id":"c"*32,"kind":"usage","mastered":True,"changed_ms":300}).is_success
        assert b.get(url).json()["items"][0]["source"]==text


def test_newer_read_wins_when_a_device_reopens_a_different_chapter(tmp_path):
    settings=Settings(data_dir=tmp_path,access_token=TOKEN)
    with TestClient(create_app(settings),headers=AUTH) as a, TestClient(create_app(settings),headers=AUTH) as b:
        docs=[ingest(a,source_id=str(i),text="君の本。\n次の行。") for i in [1,2]]
        def move(client,doc,t):
            return client.put(API+"/documents/"+doc["id"]+"/reading",json={
             "index":1,"fraction":.55,"finished":False,"revision_id":doc["revision_id"],"read_at":t,"expected_seq":0})
        assert move(a,docs[1],1700000007000).is_success
        assert move(b,docs[0],1700000001000).is_success
        rows=a.get(API+"/books").json()["items"][0]["chapters"]
        assert max(rows,key=lambda c:c["reading"]["updated_at"])["id"]==docs[1]["id"]
