"""显式点按才生成的短句精读。缓存、限额和错误信息都留在私有服务。"""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from threading import Lock

from .errors import ValidationError
from .storage import digest_json, utc_now

from .reading_model import MODEL,PROMPT,FIELDS,generate
from . import reading_session

_LOCK = Lock()


def api_key():
    path = os.getenv("STUDIO_OPENAI_KEY_FILE")
    if path:
        try:
            return Path(path).read_text(encoding="ascii").strip()
        except (OSError, UnicodeError):
            return ""
    return os.getenv("STUDIO_OPENAI_API_KEY","").strip()


def explanation(store, doc_id, value, source):
    key_id = digest_json([MODEL,PROMPT,doc_id,value.model_dump()])
    with _LOCK:
        with store.db() as db:
            saved = db.execute("SELECT body FROM reading_explanations WHERE id=?",(key_id,)).fetchone()
        if saved:
            return json.loads(saved["body"]) | {"cached":True}
        key = api_key()
        with store.db(True) as db:
            if not key:
                reading_session.require_online(db)
            cutoff = (datetime.now(timezone.utc)-timedelta(hours=24)).isoformat()
            db.execute("DELETE FROM reading_requests WHERE at<?",(cutoff,))
            if db.execute("SELECT count(*) AS n FROM reading_requests").fetchone()["n"] >= 80:
                raise ValidationError("已达最近 24 小时 80 次精读上限，已有讲解仍可查看。")
            db.execute("INSERT INTO reading_requests VALUES(?)",(utc_now(),))
        if not key:
            return reading_session.request(store,key_id,doc_id,value)
        selection = source[value.start:value.end]
        result = generate(key, {"选区":selection,"前文":source[max(0,value.start-120):value.start],
                                "后文":source[value.end:value.end+120]}) | {"model":MODEL,"text":selection}
        with store.db(True) as db:
            db.execute("INSERT OR IGNORE INTO reading_explanations VALUES(?,?,?)",
                       (key_id,json.dumps(result,ensure_ascii=False),utc_now()))
        return result | {"cached":False}
