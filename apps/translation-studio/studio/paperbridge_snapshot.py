"""只读复制 Paperbridge 已发布小说快照，不覆盖新站编辑。"""
from __future__ import annotations
import argparse
import json
import re
import sys
from .config import Settings
from .errors import ValidationError
from .library import Library
from .qa import check_translation

_KEY=re.compile(r"^(pixiv|fanbox):([A-Za-z0-9_-]{1,40}):([0-9]{1,20})$")

def import_snapshot(library: Library, work: dict) -> dict:
    if not isinstance(work,dict) or not (match:=_KEY.fullmatch(str(work.get("key","")))):
        raise ValidationError("快照作品标识无效。")
    provider,creator,source_id=match.groups()
    segments=work.get("segments")
    if not isinstance(segments,list) or not segments:
        raise ValidationError("快照没有正文。")
    ordinals=[s.get("n") for s in segments if isinstance(s,dict)]
    if len(ordinals)!=len(segments) or any(type(n) is not int or n<0 for n in ordinals) or len(set(ordinals))!=len(ordinals):
        raise ValidationError("快照段号无效。")
    body=sorted((s for s in segments if s.get("kind")=="body"),key=lambda s:s["n"])
    if not body:
        raise ValidationError("快照没有正文。")
    for s in body:
        if not isinstance(s.get("src"),str) or not s["src"].strip() or s["src"].splitlines()!=[s["src"]] or not isinstance(s.get("zh"),str):
            raise ValidationError("快照正文不完整。")
        if any(f["severity"]=="error" for f in check_translation(s["src"],s["zh"])):
            raise ValidationError("快照译文格式无效。")
    for current in library.list_documents():
        if (current["provider"],current["creator_id"],current["source_id"])==(provider,creator,source_id):
            return {"status":"existing","document_id":current["id"]}
    title=work.get("title")
    if not isinstance(title,str) or not title.strip():
        raise ValidationError("快照缺少标题。")
    metadata={"creator_name":str(work.get("creator_name","")),"title_zh":str(work.get("title_zh","")),
              "origin":"paperbridge-published-snapshot","source_ordinals":[s["n"] for s in body],
              "published_metadata":{s["kind"]:{"source":s.get("src",""),"text":s.get("zh","")}
                                    for s in segments if str(s.get("kind","")).startswith("metadata.")}}
    doc=library.ingest({"provider":provider,"creator_id":creator,"source_id":source_id,
                       "title":title,"text":"\n".join(s["src"] for s in body),"metadata":metadata})
    version=library.publish(doc["id"],doc["revision_id"],[s["zh"] for s in body],expected_version_id=None,
                            producer={"name":"paperbridge-snapshot","type":"import","source_version_id":str(work.get("version_id",""))})
    return {"status":"created","document_id":doc["id"],"version_id":version["id"]}

def main() -> int:
    argparse.ArgumentParser(description=__doc__).parse_args()
    library=Library(Settings.from_env().data_dir)
    result={"created":0,"existing":0,"errors":[],"pending_edits":0}
    while line:=sys.stdin.buffer.readline(32*1024*1024+1):
        if len(line)>32*1024*1024:
            raise SystemExit("Snapshot exceeds 32 MiB")
        value=None
        try:
            value=json.loads(line)
            if isinstance(value,dict) and value.get("kind")=="snapshot-summary":
                result["pending_edits"]=int(value.get("pending_edits",0))
                continue
            outcome=import_snapshot(library,value)
            result[outcome["status"]]+=1
        except (ValueError,TypeError,ValidationError):
            result["errors"].append({"key":str(value.get("key","unknown")) if isinstance(value,dict) else "unknown",
                                     "reason":"Snapshot could not be imported"})
    print(json.dumps(result,ensure_ascii=False))
    return 1 if result["errors"] else 0

if __name__=="__main__":
    raise SystemExit(main())
