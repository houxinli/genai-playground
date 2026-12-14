#!/usr/bin/env python3
"""Mac-only, read-only Pixiv client for user-submitted Studio jobs."""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import time
import tempfile
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

REMOTE = "cd ~/paperbridge && docker compose exec -T translation python -m studio.pixiv_bridge"
TOPICS = ("綱手", "月曜日のたわわ")


class CandidateError(Exception):
    """Only a fixed reason code may cross the SSH boundary."""


def pages(method, field, cursor, params):
    seen = set()
    while True:
        value = method(**params)
        if not isinstance(value,dict) or value.get("error") or not isinstance(value.get(field),list):
            raise CandidateError("listing")
        yield from value[field]
        if not value.get("next_url"):
            return
        link = urlsplit(value["next_url"])
        marker = parse_qs(link.query).get(cursor,[])
        if (link.scheme!="https" or link.netloc!="app-api.pixiv.net" or len(marker)!=1 or
                not re.fullmatch("[0-9]{1,22}",marker[0]) or marker[0] in seen):
            raise CandidateError("listing")
        seen.add(marker[0])
        # Only the cursor is copied. The SDK keeps the method, host, user and visibility fixed.
        params = {**params,cursor:marker[0]}


def tags(novel):
    return [tag["name"] for tag in novel.get("tags") or []
            if isinstance(tag,dict) and isinstance(tag.get("name"),str)]


def rating(novel):
    return novel.get("x_restrict",novel.get("xRestrict"))


def topic_match(novel,topic):
    labels=tags(novel)
    text=" ".join(labels+[novel.get("title") or "",novel.get("caption") or ""])
    if (rating(novel)!=1 or novel.get("language") not in ("ja","ja-JP",None,"") or
            not novel.get("visible",True) or novel.get("is_original") or
            re.search("未成年|ロリ|ショタ|小学生|中学生|高校生|女子高生|女学生|幼女|学生時代|アイちゃん|JK|未満|催眠|強姦|陵辱",text,re.I)):
        return False
    if topic==TOPICS[0]:
        return any(t in labels for t in ("綱手","千手綱手","綱手姫")) and any(
            t in text for t in ("NARUTO","ナルト","火影","自来也","カカシ","大蛇丸","シズネ"))
    return topic==TOPICS[1] and topic in labels and any(
        t in text for t in ("後輩ちゃん","後輩さん","社会人","会社員","OL","先輩社員","歯科衛生士"))


def novel_source(novel,text,topic):
    series=novel.get("series") or {}
    return {"id":str(novel["id"]),"user_id":str(novel["user"]["id"]),
            "author":novel["user"].get("name") or str(novel["user"]["id"]),
            "title":novel["title"],"tags":tags(novel),"date":novel.get("create_date"),
            "series":{k:series.get(k) for k in ("id","title","order") if series.get(k) is not None},
            "language":novel.get("language"),"rating":rating(novel),"text":text,"topic":topic}


def sync(api, task, rpc, *, delay=1.0):
    due = time.monotonic()+55
    def call(method,**kw):
        nonlocal due
        if time.monotonic()>=due:
            rpc("heartbeat")
            due=time.monotonic()+55
        if delay:
            time.sleep(delay)
        try:
            value=method(**kw)
        except Exception as exc:
            code=getattr(getattr(exc,"response",None),"status_code",0)
            if code==429:
                raise CandidateError("rate") from None
            if code in (401,403):
                raise CandidateError("login") from None
            if method==api.novel_text and type(exc).__name__=="PixivError":
                return {}
            raise CandidateError("transport") from None
        if isinstance(value,dict) and value.get("error"):
            message=str(value["error"]).lower()
            if "rate limit" in message:
                raise CandidateError("rate")
            if "oauth" in message or "access token" in message:
                raise CandidateError("login")
        return value

    def scan(method,field="novels",cursor="offset",**kw):
        return pages(lambda **params:call(method,**params),field,cursor,kw)

    uid=api.user_id
    known=set(rpc("start",user_id=str(uid))["existing"])
    authors,bookmarks,discovered={},{},{}
    if task["library"]:
        for visibility in ("public","private"):
            for row in scan(api.user_following,"user_previews",user_id=uid,restrict=visibility):
                user=row["user"]
                authors[str(user["id"])]=user.get("name") or str(user["id"])
            for novel in scan(api.user_bookmarks_novel,cursor="max_bookmark_id",user_id=uid,restrict=visibility):
                bookmarks[str(novel["id"])]=novel
        rpc("relations",authors=authors,bookmarks=list(bookmarks))
        discovered.update(bookmarks)

    count={topic:0 for topic in TOPICS}
    seen=set()
    failed=set()
    existing=0
    batch=[]
    size=0
    def flush():
        nonlocal batch,size
        if batch:
            sending,batch=batch,[]
            size=0
            rpc("batch",sources=sending,total=len(discovered))

    def download(novel,topic=None):
        nonlocal existing,size
        sid=str(novel["id"])
        if sid in seen:
            return
        seen.add(sid)
        if not novel.get("visible",True) or novel.get("is_muted") or not (novel.get("user") or {}).get("id"):
            failed.add(sid)
            return
        if sid in known:
            existing+=1
            item={"id":sid,"user_id":str(novel["user"]["id"]),"topic":topic,"rating":rating(novel)}
        else:
            detail=call(api.novel_text,novel_id=sid)
            value=detail.get("novel_text") if isinstance(detail,dict) else None
            if (not isinstance(value,str) or not value.strip() or str(detail.get("id",sid))!=sid or
                    str(detail.get("userId",novel["user"]["id"]))!=str(novel["user"]["id"]) or
                    len(value.encode())>8*1024*1024 or detail.get("error")):
                failed.add(sid)
                return
            if topic and (not re.search("[ぁ-ゟ]",value) or detail.get("language") not in (None,"ja","ja-JP","") or
                          detail.get("xRestrict",1)!=1):
                failed.add(sid)
                return
            item=novel_source(novel,value,topic)
            if not item["language"]:
                item["language"]=detail.get("language") or ("ja" if topic else None)
        length=len(json.dumps(item,ensure_ascii=False).encode())
        if size+length>10*1024*1024:
            flush()
        if topic:
            count[topic]+=1
        batch.append(item)
        size+=length
        if len(batch)>=10:
            flush()

    try:
        if task["picks"]:
            for topic in TOPICS:
                try:
                    for index,novel in enumerate(scan(api.search_novel,word=topic,search_target="partial_match_for_tags")):
                        if index>=300 or count[topic]>=3:
                            break
                        if topic_match(novel,topic):
                            download(novel,topic)
                except CandidateError as exc:
                    if str(exc)!="listing" or not task["library"]:
                        raise
                flush()
        for novel in bookmarks.values():
            download(novel)
        flush()
        for author in authors:
            for novel in scan(api.user_novels,user_id=author):
                if str((novel.get("user") or {}).get("id"))!=author:
                    failed.add(str(novel["id"]))
                    continue
                discovered[str(novel["id"])]=True
                download(novel)
            flush()
    finally:
        flush()
    if task["picks"] and not task["library"] and not sum(count.values()):
        raise CandidateError("empty")
    rpc("finish",existing=existing,skipped=len(failed),failures=sorted(failed)[:100],
        tsunade=count[TOPICS[0]],tawawa=count[TOPICS[1]])


def copy_once(source, dest, data):
    """私有临时文件落盘后原子创建副本，目标已存在时绝不替换。"""
    if dest.parent.is_symlink() or source.is_symlink():
        raise OSError()
    with tempfile.NamedTemporaryFile(dir=dest.parent) as staged:
        os.fchmod(staged.fileno(),0o600)
        staged.write(data)
        staged.flush()
        os.fsync(staged.fileno())
        try:
            os.link(staged.name,dest)
        except FileExistsError:
            return False
    return True


def login(folder):
    from pixivpy3 import AppPixivAPI
    target=config=folder/"pixiv-config.json"
    request=folder/"copy-once"
    if not config.is_file():
        config=Path.home()/"Documents/dev/github/houxinli/genai-playground/tasks/translation/data/config.json"
    def blocked(*_):
        raise TimeoutError()
    signal.signal(signal.SIGALRM,blocked)
    signal.alarm(12)
    try:
        data=config.read_bytes()
        token=json.loads(data.decode("utf-8"))["extractor"]["pixiv"]["refresh-token"]
        if not isinstance(token,str) or not token.strip():
            raise ValueError()
        if config!=target and request.is_file():
            if not copy_once(config,target,data):
                raise OSError()
            request.unlink(missing_ok=True)
    except (OSError,ValueError,KeyError,TypeError):
        raise CandidateError("config") from None
    finally:
        signal.alarm(0)
    try:
        api=AppPixivAPI(timeout=30)
        api.auth(refresh_token=token.strip())
        if not api.user_id:
            raise ValueError()
        return api
    except Exception:
        raise CandidateError("login") from None


def run(folder):
    lease={}
    def rpc(action,**args):
        command=[str(folder/"vps_ssh.sh"),REMOTE]
        data=json.dumps({"action":action,**lease,**args},ensure_ascii=False).encode()
        try:
            res=subprocess.run(command,input=data,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=True,timeout=60)
            reply=json.loads(res.stdout)
            if reply.get("ok") is not True:
                raise ValueError()
            return reply
        except (subprocess.SubprocessError,ValueError,OSError):
            raise CandidateError("transport") from None

    try:
        intended=rpc("poll")["pending"]
        if not intended:
            return 0
        try:
            api=login(folder)
        except CandidateError as error:
            if str(error)=="config":
                rpc("poll",waiting_id=intended)
                return 0
            api=None
        task=rpc("claim",intended=intended)["task"]
        if not task:
            return 0
        lease.update(job_id=task["job_id"],owner=task["owner"])
        if api is None:
            raise CandidateError("login")
        sync(api,task,rpc)
        return 0
    except Exception as exc:
        if lease:
            try:
                rpc("fail",code=str(exc) if isinstance(exc,CandidateError) else "listing")
            except CandidateError:
                pass
        return 1


if __name__=="__main__":
    sys.exit(run(Path(__file__).resolve().parent))
