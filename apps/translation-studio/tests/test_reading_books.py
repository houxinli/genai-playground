import time

import pytest
from fastapi.testclient import TestClient

from studio.api import create_app
from studio.config import Settings
from test_api import API, AUTH, TOKEN, ingest


@pytest.fixture
def web(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path, access_token=TOKEN)), headers=AUTH) as client:
        yield client


def test_book_directory_and_search(web):
    def add(sid, date, creator="a", **extra):
        return ingest(web, source_id=sid, creator_id=creator, text="本文。\n雪の朝",
                      metadata={"creator_name":"同名", "published_at": date, **extra})
    two = add("2","2020-01-01",series={"title":"旅","order":2})
    one = add("1","2021-01-01",series={"title":"旅","order":1})
    single = add("9","2018-02-01")
    other = add("3","2019-02-01")
    add("8","2018-02-01","b")
    response = web.get(API+"/books")
    assert response.status_code == 200
    books = response.json()["items"]
    assert len(books)==3
    series = next(b for b in books if b["title"]=="旅")
    assert [ch["id"] for ch in series["chapters"]]==[one["id"],two["id"]]
    assert any([ch["id"] for ch in b["chapters"]]==[single["id"],other["id"]] for b in books)
    assert "雪の朝" not in response.text
    url=API+"/books/"+series["id"]+"/find"
    result = web.post(url,json={"q":"雪の朝"}).json()
    assert [(m["id"],m["index"]) for m in result["items"]]==[(one["id"],1),(two["id"],1)]
    assert web.post(url,json={"q":" "}).status_code==422


def test_fallback_numbers_and_dates(web):
    for title,day in [("第10話",1),("第2話",2),("第1話",3)]:
        ingest(web,source_id=title,title=title,metadata={"series_title":"旅","published_at":f"2024-01-0{day}"})
    assert [ch["title"] for ch in web.get(API+"/books").json()["items"][0]["chapters"]]==["第1話","第2話","第10話"]


def test_offline_order_by_read_time_not_arrival_and_keep_conflict(web):
    doc=ingest(web)
    url=API+"/documents/"+doc["id"]+"/reading"
    now=int(time.time()*1000)-10000
    def send(t, i, writer):
        return web.put(url,json=dict(revision_id=doc["revision_id"],expected_seq=0,index=i,finished=False,
                                     fraction=.2,writer=writer*32,order=1,read_at=t))
    assert send(now,1,"a").status_code==200
    assert send(now+3000,0,"b").json()["index"]==0
    older=send(now+1000,1,"c")
    assert older.json()["index"]==0 and older.json()["conflict"]
    assert len(web.get(API+"/reading-marks").json()["history"])>=1
    assert send(now+10000000,1,"d").status_code==422


def test_marks_scope_and_tombstone(web):
    doc=ingest(web,text="🌿瞠目結舌する。")
    url=API+"/reading-marks"
    mark=dict(id="a"*32,document_id=doc["id"],revision_id=doc["revision_id"],index=0,start=1,end=5,kind="line")
    for _ in range(2):
        assert web.post(url,json=mark).status_code==200
    rows=web.get(url).json()["items"]
    assert len(rows)==1 and rows[0]["quote"]=="瞠目結舌"
    assert web.post(url,json=mark|{"end":99,"id":"b"*32}).status_code==422
    assert web.post(url,json=mark|{"deleted":True}).status_code==200
    web.post(url,json=mark)
    assert not web.get(url).json()["items"]


def test_idiom_one_word_even_without_external_dictionary(tmp_path):
    from studio.lexicon import apply_terms
    words=[{"text":"瞠目","start":1},{"text":"結","start":3},{"text":"舌","start":4}]
    merged=apply_terms("🌿瞠目結舌",words,{})
    assert [(w["text"],w["start"]) for w in merged]==[("瞠目結舌",1)]
    assert merged[0]["spoken"]=="どうもくけつぜつ"


def test_explanation_limited_to_source_and_cached(web,monkeypatch):
    from studio import close_reading as module
    calls=[]
    def generate(key,prompt):
        calls.append(prompt)
        return dict(kana="どうもくけつぜつ",sense="吃惊得说不出话。",structure="瞠目＋結舌",
                    grammar="书面用语",uncertainty="无",example="例句")
    monkeypatch.setattr(module,"generate",generate)
    monkeypatch.setenv("STUDIO_OPENAI_API_KEY","synthetic-key")
    d=ingest(web,text="🌿瞠目結舌する。\nPRIVATE_OTHER_PARAGRAPH")
    url=API+"/documents/"+d["id"]+"/explain"
    payload={"revision_id":d["revision_id"],"index":0,"start":1,"end":5}
    assert web.post(url,json=payload|{"end":999}).status_code==422
    assert web.post(url,json=payload|{"prompt":"outside"}).status_code==422
    assert web.post(url,json=payload).json()["kana"]=="どうもくけつぜつ"
    assert web.post(url,json=payload).json()["cached"]
    assert len(calls)==1 and "PRIVATE_OTHER_PARAGRAPH" not in str(calls)
    assert "瞠目結舌" in str(calls)

def test_dictionary_compounds_need_unique_reading(tmp_path):
    import sqlite3
    from studio.lexicon import tap_words
    with sqlite3.connect(tmp_path/"lexicon.sqlite3") as db:
        db.execute("CREATE TABLE words(term,kana,pos,meaning,priority)")
        db.execute("INSERT INTO words VALUES('青空教室','あおぞらきょうしつ','名詞','露天教室',1)")
        db.execute("INSERT INTO words VALUES('古本市場','ふるほんいちば','名詞','旧书交易市场',1)")
        db.execute("INSERT INTO words VALUES('古本市場','ふるほんしじょう','名詞','旧书市场',1)")
    tokens = tap_words(tmp_path,["青空教室。古本市場。"])[0]
    assert tokens[0]["text"] == "青空教室" and tokens[0]["spoken"]=="あおぞらきょうしつ"
    assert not any(t.get("gloss_kind")=="compound" and t["text"]=="古本市場" for t in tokens)


def test_idiom_ruby_and_tap_agree(tmp_path):
    from studio.lexicon import add_tap_words
    from studio.readings import ReadingService
    source = dict(id="r",title="雨",segments=[dict(index=0,source="彼は瞠目結舌した。")])
    page = add_tap_words(tmp_path,source,ReadingService().page(source,0,1),frozenset())
    row = page["segments"][0]
    assert {"text":"瞠目結舌","reading":"どうもくけつぜつ"} in row["spans"]
    assert "".join(x["text"] for x in row["spans"])=="彼は瞠目結舌した。"
