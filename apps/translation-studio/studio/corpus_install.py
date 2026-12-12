"""在旁路构建完整作品库，停写后以指纹检查和可恢复目录切换安装。"""
from __future__ import annotations
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
from uuid import uuid4
from .config import Settings
from .errors import ConflictError, ValidationError
from .legacy_workspace import _decode
from .library import Library, _source_revision
from .storage import atomic_write_json, digest_json, file_lock, read_json, utc_now

def _safe_path(path: Path) -> None:
    for current in (path, *path.absolute().parents):
        if current.is_symlink():raise ValidationError("导入目录不允许符号链接。")

def library_fingerprint(data_dir: Path) -> str:
    root=Path(data_dir)/"library";entries=[]
    _safe_path(root)
    if root.exists():
        for path in sorted(root.rglob("*")):
            if path.is_symlink():raise ValidationError("作品库不允许符号链接。")
            mode=path.lstat().st_mode
            if not stat.S_ISDIR(mode) and not stat.S_ISREG(mode):raise ValidationError("库中只允许普通文件和目录。")
            if path.is_file() and path.suffix==".json":
                with path.open("rb") as stream:checksum=hashlib.file_digest(stream,"sha256").hexdigest()
                entries.append([path.relative_to(root).as_posix(),checksum])
    return digest_json(entries)

def _job(data_dir, identity):
    if not re.fullmatch("[0-9a-f]{32}",identity):raise ValidationError("导入ID无效。")
    path=Path(data_dir)/"corpus-imports"/identity
    _safe_path(path)
    return path

def _summary(library):
    docs=library.list_documents()
    return {"documents":len(docs),"translated":sum(bool(d["current_version_id"] and not d["stale"]) for d in docs),
            "authors":len({(d["provider"],d["creator_id"]) for d in docs})}

def stage_corpus(data_dir: Path, stream, *, progress=lambda count:None) -> dict:
    data_dir=Library(data_dir).data_dir
    identity=uuid4().hex;job=_job(data_dir,identity);next_root=job/"next";next_root.mkdir(parents=True)
    baseline=library_fingerprint(data_dir)
    protected_versions=set()
    for path in (data_dir/"packages").glob("*/manifest.json"):
        protected_versions.update(d["version_id"] for d in read_json(path).get("documents",[]))
    for path in (data_dir/"bundles").glob("*.json"):
        protected_versions.add(read_json(path).get("base_version_id"))
    report={"schema_version":1,"id":identity,"state":"building","created_at":utc_now(),
            "base_fingerprint":baseline,"created":0,"enriched":0,"existing":0,"preserved":0,
            "source_documents":0,"preserved_documents":[]}
    atomic_write_json(job/"report.json",report)
    try:
        if (data_dir/"library").exists():shutil.copytree(data_dir/"library",next_root/"library",symlinks=True)
        if library_fingerprint(next_root)!=baseline:raise ConflictError("复制期间线上作品已变化，请重试。")
        library=Library(next_root);seen=set()
        while raw:=stream.readline(256*1024*1024+1):
            if len(raw)>256*1024*1024:raise ValidationError("单篇导入记录超过限制。")
            if not raw.strip():continue
            try:
                record=_decode(raw.decode("utf-8"))
                expected=record.pop("record_sha256")
                if set(record)!={"schema_version","kind","source","translations","provenance"} or record["schema_version"]!=1 or record["kind"]!="document" or digest_json(record)!=expected:raise ValueError()
                source=record["source"];revision=_source_revision(source);did=revision["document_id"]
                translations=record["translations"];provenance=record["provenance"]
                if translations is None and provenance is not None:raise ValueError()
            except (KeyError,TypeError,ValueError,UnicodeError):
                raise ValidationError("导入记录格式或内容校验失败。") from None
            if did in seen:raise ValidationError("导入包含有重复作品。")
            seen.add(did);report["source_documents"]+=1
            directory=next_root/"library"/did
            mode="created"
            if (directory/"document.json").exists():
                current=library.get_document(did)
                old=library.get_version(did,current["current_version_id"],with_provenance=False) if current["current_version_id"] else None
                producer=(old or {}).get("producer")
                if old and not old.get("manual") and isinstance(producer,dict) and producer.get("record_sha256")==expected:
                    report["existing"]+=1;progress(report["source_documents"]);continue
                identical=([s["source"] for s in current["segments"]]==[s["source"] for s in revision["segments"]]
                           and translations==[s["text"] for s in current["segments"]])
                bootstrap=(old and not old.get("manual") and isinstance(producer,dict) and producer.get("name")=="paperbridge-snapshot"
                           and len(list((directory/"versions").glob("*.json")))==1
                           and len(list((directory/"source").glob("*.json")))==1
                           and old["id"] not in protected_versions)
                if not (bootstrap and identical):
                    report["preserved"]+=1;report["preserved_documents"].append({"document_id":did,"reason":"existing_current_preserved"})
                    progress(report["source_documents"]);continue
                shutil.rmtree(directory);mode="enriched"
            if translations is None:library.ingest(source)
            else:library.create_published(source,translations,producer={"name":"legacy-current","type":"import","record_sha256":expected},provenance=provenance)
            report[mode]+=1
            progress(report["source_documents"])
        if not seen:raise ValidationError("导入包没有作品。")
        report.update(_summary(library),target_fingerprint=library_fingerprint(next_root),state="prepared")
        atomic_write_json(job/"report.json",report)
        return report
    except BaseException:
        report["state"]="failed"
        atomic_write_json(job/"report.json",report)
        shutil.rmtree(next_root)
        raise

def _sync(directory):
    fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)

def recover_corpus(data_dir: Path, identity: str) -> dict:
    job=_job(data_dir,identity);report=read_json(job/"report.json");live=Path(data_dir)/"library";previous=job/"previous-library"
    if report["state"]!="installing":return report
    if live.exists() and library_fingerprint(data_dir)==report["target_fingerprint"]:
        report["state"]="installed"
    elif not live.exists() and previous.exists():
        os.replace(previous,live);_sync(data_dir);_sync(job);report["state"]="prepared"
    elif library_fingerprint(data_dir)==report["base_fingerprint"] and (live.exists() or (not previous.exists() and (job/"next/library").is_dir())):
        report["state"]="prepared"
    else:raise ConflictError("安装恢复状态不明确，已保留所有目录。")
    atomic_write_json(job/"report.json",report)
    return report

def install_corpus(data_dir: Path, identity: str, *, writers_stopped: bool=False) -> dict:
    if not writers_stopped:raise ValidationError("请先停止工作台API和worker写者。")
    data_dir=Library(data_dir).data_dir;job=_job(data_dir,identity)
    with file_lock(data_dir/".corpus-install.lock"):
        report=recover_corpus(data_dir,identity)
        if report["state"]=="installed":return report
        if report["state"]!="prepared":raise ValidationError("导入尚未完成预检。")
        if library_fingerprint(data_dir)!=report["base_fingerprint"]:raise ConflictError("线上作品在预检后已变化，未安装。")
        if library_fingerprint(job/"next")!=report["target_fingerprint"]:raise ConflictError("预检库内容已经变化，未安装。")
        live=data_dir/"library";prepared=job/"next/library";previous=job/"previous-library"
        report["state"]="installing";atomic_write_json(job/"report.json",report)
        moved_old=moved_new=False
        try:
            if live.exists():os.replace(live,previous);moved_old=True;_sync(data_dir);_sync(job)
            os.replace(prepared,live);moved_new=True;_sync(data_dir);_sync(job/"next")
            report.update(state="installed",installed_at=utc_now());atomic_write_json(job/"report.json",report)
        except BaseException:
            if moved_new:os.replace(live,prepared)
            if moved_old:os.replace(previous,live)
            _sync(data_dir);_sync(job)
            report["state"]="prepared";atomic_write_json(job/"report.json",report)
            raise
        return report

def main(arguments=None):
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest="command",required=True)
    stage=sub.add_parser("stage");stage.add_argument("--bundle",type=Path,required=True)
    for name in ("install","recover","inspect"):
        command=sub.add_parser(name);command.add_argument("--id",required=True);command.add_argument("--writers-stopped",action="store_true")
    args=parser.parse_args(arguments);data_dir=Settings.from_env().data_dir
    if args.command=="stage":
        opener=gzip.open if args.bundle.suffix==".gz" else open
        with opener(args.bundle,"rb") as stream:
            result=stage_corpus(data_dir,stream,progress=lambda n: print(f"Staged {n} works",file=sys.stderr,flush=True) if n%25==0 else None)
    elif args.command=="inspect":
        result=read_json(_job(data_dir,args.id)/"report.json")
        if result["state"] not in {"prepared","installed","installing"}:raise ValidationError("导入任务尚未准备完成。")
    elif args.command=="install":result=install_corpus(data_dir,args.id,writers_stopped=args.writers_stopped)
    else:
        if not args.writers_stopped:raise ValidationError("请先停止工作台写者。")
        result=recover_corpus(data_dir,args.id)
    print(json.dumps({k:v for k,v in result.items() if k!="preserved_documents"},ensure_ascii=False))
    return 0

if __name__=="__main__":raise SystemExit(main())
