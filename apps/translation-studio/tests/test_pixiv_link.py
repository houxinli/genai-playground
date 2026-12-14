
import pytest


def test_requested_local_copy_is_private_and_does_not_overwrite(tmp_path):
    from deploy import pixiv_link
    source=tmp_path/"source.json"
    dest=tmp_path/"private.json"
    source.write_bytes(b"original")
    pixiv_link.copy_once(source,dest,b"original")
    assert dest.read_bytes()==b"original" and dest.stat().st_mode & 0o777==0o600
    pixiv_link.copy_once(source,dest,b"later")
    assert dest.read_bytes()==b"original"

from studio.jobs import JobQueue
from studio.library import Library
from studio.catalog import Catalog
from studio.errors import ConflictError
from studio.pixiv_bridge import dispatch, status
from deploy.pixiv_link import sync, pages, CandidateError, topic_match


def novel(n, uid=8, **kw):
    return {"id":n,"title":"森の道","user":{"id":uid,"name":"作家"},"tags":[{"name":"旅"}],
            "x_restrict":0,"visible":True,"language":"ja",**kw}


class Pixiv:
    user_id=1
    def __init__(self):
        self.fetches=[]
    def user_following(self,user_id,restrict,offset=0):
        assert user_id==1
        user={"id":8 if restrict=="public" else 9,"name":"作家"}
        return {"user_previews":[{"user":user}],"next_url":None}
    def user_bookmarks_novel(self,user_id,restrict,max_bookmark_id=None):
        if restrict=="private":
            return {"novels":[novel(42)],"next_url":None}
        if max_bookmark_id:
            return {"novels":[novel(43,uid=10)],"next_url":None}
        return {"novels":[novel(41)],"next_url":"https://app-api.pixiv.net/v1/user/bookmarks/novel?user_id=1&max_bookmark_id=30"}
    def user_novels(self,user_id,offset=0):
        if int(user_id)==9:
            return {"novels":[],"next_url":None}
        return {"novels":[novel(41),novel(44),novel(45,visible=False)],"next_url":None}
    def novel_text(self,novel_id):
        self.fetches.append(str(novel_id))
        return {"id":novel_id,"novel_text":"霧が晴れた。\n空が青い。"}
    def search_novel(self,word,**kwargs):
        return {"novels":[novel(55 if word=="綱手" else 56,uid=12,x_restrict=1,tags=[{"name":word},{"name":"R-18"},
                       {"name":"NARUTO" if word=="綱手" else "後輩ちゃん"}])],"next_url":None}


def test_private_public_pages_existing_work_and_empty_author(tmp_path):
    lib=Library(tmp_path)
    q=JobQueue(tmp_path)
    initial=lib.ingest(dict(provider="pixiv",creator_id="8",source_id="41",title="保留",text="原文"))
    def run():
        q.enqueue("pixiv_sync",{"library":True,"picks":True})
        assert q.claim("api") is None and q.claim("codex",codex=True) is None
        task=dispatch(tmp_path,{"action":"claim"})["task"]
        assert task and dispatch(tmp_path,{"action":"claim"})["task"] is None
        fake=Pixiv()
        sync(fake,task,lambda action,**fields:dispatch(tmp_path,dict(action=action,job_id=task["job_id"],owner=task["owner"],**fields)),delay=0)
        return fake.fetches,q.get(task["job_id"])
    fetches,job=run()
    assert job["status"]=="succeeded"
    assert sorted(fetches)==["42","43","44","55","56"]
    assert job["result"]["skipped"]==1
    assert lib.get_summary(initial["id"])==initial
    assert len(status(tmp_path)["authors"])==2
    c=Catalog(lib)
    assert c.shelf({},pixiv="following")["total"]==3
    assert len(c.shelf({},pixiv="bookmarks",manifest=True)["items"])==3
    assert c.shelf({},pixiv="picks")["total"]==2
    assert c.shelf({},search="星期一的丰满")["total"]==1
    assert run()[0]==[]
    assert len(lib.list_documents())==6


def test_scope_and_cursor_guards(tmp_path):
    q=JobQueue(tmp_path)
    q.enqueue("pixiv_sync",{"library":True,"picks":False})
    task=dispatch(tmp_path,{"action":"claim"})["task"]
    q.cancel(task["job_id"])
    with pytest.raises(ConflictError):
        dispatch(tmp_path,{"action":"batch","job_id":task["job_id"],"owner":task["owner"],"sources":[]})
    def wrong(**kw):
        return {"novels":[],"next_url":"https://evil.invalid/v1/user/novels?offset=30"}
    with pytest.raises(CandidateError):
        list(pages(wrong,"novels","offset",{}))
    def loop(**kw):
        return {"novels":[],"next_url":"https://app-api.pixiv.net/v1/user/novels?offset=30"}
    with pytest.raises(CandidateError):
        list(pages(loop,"novels","offset",{}))


def test_adult_picks_require_exact_rating_and_adult_cast():
    tags=[{"name":"月曜日のたわわ"},{"name":"後輩ちゃん"}]
    assert topic_match(novel(2,x_restrict=1,tags=tags),"月曜日のたわわ")
    for restriction in (0,2):
        assert not topic_match(novel(2,x_restrict=restriction,tags=tags),"月曜日のたわわ")
    assert not topic_match(novel(2,x_restrict=1,tags=tags+[{"name":"女子高生"}]),"月曜日のたわわ")


def test_wait_for_local_login_then_recover_or_cancel(tmp_path):
    q=JobQueue(tmp_path)
    args={"library":True,"picks":True}
    job=q.enqueue("pixiv_sync",args)
    assert dispatch(tmp_path,{"action":"poll"})["pending"]==job["id"]
    assert dispatch(tmp_path,{"action":"poll","waiting_id":job["id"]})["pending"]==job["id"]
    assert q.get(job["id"])["status"]=="queued" and status(tmp_path)["waiting"]
    with pytest.raises(ConflictError):
        q.enqueue("pixiv_sync",args)
    q.cancel(job["id"])
    next_job=q.enqueue("pixiv_sync",args)
    assert not dispatch(tmp_path,{"action":"claim","intended":job["id"]})["task"]
    assert dispatch(tmp_path,{"action":"claim","intended":next_job["id"]})["task"]["job_id"]==next_job["id"]


def test_empty_queue_never_reads_pixiv_login(tmp_path,monkeypatch):
    from deploy import pixiv_link,install_pixiv_link
    import subprocess,plistlib
    script=tmp_path/"vps_ssh.sh"
    script.write_text("test")
    descriptor=install_pixiv_link.stage(tmp_path,tmp_path/"python",script)
    plist=plistlib.loads(descriptor.read_bytes())
    assert plist["StartInterval"]==120 and descriptor.stat().st_mode&0o777==0o600
    def poll(*args,**kwargs):
        assert b'"poll"' in kwargs["input"]
        return subprocess.CompletedProcess(args,0,stdout=b'{"ok":true,"pending":null}')
    monkeypatch.setattr(pixiv_link.subprocess,"run",poll)
    monkeypatch.setattr(pixiv_link,"login",lambda _:pytest.fail("idle account access"))
    assert pixiv_link.run(tmp_path)==0


def test_private_api_requires_owner_and_marks_are_independent(tmp_path):
    from fastapi.testclient import TestClient
    from studio.api import create_app
    from studio.config import Settings
    with TestClient(create_app(Settings(data_dir=tmp_path,access_token="example"))) as c:
        url="/api/v1/"
        assert c.get(url+"pixiv/status").status_code==401
        c.headers.update({"Authorization":"Bearer example"})
        assert c.get(url+"pixiv/status").json()["authors"]==[]
        data={"kind":"pixiv_sync","payload":{"library":True,"picks":True}}
        assert c.post(url+"jobs",json=data).status_code==202
        data["payload"]["password"]="not-allowed"
        assert c.post(url+"jobs",json=data).status_code==422
        task=dispatch(tmp_path,{"action":"claim"})["task"]
        sync(Pixiv(),task,lambda action,**kw:dispatch(tmp_path,dict(action=action,job_id=task["job_id"],owner=task["owner"],**kw)),delay=0)
        assert c.get(url+"shelf?pixiv=bookmarks").json()["total"]==3
        assert c.get(url+"shelf?favorite=true").json()["total"]==0
        assert c.get(url+"shelf?pixiv=following&group=author").json()["groups"][0]["count"]==3
        assert c.get(url+"shelf?pixiv=picks&manifest=true").json()["items"][0]["version_id"] is None
