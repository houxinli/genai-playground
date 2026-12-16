"""阅读复习的私有进度。与 JLPT 答卷隔离。"""
import json
import time
from functools import lru_cache
from typing import Literal

from pydantic import Field

from .api_models import Input
from .errors import NotFoundError, StudioError, ValidationError
from .storage import utc_now


class Review(Input):
    target: str = Field(pattern=r"^(?:[0-9a-f]{32}|[0-9a-f]{64})$")
    event: str = Field(pattern="^[0-9a-f]{32}$")
    rating: Literal["again", "unsure", "good", "master", "restore"]
    mode: Literal["card", "quiz"]
    at: int = Field(gt=0,lt=2**53)


@lru_cache(maxsize=128)
def _story(root, doc_id, rev):
    from .library import Library
    from .lexicon import story_terms
    try:
        return story_terms(Library(root).get_revision(doc_id,rev)["metadata"])
    except (StudioError,KeyError,OSError):
        return {}


@lru_cache(maxsize=1024)
def _ruby(root, doc_id, rev, text):
    from .readings import reading_spans
    from .lexicon import _whole_ruby, apply_terms, tap_words
    spans=reading_spans(text)
    if not spans:
        return []
    words=apply_terms(text,tap_words(root,[text])[0],_story(root,doc_id,rev))
    row={"words":words,"spans":spans}
    _whole_ruby(row)
    return row["spans"]


def annotate(store, item):
    if item.get("source"):
        item["ruby"]=_ruby(store.root,item["document_id"],item["revision_id"],item["source"])


def record(store, review):
    if review.at > int(time.time()*1000)+300000:
        raise ValidationError("本机时间超前，请核对设备时钟。")
    with store.db(True) as db:
        is_word=len(review.target)==64
        if is_word:
            current=db.execute("SELECT mastered FROM cards WHERE id=? AND word!=''",(review.target,)).fetchone()
        else:
            current=db.execute("""SELECT id FROM book_marks WHERE id=? AND deleted=0
                                AND json_extract(body,'$.kind') IN ('grammar','usage','syntax')""",
                               (review.target,)).fetchone()
        if not current:
            raise NotFoundError("学习点已移除。")
        if not is_word and review.rating in ("master","restore"):
            raise ValidationError("请通过原文标注更新句型的掌握状态。")
        old=db.execute("SELECT body FROM practice_progress WHERE target=?",(review.target,)).fetchone()
        last=json.loads(old["body"]) if old else {}
        if last.get("event")==review.event or last.get("at",0)>review.at:
            return last
        success=review.rating=="good"
        streak=last.get("streak",0)+1 if success else 0
        interval={"again":600000,"unsure":14400000,"good":[1,3,7,14,30][min(streak,5)-1]*86400000,
                  "restore":0,"master":0}[review.rating]
        result={**review.model_dump(),"streak":streak,"due":review.at+interval,
                "mistakes":last.get("mistakes",0)+int(review.rating=="again")}
        if is_word and review.rating in ("master","restore"):
            db.execute("UPDATE cards SET mastered=?,seq=seq+1,updated_at=? WHERE id=?",
                       (review.rating=="master",utc_now(),review.target))
        db.execute("INSERT OR REPLACE INTO practice_progress VALUES(?,?)",
                   (review.target,json.dumps(result)))
        return result


def register_practice(router,store):
    @router.get("/learning")
    def learning():
        with store.db() as db:
            reviews={r["target"]:json.loads(r["body"]) for r in db.execute("SELECT * FROM practice_progress")}
        words=store.cards(kind="word",limit=-1)["items"]
        return {"words":words,"reviews":reviews}

    @router.post("/learning/review")
    def review(value:Review):
        return record(store,value)
