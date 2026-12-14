"""Mac 同步已选定的学习片段。仅可通过受信 SSH 会话运行。"""
import json
import select
import sys
import time
import secrets

from .errors import ValidationError, StudioError
from .storage import utc_now

ERRORS = {
    "generation":"Mac 暂时未能生成讲解，请稍后点按重试。",
    "invalid":"选区已变化，请重新选择。",
    "quota":"已达到本机的 24 小时请求上限或项目额度不足。",
    "auth":"请在 Mac 核实项目权限及服务支持地区。",
}


def check_in(store):
    now=time.time()
    with store.db(True) as db:
        db.execute("INSERT OR REPLACE INTO study_device VALUES(1,?)",(now,))
        db.execute("DELETE FROM study_selections WHERE created<?",(now-120,))


def require_online(db):
    row=db.execute("SELECT seen FROM study_device WHERE id=1").fetchone()
    if not row or not 0 <= time.time()-row["seen"] < 24:
        raise ValidationError("首次精读需要 Mac 在线，请打开接单器并联网。已缓存的内容可继续查看。")


def request(store,key_id,doc_id,value):
    ticket=secrets.token_hex(24)
    with store.db(True) as db:
        db.execute("INSERT INTO study_selections VALUES(?,?,?,?,?,'new',NULL)",
                   (ticket,key_id,doc_id,json.dumps(value.model_dump()),time.time()))
    try:
        until=time.monotonic()+72
        while time.monotonic()<until:
            with store.db() as db:
                row=db.execute("SELECT state,error FROM study_selections WHERE ticket=?",(ticket,)).fetchone()
                if not row:
                    break
                if row["error"]:
                    raise ValidationError(ERRORS.get(row["error"],ERRORS["generation"]))
                if row["state"]=="done":
                    answer=db.execute("SELECT body FROM reading_explanations WHERE id=?",(key_id,)).fetchone()
                    if answer:
                        return json.loads(answer["body"]) | {"cached":False}
                if row["state"]=="new":
                    require_online(db)
            time.sleep(.25)
    finally:
        with store.db(True) as db:
            db.execute("DELETE FROM study_selections WHERE ticket=?",(ticket,))
    raise ValidationError("等待 Mac 精读超时，未自动重试。")


def take(store):
    from .books import Selection,selected
    from .close_reading import MODEL,PROMPT
    from .storage import digest_json
    with store.db(True) as db:
        row=db.execute("SELECT * FROM study_selections WHERE state='new' AND created>=? ORDER BY created LIMIT 1",
                       (time.time()-25,)).fetchone()
        if not row:
            return
        db.execute("UPDATE study_selections SET state='started' WHERE ticket=?",(row["ticket"],))
    try:
        doc_id=row["document_id"]
        span=Selection.model_validate_json(row["span"])
        if digest_json([MODEL,PROMPT,doc_id,span.model_dump()])!=row["cache_id"]:
            raise ValidationError("模型版本已更新。")
        source=selected(store,doc_id,span)
        return {"ticket":row["ticket"],"selection":{"选区":source[span.start:span.end],
                "前文":source[max(0,span.start-120):span.start],"后文":source[span.end:span.end+120]}}
    except (StudioError,ValueError,KeyError,IndexError):
        finish(store,row,{"error":"invalid"})


def finish(store,task,response):
    from .close_reading import FIELDS,MODEL
    with store.db(True) as db:
        ticket=task["ticket"]
        row=db.execute("SELECT cache_id FROM study_selections WHERE ticket=? AND state='started'",(ticket,)).fetchone()
        if not row:
            return
        value=response.get("answer")
        error=response.get("error","generation")
        if isinstance(value,dict) and set(value)==set(FIELDS) and all(isinstance(v,str) and len(v)<=5000 for v in value.values()):
            result=value|{"model":MODEL,"text":task["selection"]["选区"]}
            db.execute("INSERT OR IGNORE INTO reading_explanations VALUES(?,?,?)",
                       (row["cache_id"],json.dumps(result,ensure_ascii=False),utc_now()))
            error=None
        elif error not in ERRORS:
            error="generation"
        db.execute("UPDATE study_selections SET state='done',error=? WHERE ticket=?",(error,ticket))


def session(store):
    from .reading_model import MODEL,PROMPT
    from .storage import digest_json
    version=digest_json([MODEL,PROMPT])
    if sys.stdin.buffer.readline(100).decode().strip()!=version:
        return
    due=0
    end=time.monotonic()+1800
    while time.monotonic()<end:
        if time.monotonic()>=due:
            check_in(store)
            due=time.monotonic()+9
        task=take(store)
        if not task:
            if select.select([sys.stdin],[],[],1.2)[0]:
                return
            continue
        print(json.dumps(task,ensure_ascii=True),flush=True)
        if not select.select([sys.stdin],[],[],65)[0]:
            finish(store,task,{"error":"generation"})
            return
        data=sys.stdin.buffer.readline(190000)
        if not data:
            finish(store,task,{"error":"generation"})
            return
        result=json.loads(data)
        if result.get("ticket")!=task["ticket"]:
            finish(store,task,{"error":"generation"})
            return
        finish(store,task,result)


if __name__=="__main__":
    from .config import Settings
    from .library import Library
    from .reading_store import ReadingStore
    try:
        session(ReadingStore(Library(Settings.from_env().data_dir)))
    except Exception:
        sys.exit(1)
