"""以稳定的来源和作者为界组织整书。目录只包含轻量元数据。"""
import json
import re
import unicodedata
from collections import defaultdict
from math import isfinite
from typing import Literal

from pydantic import Field

from .api_models import Input, ObjectID
from .catalog import reading_for
from .errors import ConflictError, NotFoundError, ValidationError
from .storage import digest_json, utc_now


def title_number(title):
    hit = re.search(r"(?:第\s*|[#＃]\s*|^\s*)(\d{1,5})(?=\s*[話章回編節巻幕]|[.、:：\s]|$)",
                    unicodedata.normalize("NFKC", title))
    return int(hit[1]) if hit else None


def directory(catalog, store):
    docs, index = catalog._snapshot()
    readings = store.all()
    groups = defaultdict(list)
    for doc in docs:
        info = index[doc["revision_id"]]
        groups[(info["author"]["key"], info["series"]["key"])].append((doc, info))
    items = []
    for (author, series), rows in groups.items():
        def ordinal(row):
            doc, info = row
            if series == "none":
                return None
            return info["number"] if info["number"] is not None else title_number(doc["title"])

        numbers = [ordinal(r) for r in rows]
        numbered = None not in numbers and len(numbers) == len(set(numbers))
        rows.sort(key=lambda r: (ordinal(r) if numbered else 0, r[1]["published"],
                                 r[0]["source_id"].zfill(24), r[0]["id"]))
        first, info = rows[0]
        name = info["author"]["name"]
        title = info["series"]["name"] if series != "none" else (
            first["title"] if len(rows) == 1 else name + " · 短篇集")
        chapters = []
        for d, meta in rows:
            ch = {k:d[k] for k in ("id","revision_id","title","segment_count")}
            ch.update(version_id=None if d["stale"] else d["current_version_id"],
                      published=meta["published"] if isfinite(meta["published"]) else None,
                      reading=reading_for(d, readings.get(d["id"])))
            chapters.append(ch)
        items.append(dict(id=digest_json([author,series]), creator_name=name, title=title,
                          filters={"author":author,"series":series,"sort":"series"},
                          order="number" if numbered else "published", chapters=chapters))
    return sorted(items, key=lambda book:(book["title"],book["id"]))


class BookQuery(Input):
    q: str = Field(min_length=1,max_length=100)
    offset: int = Field(default=0,ge=0,lt=2**31)


def search(catalog, store, book_id, query):
    needle = query.q.strip().casefold()
    if not needle:
        raise ValidationError("请输入要查找的内容。")
    book = next((b for b in directory(catalog, store) if b["id"] == book_id), None)
    if not book:
        raise NotFoundError("书目已变化，请重新打开。")
    items = []
    total = 0
    for chapter in book["chapters"]:
        doc = store.library.get_document(chapter["id"])
        for seg in doc["segments"]:
            for text in (seg["source"], seg["text"] or ""):
                start = text.casefold().find(needle)
                if start < 0:
                    continue
                if query.offset <= total < query.offset + 20:
                    items.append(dict(id=doc["id"], revision_id=doc["revision_id"], index=seg["index"],
                                      excerpt=text[max(0,start-18):start+len(needle)+28]))
                total += 1
                break
    return {"items": items, "total": total}


class Selection(Input):
    revision_id: ObjectID
    index: int = Field(ge=0,lt=2**31)
    start: int = Field(ge=0,lt=2**31)
    end: int = Field(ge=0,lt=2**31)


class Mark(Selection):
    id: str = Field(pattern=r"^[0-9a-f]{32}$")
    document_id: ObjectID
    kind: Literal["bookmark","line","grammar","usage","syntax"]
    label: str = Field(default="", max_length=120)
    concept: str = Field(default="", max_length=120)
    automatic: bool = False
    explanation: str = Field(default="", max_length=3000)
    note: str = Field(default="", max_length=1600)
    mastered: bool = False
    changed_ms: int = Field(default=0, ge=0, lt=2**53)
    deleted: bool = False


def selected(store, doc_id, value):
    store._check(doc_id, value.revision_id, value.index)
    source = store.library.get_revision(doc_id, value.revision_id)["segments"][value.index]["source"]
    if not 0 <= value.start < value.end <= len(source) or value.end-value.start > 1200:
        raise ValidationError("请在同一段选择 1 到 1200 个字。")
    if not source[value.start:value.end].strip():
        raise ValidationError("所选内容为空。")
    return source


_BOUND = ("id", "document_id", "revision_id", "index", "start", "end", "kind")
STUDY_KINDS = ("grammar", "usage", "syntax")


def update_mark(store, value):
    language = value.kind in STUDY_KINDS
    if language and not value.changed_ms:
        raise ValidationError("学习标注需要记录修改时间。")
    fields = value.model_dump(exclude={"deleted","automatic"}) if language else value.model_dump(include=set(_BOUND))
    with store.db(True) as db:
        existing = db.execute("SELECT body,deleted FROM book_marks WHERE id=?", (value.id,)).fetchone()
        previous = json.loads(existing["body"]) if existing else None
        if previous:
            if any(previous[k] != fields[k] for k in _BOUND):
                raise ConflictError("标注标识已被使用。")
            if (language and (previous["changed_ms"] >= value.changed_ms or (value.automatic and not existing["deleted"])) or
                    not language and (existing["deleted"] or not value.deleted)):
                return {"deleted":bool(existing["deleted"]), "item":previous}
        body = {**(previous or {}), **fields, "updated_at":utc_now()}
        if value.deleted:
            # 只保留同步去重所需的坐标。较旧的离线重放不能恢复已经移除的笔记。
            body = {k:body[k] for k in (*_BOUND,"updated_at")}
            if language:
                body["changed_ms"] = value.changed_ms
        elif not previous or existing["deleted"]:
            source = selected(store, value.document_id, value)
            body["quote"] = source[value.start:value.end]
            if language:
                doc = store.library.get_document(value.document_id)
                if doc["revision_id"] != value.revision_id:
                    raise ConflictError("原文已更新，请重新打开作品。")
                segment = doc["segments"][value.index]
                start = max(0, value.start-160)
                body.update(source=source[start:value.end+160], context_start=start,
                            title=doc["title"], translation=(segment["text"] or "")[:1800])
        db.execute("""INSERT INTO book_marks(id,body,deleted) VALUES(?,?,?)
                      ON CONFLICT(id) DO UPDATE SET deleted=excluded.deleted,body=excluded.body""",
                   (value.id, json.dumps(body,ensure_ascii=False), value.deleted))
        return {"deleted":value.deleted, "item":body}


def register_books(router, catalog, store):
    from .practice import register_practice, annotate
    register_practice(router,store)

    @router.get("/books")
    def books():
        return {"items":directory(catalog,store)}

    @router.post("/books/{book_id}/find")
    def find_book(book_id: ObjectID, value: BookQuery):
        return search(catalog,store,book_id,value)

    @router.get("/reading-marks")
    def marks():
        with store.db() as db:
            items = [json.loads(row["body"]) for row in db.execute("SELECT body FROM book_marks WHERE deleted=0")]
            history = list(db.execute("SELECT * FROM reading_history ORDER BY updated_at DESC LIMIT 150"))
            legacy = list(db.execute("""SELECT id,document_id,revision_id,position,seq,updated_at,
                                    substr(json_extract(snapshot,'$.source'),1,90) AS quote
                                    FROM cards WHERE word=''"""))
        for item in items:
            annotate(store,item)
        return {"items":items, "history":history,"legacy":legacy}

    @router.post("/reading-marks")
    def mark(value: Mark):
        return update_mark(store,value)

    @router.post("/documents/{document_id}/explain")
    def explain(document_id: ObjectID, value: Selection):
        from .close_reading import explanation
        return explanation(store,document_id,value,selected(store,document_id,value))
