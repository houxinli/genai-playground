from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from studio.api import create_app
from studio.config import Settings
from studio.library import Library
from studio.errors import ConflictError
from studio.reading_store import ReadingStore
from test_api import AUTH, TOKEN, API, ingest


@pytest.fixture
def pair(tmp_path):
    settings = Settings(data_dir=tmp_path, access_token=TOKEN)
    with TestClient(create_app(settings), headers=AUTH) as first, TestClient(create_app(settings), headers=AUTH) as second:
        d = ingest(first, text="\n".join(f"東京へ行きます。{i}" for i in range(126)))
        yield first, second, d, f"{API}/documents/{d['id']}"


def position(doc, index, seq=0):
    return dict(revision_id=doc["revision_id"], index=index, fraction=0.35, expected_seq=seq, finished=False)


def test_page_restore_continue_and_favorite_are_independent(pair):
    a,b,d,url = pair
    assert a.put(url+"/favorite",json={"favorite":True}).json()["index"] is None
    assert not b.get(API+"/dashboard").json()["continue_reading"]
    assert a.put(url+"/reading",json=position(d,78)).json()["seq"] == 1
    data = b.get(url+"?resume=true&limit=62").json()
    assert data["reading"]["fraction"] == 0.35 and data["reading"]["index"] == 78
    assert data["segments"][0]["index"] == 59 and data["segments"][-1]["index"] == 120
    assert b.get(API+"/dashboard").json()["continue_reading"][0]["id"] == d["id"]
    assert b.get(API+"/shelf?favorite=true&reading=reading").json()["total"] == 1
    assert a.put(url+"/reading",json=position(d,0)).status_code == 409
    assert b.put(url+"/reading",json=position(d,125,1)|{"finished":True}).status_code==200
    assert not a.get(API+"/dashboard").json()["continue_reading"]
    assert a.get(API+"/shelf?reading=finished").json()["total"]==1
    assert b.put(url+"/reading",json=position(d,0,2)).json()["finished"] is False


def test_revision_change_preserves_star_but_not_offset(pair):
    a,b,d,url=pair
    a.put(url+"/reading",json=position(d,124))
    a.put(url+"/favorite",json={"favorite":True})
    ingest(a,text="新しい版。")
    data=b.get(url+"?resume=true").json()
    assert data["reading"]["index"] is None and data["reading"]["favorite"]
    assert b.put(url+"/reading",json=position(d,0,1)).status_code==409
    assert b.put(url+"/reading",json=position(data,0,data["reading"]["seq"])).status_code==200


def test_invalid_writes_do_not_change_progress(pair):
    a,b,d,url=pair
    for delta in [{"index":126},{"index":-1},{"fraction":1.2},{"expected_seq":True},{"finished":"true"}]:
        assert a.put(url+"/reading",json=position(d,1)|delta).status_code==422
    assert b.get(url).json()["reading"]["index"] is None


def test_concurrent_writes_serialize(tmp_path):
    lib=Library(tmp_path)
    d=lib.ingest(dict(provider="local",creator_id="test",source_id="shared",title="Short",text="A\nB"))
    def write(i):
        try:
            return ReadingStore(lib).save(d["id"], **position(d,i))["seq"]
        except ConflictError:
            return "conflict"
    with ThreadPoolExecutor(2) as pool:
        assert set(pool.map(write,[0,1]))=={1,"conflict"}


def test_notebook_roundtrip_revision_and_duplicates(pair):
    a,b,d,url=pair
    payload={"revision_id":d["revision_id"],"index":64,"version_id":None}
    first=a.post(url+"/study",json=payload).json()
    assert b.post(url+"/study",json=payload).json()["id"]==first["id"]
    item=b.patch(API+"/study/"+first["id"],json={"note":"要复习","expected_seq":1}).json()
    assert item["note"]=="要复习"
    assert a.patch(API+"/study/"+first["id"],json={"note":"过期","expected_seq":1}).status_code==409
    assert a.get(API+"/study?search=复习").json()["total"]==1
    detail=b.get(url+"?offset=64&limit=1").json()
    assert detail["segments"][0]["bookmark"]["id"]==item["id"]
    assert a.patch(API+"/study/"+first["id"],json={"mastered":True,"expected_seq":2}).json()["mastered"]
    assert b.get(API+"/study?filter=learning").json()["total"]==0
    ingest(a,text="新版")
    old=b.get(API+"/study").json()["items"][0]
    assert old["stale"] and old["source"].endswith("64")
    assert b.post(url+"/study",json=payload).status_code==409
    assert b.post(API+"/study/"+item["id"]+"/remove",json={"expected_seq":3}).status_code==200
    assert not a.get(API+"/study").json()["items"]


def test_word_cannot_be_forged_and_uses_verified_snapshot(pair,monkeypatch):
    a,b,d,url=pair
    response={"tokens":[{"text":"東京","lemma":"東京","reading":"とうきょう","meaning":"东京","pos":"名词"}],
              "source":"词典","source_url":"https://example.org/dict","license_url":"https://example.org/license"}
    monkeypatch.setattr("studio.reading_store.lookup_segment",lambda root,text: response.copy())
    args={"revision_id":d["revision_id"],"index":5,"version_id":None,"word":"東京"}
    assert a.post(url+"/study",json=args|{"word":"京都"}).status_code==422
    word=a.post(url+"/study",json=args).json()
    assert word["kind"]=="word" and word["token"]["meaning"]=="东京"
    data=b.get(url+f"/lookup?revision_id={d['revision_id']}&index=5").json()
    assert data["tokens"][0]["saved"]["id"]==word["id"]
    assert b.get(API+"/study?kind=word").json()["total"]==1


def test_last_exit_write_can_overtake_its_own_pending_save_only(pair):
    a,b,d,url=pair
    def send(client, n, writer, order, seq=0):
        return client.put(url+"/reading",json=position(d,n,seq)|{"writer":writer*32, "order":order})
    assert send(a,1,"a",1).status_code==200
    assert send(a,2,"a",2).status_code==200
    assert send(a,1,"a",1).status_code==409
    assert send(b,4,"b",1,2).status_code==200
    assert send(a,5,"a",3,2).status_code==409
    assert b.get(url).json()["reading"]["index"]==4


def test_find_passage_scans_other_pages_and_does_not_move_progress(pair):
    a,b,d,url=pair
    args={"revision_id":d["revision_id"],"q":"行きます。124"}
    result=a.post(url+"/find",json=args).json()
    assert result["items"][0]["index"]==124 and result["total"]==1
    assert b.get(url).json()["reading"]["index"] is None
    assert a.post(url+"/find",json=args|{"revision_id":"0"*64}).status_code==409
    assert a.post(url+"/find",json=args|{"q":"   "}).status_code==422


def test_search_in_chinese_translation_is_pinned(pair):
    a,b,d,url=pair
    bundle=a.get(url+"/bundle").json()
    keys=("schema_version","bundle_id","document_id","revision_id","base_version_id")
    payload={k:bundle[k] for k in keys}
    payload.update(producer="fixture", translations=["这是第"+str(i)+"句。" for i in range(126)])
    vid=a.post(url+"/result",json=payload).json()["id"]
    data=b.post(url+"/find",json={"revision_id":d["revision_id"],"version_id":vid,"q":"第99句"}).json()
    assert data["total"]==1 and data["items"][0]["index"]==99 and "99" in data["items"][0]["excerpt"]


def test_note_creation_conflict_is_not_reported_as_a_save(pair):
    a,b,d,url=pair
    payload=dict(revision_id=d["revision_id"],index=7,version_id=None,note="我的理解")
    one=a.post(url+"/study",json=payload).json()
    assert b.post(url+"/study",json=payload|{"note":"不同意见"}).status_code==409
    assert b.post(url+"/study",json=payload).json()["id"]==one["id"]
    assert b.post(API+"/study",json={"search":"我的理解"}).json()["total"]==1
    assert b.post(API+"/shelf",json={"search":"庭"}).json()["total"]==1


def test_mastery_across_works_and_inflections_preserves_notes(pair, monkeypatch):
    a,b,d,url=pair
    e=ingest(a, source_id="other", text="読みます。")
    def tokens(root,text):
        return {"tokens":[{"lemma":"読む","reading":"よむ","text":"読みます" if "ます。"==text[-3:] else "読んだ",
                           "pos":"动词","meaning":"读"}]}
    monkeypatch.setattr("studio.reading_store.lookup_segment",tokens)
    def add(doc):
        word="読みます" if doc==e else "読んだ"
        res=a.post(f"{API}/documents/{doc['id']}/study",json={"revision_id":doc["revision_id"],"index":0,
                   "version_id":None,"word":word,"note":"原笔记"})
        assert res.status_code==200
        return res.json()
    first=add(d)
    pref=dict(kind="word",name="読む",reading="よむ",state="known",expected_seq=0)
    path=API+"/mastery"
    assert a.put(path,json=pref).json()["seq"]==1
    assert b.put(path,json=pref|{"state":"focus"}).status_code==409
    assert len(b.get(path).json()["items"])==1
    assert b.get(API+"/study?filter=learning").json()["total"]==0
    assert add(e)["mastered"]
    assert b.get(API+"/study?filter=mastered").json()["total"]==2
    assert b.put(path,json=pref|{"state":"normal","expected_seq":1}).status_code==200
    cards=a.get(API+"/study?filter=learning").json()["items"]
    assert len(cards)==2 and all(c["note"]=="原笔记" for c in cards)
    card=next(c for c in cards if c["id"]==first["id"])
    assert b.patch(API+"/study/"+card["id"],json={"mastered":True,"expected_seq":card["seq"]}).is_success
    assert a.get(path).json()["items"][0]["state"]=="known"
    assert a.get(API+"/study?filter=mastered").json()["total"]==2


def test_mastery_without_cards_and_grammar_undo(pair):
    a,b,_,_=pair
    path=API+"/mastery"
    body=dict(kind="grammar",name="わけではない",state="known",expected_seq=0)
    assert a.put(path,json=body).status_code==200
    assert b.put(path,json=body).json()["seq"]==1
    assert a.put(path,json=body|{"reading":"よむ"}).status_code==422
    assert a.put(path,json=body|{"name":" "}).status_code==422
    assert b.put(path,json=body|{"expected_seq":1,"state":"focus"}).json()["state"]=="focus"
    assert b.put(path,json=body|{"expected_seq":2,"state":"normal"}).json()["seq"]==3
    assert a.get(API+"/study").json()["total"]==0


def test_private_position_summaries_omit_saved_text_and_writer(pair):
    a,b,d,url=pair
    assert a.put(url+"/favorite",json={"favorite":True}).is_success
    assert b.get(API+"/reading-positions").json()["items"]==[]
    assert a.put(url+"/reading",json=position(d,39)|{"writer":"a"*32,"order":1}).is_success
    [row]=b.get(API+"/reading-positions").json()["items"]
    assert row["index"]==39 and row["document_id"]==d["id"]
    assert row["updated_at"] and row["seq"]==1
    assert set(row)=={"document_id","index","revision_id","seq","fraction","finished","updated_at"}


def test_optional_word_page_exactly_matches_source_and_accepts_second_form(pair):
    a,b,_,_=pair
    d=ingest(a,source_id="tap",text="読みました。読む。\n猫だ。")
    url=f"{API}/documents/{d['id']}"
    params=dict(revision_id=d["revision_id"],limit=1)
    assert "words" not in a.get(url+"/readings",params=params).json()["segments"][0]
    data=a.get(url+"/readings",params={**params,"with_words":True}).json()
    assert len(data["segments"])==1 and data["dictionary"]["license_url"]
    words=data["segments"][0]["words"]
    assert [w["text"] for w in words if w["lemma"]=="読む"]==["読みました","読む"]
    result=b.post(url+"/study",json={"word":"読む","index":0,"revision_id":d["revision_id"],"version_id":None})
    assert result.status_code==200
    assert result.json()["token"]["lemma"]=="読む"
