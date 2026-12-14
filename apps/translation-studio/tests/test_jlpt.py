import json
import sqlite3

from studio.jlpt import build, evidence, lookup
from studio.reading_store import ReadingStore


def test_index_uses_only_public_word_options_and_avoids_raw_text(tmp_path):
    path=tmp_path/"exam.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE questions(paper_id,section,number,block,options,public)")
        for n, word, public, block in [(1,"断る",1,4),(2,"京都",0,2),(3,"昨日",1,6),(4,"語",1,3)]:
            db.execute("INSERT INTO questions VALUES(?,?,?,?,?,?)",
                       ("2025-12","vocabulary",n,block,json.dumps([word]),public))
    index=build(path)
    assert "断る" not in json.dumps(index,ensure_ascii=False)
    assert evidence(index, "断る")=={"paper":"2025-12","number":1}
    for word in ("京都","昨日","語","断った"):
        assert evidence(index,word) is None
    assert lookup(tmp_path)=={}


def test_expert_review_includes_existing_cards_and_mastery(library, source, monkeypatch):
    import studio.reading_store as rs
    from studio.jlpt import key
    store=ReadingStore(library)
    doc=library.ingest(source)
    word={"text":"最初","lemma":"最初","reading":"さいしょ","meaning":"起初","pos":"名词"}
    monkeypatch.setattr(rs,"lookup_segment",lambda *_: {"tokens":[word]})
    card=store.add(doc["id"],revision_id=doc["revision_id"],index=0,version_id=None,word=word["text"])
    assert not store.cards(kind="n2")["items"]
    index={key("最初"):{"paper":"2025-12","number":25}}
    monkeypatch.setattr(rs,"lookup_index",lambda *_: index)
    assert store.cards(kind="n2")["items"][0]["token"]["exam"]["number"]==25
    store.change(card["id"],card["seq"],mastered=True)
    token=store.lookup(doc["id"],doc["revision_id"],0)["tokens"][0]
    assert "familiar" not in token and token["exam"]["paper"]=="2025-12"
    assert store.cards(kind="n2",state="learning")["total"]==0
