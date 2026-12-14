"""Private SSH receiver. This service never sees Pixiv login credentials."""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import shutil
import sys
import time

from .config import Settings
from .downloads import _ruby
from .errors import ConflictError, ValidationError
from .jobs import JobQueue
from .library import Library
from .storage import atomic_write_json, digest_json, read_json, require_id, utc_now

LEASE = 300
INDEX = "pixiv-account.json"
HEARTBEAT = "pixiv-mac.json"
MESSAGES = {
    "config": "Mac 无法读取 Pixiv 登录配置。请查看导入页的本机连接说明，处理后重试。",
    "login": "Pixiv 没有接受本机登录，请在 Mac 重新连接 Pixiv。",
    "rate": "Pixiv 限流，请稍后重试。已有作品保留。",
    "listing": "Pixiv 列表未能完整读取，请检查授权或稍后重试。未替换旧关系。",
    "empty": "本次没有找到可读的指定分级作品。请检查账号的可见范围。",
    "transport": "连接中断，已有作品保留。可重新同步。",
    "space": "磁盘剩余空间不足，本次暂停。已保存的作品保留。",
}


def membership(root):
    try:
        return read_json(root/INDEX)
    except FileNotFoundError:
        return {"schema_version":1,"following":{},"bookmarks":[],"picks":[],"r18":[]}


def status(root):
    data=membership(root)
    try:
        poll=read_json(root/HEARTBEAT)
    except FileNotFoundError:
        poll={}
    return {"online":0<=time.time()-poll.get("seen",0)<300, "waiting":bool(poll.get("waiting")),
            "last_sync":data.get("last_sync"),
            "authors":[{"id":uid,"name":name} for uid,name in data["following"].items()],
            "bookmarks":len(data["bookmarks"]), "picks":len(data["picks"]), "r18":len(data["r18"])}


def _id(value):
    value=str(value)
    if not re.fullmatch("[1-9][0-9]{0,19}",value):
        raise ValidationError("Pixiv 作品或作者 ID 无效。")
    return value


def _source(item):
    sid,uid=_id(item["id"]),_id(item["user_id"])
    text=item["text"]
    if not isinstance(text,str) or not text.strip() or len(text.encode())>8*1024*1024:
        raise ValidationError("正文缺失或过长。")
    if not isinstance(item["title"],str) or not item["title"].strip():
        raise ValidationError("作品标题缺失。")
    tags=item["tags"]
    if not isinstance(tags,list) or not all(isinstance(tag,str) for tag in tags):
        raise ValidationError("标签格式错误。")
    tags=list(dict.fromkeys(tags))
    for original,alias in (("綱手","纲手"),("月曜日のたわわ","星期一的丰满")):
        if original in tags and alias not in tags:
            tags.append(alias)
    if item["rating"]==1 and "R-18" not in tags:
        tags.append("R-18")
    meta={"creator_name":item["author"],"source_url":f"https://www.pixiv.net/novel/show.php?id={sid}",
          "creator_url":f"https://www.pixiv.net/users/{uid}","tags":tags,"pixiv_tags":item["tags"],
          "x_restrict":item["rating"],"lang":item["language"],"series":item["series"],
          "source_published_at":item["date"],"retrieved_at":utc_now(),
          "raw_text_sha256":hashlib.sha256(text.encode()).hexdigest()}
    return {"provider":"pixiv","source_id":sid,"creator_id":uid,"title":item["title"],
            "text":re.sub(r"\[chapter:([^\]]+)\]",r"\n\1\n",_ruby(text).replace("[newpage]","\n\n")),
            "metadata":meta}


def dispatch(root,req):
    action=req["action"]
    q=JobQueue(root)
    if action=="poll":
        waiting_id=req.get("waiting_id")
        jid=q.pixiv_pending(waiting_id)
        atomic_write_json(root/HEARTBEAT,{"seen":time.time(),"waiting":bool(jid and jid==waiting_id)})
        return {"ok":True,"pending":jid}
    if action=="claim":
        atomic_write_json(root/HEARTBEAT,{"seen":time.time()})
        owner=secrets.token_hex(32)
        job=q.claim(digest_json(owner),LEASE,pixiv=True,intended=req.get("intended"))
        if not job:
            return {"ok":True,"task":None}
        return {"ok":True,"task":{"job_id":job["id"],"owner":owner,**job["payload"]}}
    jid=require_id(req["job_id"])
    owner=digest_json(require_id(req["owner"]))
    job=q.get(jid)
    if job["kind"]!="pixiv_sync" or job["lease_owner"]!=owner or job["status"]!="running":
        raise ConflictError("无效任务。")
    if job["cancel_requested"]:
        q.fail(jid,owner,"已停止同步。")
        raise ConflictError("已取消。")
    q.heartbeat(jid,owner,LEASE)
    atomic_write_json(root/HEARTBEAT,{"seen":time.time()})
    def guard():
        return q.commit_guard(jid,owner)

    if action=="fail":
        q.fail(jid,owner,MESSAGES.get(req.get("code"),MESSAGES["transport"]))
        return {"ok":True}
    if action=="heartbeat":
        return {"ok":True}
    library=Library(root)
    data=membership(root)
    if action=="start":
        account=digest_json(["pixiv",_id(req["user_id"])])
        if data.get("account") not in (None,account):
            q.fail(jid,owner,"Pixiv 账号与现有书库绑定不一致。")
            return {"ok":False}
        data["account"]=account
        atomic_write_json(root/INDEX,data,commit_guard=guard)
        existing=[doc["source_id"] for doc in library.list_documents() if doc["provider"]=="pixiv"]
        q.progress(jid,owner,0,0,"已连接 Pixiv，正在核对账号列表。")
        return {"ok":True,"existing":existing}
    if action=="relations" and job["payload"]["library"]:
        authors={_id(k):str(v)[:150] for k,v in req["authors"].items()}
        bookmarks=sorted({_id(sid) for sid in req["bookmarks"]})
        data.update(following=authors,bookmarks=bookmarks)
        atomic_write_json(root/INDEX,data,commit_guard=guard)
        q.progress(jid,owner,0,0,f"已核对 {len(authors)} 位关注作者、{len(bookmarks)} 篇收藏小说。")
        return {"ok":True}
    if action=="batch":
        picks=set(data["picks"])
        ratings=set(data["r18"])
        added=0
        for item in req["sources"]:
            sid=_id(item["id"])
            if item.get("topic"):
                if not job["payload"]["picks"] or item["rating"]!=1 or item["topic"] not in ("綱手","月曜日のたわわ"):
                    raise ValidationError("专题条件不符。")
            elif not job["payload"]["library"] or (
                _id(item["user_id"]) not in data["following"] and sid not in data["bookmarks"]
            ):
                raise ValidationError("作品不属于本次同步范围。")
            if "text" in item:
                if shutil.disk_usage(root).free < 600*1024*1024:
                    q.fail(jid,owner,MESSAGES["space"])
                    return {"ok":False}
                library.ingest(_source(item),commit_guard=guard,only_new=True)
                added+=1
            if item.get("topic"):
                picks.add(sid)
            if item["rating"]==1:
                ratings.add(sid)
        data.update(picks=sorted(picks),r18=sorted(ratings))
        atomic_write_json(root/INDEX,data,commit_guard=guard)
        count=job["completed"]+added
        q.progress(jid,owner,count,max(req.get("total",0),count),f"已写入 {count} 篇新原文。")
        return {"ok":True}
    if action=="finish":
        result={key:int(req[key]) for key in ("existing","skipped","tsunade","tawawa")}
        result.update(documents=job["completed"],authors=len(data["following"]),bookmarks=len(data["bookmarks"]))
        result["failures"]=[_id(v) for v in req.get("failures",[])[:100]]
        data["last_sync"]=utc_now()
        atomic_write_json(root/INDEX,data,commit_guard=guard)
        q.progress(jid,owner,job["completed"],job["completed"],"同步结束，未读取的条目可再次同步。")
        q.finish(jid,owner,result)
        return {"ok":True}
    raise ValidationError("不支持的同步操作。")


if __name__=="__main__":
    try:
        raw=sys.stdin.buffer.read(16*1024*1024+1)
        if len(raw)>16*1024*1024:
            raise ValueError()
        result=dispatch(Settings.from_env().data_dir,json.loads(raw))
    except Exception:
        result={"ok":False}
    print(json.dumps(result,ensure_ascii=False))
