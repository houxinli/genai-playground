"""读者专用接口，继承工作台身份验证。"""
import json
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response
from pydantic import Field

from .api_models import Input, ObjectID
from .errors import ValidationError, ConflictError


class TextSearch(Input):
    search: str = Field(max_length=500)


class FindPassage(Input):
    revision_id: ObjectID
    version_id: ObjectID | None = None
    q: str = Field(min_length=1, max_length=100)
    offset: int = Field(default=0, ge=0, lt=2**53)


class Position(Input):
    read_at: int | None = Field(default=None, ge=1, lt=2**53)
    writer: str | None = Field(default=None, pattern=r'^[a-f0-9]{32}$')
    order: int = Field(default=0, ge=0, lt=2**53)
    revision_id: ObjectID
    index: int = Field(ge=0)
    fraction: float = Field(ge=0, le=1)
    finished: bool
    expected_seq: int = Field(ge=0, lt=2**53)


class Favorite(Input):
    favorite: bool


class SaveCard(Input):
    capture_id: ObjectID | None = None
    word_offset: int | None = Field(default=None, ge=0)
    revision_id: ObjectID
    index: int = Field(ge=0)
    version_id: ObjectID | None
    word: str = Field(default="", max_length=512)
    note: str = Field(default="", max_length=2000)


class Sequence(Input):
    expected_seq: int = Field(ge=1, lt=2**53)


class ChangeCard(Sequence):
    note: str | None = Field(default=None, max_length=2000)
    mastered: bool | None = None


Offset = Annotated[int, Query(ge=0, lt=2**53)]
Search = Annotated[str, Query(max_length=500)]


def register_reader(router: APIRouter, catalog, store):
    from .books import register_books
    register_books(router, catalog, store)

    @router.get("/pixiv/status")
    def pixiv_status():
        from .pixiv_bridge import status
        return status(store.root)

    @router.post("/shelf")
    @router.get("/shelf")
    def shelf(offset: Offset = 0, limit: Annotated[int, Query(ge=1, le=100)] = 20, search: Search = "",
              creator: Search = "", provider: Literal["", "local", "pixiv", "fanbox"] = "",
              status: Literal["", "translated", "untranslated", "stale"] = "",
              reading: Literal["", "unread", "reading", "finished"] = "", favorite: bool = False,
              sort: Literal["updated", "updated_asc", "recent", "recent_asc", "series", "series_desc"] = "updated",
              group: Literal["", "author", "series", "tag"] = "", author: Search = "", series: Search = "",
              pixiv: Literal["", "following", "bookmarks", "picks", "r18"] = "",
              tag: Search = "", manifest: bool = False, query: TextSearch | None = None):
        if manifest and group:
            raise ValidationError("请选择具体的作品范围。")
        return catalog.shelf(store.all(), offset=offset, limit=limit, search=query.search if query else search, creator=creator,
                             provider=provider, status=status, reading=reading, favorite=favorite, sort=sort,
                             group=group, author=author, series=series, tag=tag, manifest=manifest, pixiv=pixiv)

    @router.get("/documents/{document_id}/offline")
    def snapshot(document_id: str, revision_id: ObjectID, version_id: ObjectID | None = None,
                 with_reading: bool = False) -> Response:
        """Only the latest matching pair may replace a device copy."""
        doc = store.library.get_document(document_id)
        if (doc["revision_id"], doc["version_id"]) != (revision_id, version_id):
            raise ConflictError("原文或译文已变化，请重新打开作品。")
        from .editions import attach_guide, study_snapshot
        attach_guide(store.library, doc)
        snapshot = {key: doc[key] for key in ("id", "revision_id", "version_id", "title", "segment_count")}
        snapshot["creator_name"] = doc["metadata"].get("creator_name") or doc["creator_id"]
        if with_reading:
            snapshot["reading"] = store.get(doc)
            title = doc["metadata"].get("title_zh", "")
            if version_id:
                version = store.library.get_version(document_id, version_id, with_provenance=False)
                translated = store.library.translated_metadata(version) or {}
                title = (translated.get("values") or {}).get("metadata.title") or title
            snapshot["title_zh"] = title
        snapshot["segments"] = [{k: s[k] for k in ("index", "source", "text")} for s in doc["segments"]]
        study_snapshot(catalog,store,doc,snapshot)
        payload = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")).encode()
        if len(payload) > 8 * 1024 * 1024:
            return Response(status_code=413)
        return Response(payload, media_type="application/json")

    @router.get("/reading-positions")
    def reading_positions():
        return {"items": store.positions()}

    @router.put("/documents/{document_id}/reading")
    def progress(document_id: str, value: Position):
        return store.save(document_id, **value.model_dump())

    @router.put("/documents/{document_id}/favorite")
    def favorite(document_id: str, value: Favorite):
        return store.favorite(document_id, value.favorite)

    @router.post("/documents/{document_id}/find")
    def find(document_id: str, value: FindPassage):
        query = value.q.strip().casefold()
        if not query:
            raise ValidationError("请填写要查找的内容。")
        doc = store.library.get_document(document_id, value.version_id)
        if doc["revision_id"] != value.revision_id or doc["version_id"] != value.version_id:
            raise ConflictError("原文或译文已变化，请重新打开作品。")
        items, total = [], 0
        for segment in doc["segments"]:
            for line in (segment["source"], segment["text"] or ""):
                start = line.casefold().find(query)
                if start >= 0:
                    if value.offset <= total < value.offset + 8:
                        excerpt = line[max(0, start - 14):start + len(query) + 28]
                        items.append({"index": segment["index"], "excerpt": excerpt})
                    total += 1
                    break
        return {"items": items, "total": total}

    @router.get("/documents/{document_id}/lookup")
    def lookup(document_id: str, revision_id: ObjectID, index: Offset):
        return store.lookup(document_id, revision_id, index)

    @router.post("/documents/{document_id}/study")
    def save_card(document_id: str, value: SaveCard):
        return store.add(document_id, **value.model_dump())

    @router.post("/study")
    @router.get("/study")
    def cards(offset: Offset = 0, limit: Annotated[int, Query(ge=1, le=100)] = 20,
              kind: Literal["", "word", "bookmark", "n2"] = "", filter: Literal["", "learning", "mastered"] = "",
              search: Search = "", document_id: str = "", query: TextSearch | None = None):
        return store.cards(offset, limit, kind, filter, query.search if query else search, document_id)

    @router.patch("/study/{card_id}")
    def change(card_id: str, value: ChangeCard):
        return store.change(card_id, **value.model_dump())

    @router.post("/study/{card_id}/remove")
    def remove(card_id: str, value: Sequence):
        return store.change(card_id, value.expected_seq, remove=True)
