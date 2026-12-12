"""只读导出完整原文与明确发布的单份译文，不迁移旧版本链。"""
from __future__ import annotations
import argparse
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit, parse_qsl
from .errors import ValidationError
from .legacy_workspace import _candidate, _decode, _evaluation, _revision_source, _version
from .migration import parse_txt_source, _CREDENTIAL
from .provenance import legacy_provenance
from .storage import canonical_json, digest_json, atomic_write_json

def export_corpus(root: Path, output: Path) -> dict:
    root=Path(root).resolve();output=Path(output).resolve()
    if output.is_relative_to(root): raise ValidationError("导出文件不能写入旧库。")
    assets={};sources={};stores=defaultdict(list);published=defaultdict(set);author_names={}
    report={"schema_version":1,"documents":0,"translated":0,"source_only":0,"authors":[],
            "resolved_conflicts":[],"unresolved_conflicts":[],"unresolved_sources":[],"redacted_metadata":[],"source_assets":[]}
    def read(path):
        relative=path.relative_to(root)
        if any(_CREDENTIAL.search(part) for part in relative.parts):
            raise ValidationError("不读取凭据路径。")
        if any((root/Path(*relative.parts[:i])).is_symlink() for i in range(1,len(relative.parts)+1)): raise ValidationError("旧库不允许符号链接。")
        raw=path.read_bytes()
        if len(raw)>128*1024*1024: raise ValidationError("旧分片超过大小限制。")
        assets[relative.as_posix()]=hashlib.sha256(raw).hexdigest()
        try:return raw.decode("utf-8-sig")
        except UnicodeError:raise ValidationError("旧文件不是有效UTF-8。") from None
    def lines(path):
        if not path.exists():return []
        return [_decode(line) for line in read(path).splitlines() if line.strip()]
    def unique(records,key):
        result={}
        for record in records:
            identity=record[key]
            if identity in result and result[identity]!=record:raise ValidationError("同一旧工件ID对应不同内容。")
            result[identity]=record
        return result
    for provider in ("pixiv","fanbox"):
        directory=root/provider
        if not directory.exists():continue
        for creator in sorted(directory.iterdir()):
            if not creator.is_dir() or creator.is_symlink() or not re.fullmatch(r"[A-Za-z0-9_-]+",creator.name):continue
            if provider=="pixiv" and not creator.name.isdigit():continue
            if any(word in creator.name for word in ("_bilingual","_trial","_zh","_fixed")):continue
            for path in sorted(creator.glob("*.txt")):
                if _CREDENTIAL.search(path.name):continue
                source=parse_txt_source(read(path),path.name)
                if source["provider"]!=provider or source["creator_id"]!=creator.name:continue
                identity=(provider,creator.name,source["source_id"])
                if identity in sources and sources[identity]!=source:raise ValidationError("同一作品的原文副本不一致。")
                sources[identity]=source
    for path in sorted((root/"workspaces").glob("*/collection_manifest.json")):
        manifest=_decode(read(path))
        provider,creator=manifest["provider"],str(manifest["creator_id"])
        author_names[(provider,creator)]=manifest.get("author_name","")
        for doc in manifest.get("documents",[]):published[(provider,creator,str(doc["source_id"]))].add(doc["version_id"])
    for path in sorted((root/"workspaces").glob("*/store/refs/*/*/*.json")):
        store=path.parents[3];identity=(path.parts[-3],path.parts[-2],path.stem)
        if identity[0] not in {"pixiv","fanbox"}:continue
        ref=_decode(read(path))
        if ref.get("document_id")!=":".join(identity):raise ValidationError("旧当前引用身份无效。")
        versions=unique(lines(store/"document-version"/identity[0]/identity[1]/(identity[2]+".jsonl")),"version_id")
        if ref.get("version_id") not in versions:raise ValidationError("旧当前版本缺失。")
        raw_version=versions[ref["version_id"]]
        revisions=unique(lines(store/"document-revision"/identity[0]/identity[1]/(identity[2]+".jsonl")),"revision_id")
        raw_revision=revisions[raw_version["revision_id"]];source=_revision_source(raw_revision,identity)
        revision_segments={raw_revision["revision_id"]:{s["segment_id"]:s for s in raw_revision["segments"]}}
        selected=set(raw_version["selections"].values())
        required=selected | {d.get("incumbent_candidate_id") for d in raw_version["selection_decisions"].values() if d.get("incumbent_candidate_id")}
        candidate_path=store/"candidate"/identity[0]/identity[1]/(identity[2]+".jsonl")
        raw_candidates=unique(lines(candidate_path),"candidate_id")
        candidates={k:_candidate(v,revision_segments) for k,v in raw_candidates.items() if k in required}
        eval_ids={eid for decision in raw_version["selection_decisions"].values() for eid in decision["evaluation_ids"]}
        evaluations={k:_evaluation(v) for k,v in unique(lines(store/"evaluation"/identity[0]/identity[1]/(identity[2]+".jsonl")),"evaluation_id").items() if k in eval_ids}
        for evaluation in evaluations.values():
            cid=evaluation["candidate_id"]
            if cid not in candidates:
                candidates[cid]=_candidate(raw_candidates[cid],revision_segments)
        version=_version(raw_version,revision_segments,candidates,evaluations)
        stores[identity].append({"store":store,"source":source,"version":version,"raw_revision":raw_revision,
                                "raw_version":raw_version,"ref":ref,"evaluations":evaluations})
    # 没有current的规范源也纳入原文库；本次不从历史版本猜译文。
    for path in sorted((root/"workspaces").glob("*/store/document-revision/*/*/*.jsonl")):
        identity=(path.parts[-3],path.parts[-2],path.stem)
        if identity in sources or identity in stores:continue
        revisions=lines(path)
        if revisions:
            choices=[_revision_source(v,identity) for v in revisions]
            if len({digest_json(v) for v in choices})>1:
                report["unresolved_sources"].append({"document_id":":".join(identity),"reason":"multiple_unpublished_sources"})
                continue
            sources[identity]=choices[0]
    output.parent.mkdir(parents=True,exist_ok=True);temp=output.with_name(output.name+".partial")
    if temp.exists():raise ValidationError("导出临时文件已存在。")
    counts=defaultdict(lambda:{"works":0,"translated":0})
    try:
        with temp.open("xb") as stream:
            for identity in sorted(set(sources)|set(stores)):
                variants=stores.get(identity,[]);by_version=defaultdict(list)
                for item in variants:by_version[item["raw_version"]["version_id"]].append(item)
                chosen=None;reason="unique_current"
                if len(by_version)==1:chosen=next(iter(by_version))
                elif len(by_version)>1:
                    matches=set(by_version)&published[identity]
                    if len(matches)==1:
                        chosen=next(iter(matches));reason="published_collection_current"
                        report["resolved_conflicts"].append({"document_id":":".join(identity),"selected":chosen,"other_versions":sorted(set(by_version)-{chosen}),"reason":reason})
                    else:report["unresolved_conflicts"].append({"document_id":":".join(identity),"versions":sorted(by_version)})
                source=sources.get(identity);translations=None;provenance=None
                if chosen:
                    chosen_variants=by_version[chosen];item=chosen_variants[0];source=item["source"]
                    version=item["version"];translations=version["translations"]
                    body_index=0;segment_map=[]
                    for segment in item["raw_revision"]["segments"]:
                        segment_map.append({"kind":segment["kind"],"index":body_index if segment["kind"]=="body" else None,
                          "legacy_segment_id":segment["segment_id"],"source_hash":segment["source_hash"],
                          "candidate_id":item["raw_version"]["selections"][segment["segment_id"]]})
                        if segment["kind"]=="body":body_index+=1
                    wanted={s["candidate_id"] for s in segment_map};attestations={}
                    for variant in chosen_variants:
                        ap=variant["store"]/"attestation"/identity[0]/identity[1]/(identity[2]+".jsonl")
                        for record in lines(ap):
                            if record.get("candidate_id") in wanted:
                                aid=record["attestation_id"]
                                if aid in attestations and attestations[aid]!=record:raise ValidationError("来源声明ID冲突。")
                                attestations[aid]=record
                    legacy={**version["legacy"],"selection_reason":reason,"selected_segments":segment_map,
                            "version_created_at":version["created_at"],"published_at":item["ref"].get("published_at"),
                            "alternative_current_ids":sorted(set(by_version)-{chosen}),
                            "evaluations":list(item["evaluations"].values()),
                            "source_assets":[{"path":p,"sha256":h} for p,h in assets.items() if any(p.startswith(str(v["store"].relative_to(root))+"/") and Path(p).stem==identity[2] for v in chosen_variants)]}
                    provenance=legacy_provenance(segment_map,list(attestations.values()),legacy=legacy)
                    source["metadata"]["title_zh"]=version["legacy"]["metadata_translations"].get("metadata.title","")
                if source is None:
                    choices={digest_json(v["source"]):v["source"] for v in variants}
                    if len(choices)==1:source=next(iter(choices.values()))
                    else:
                        report["unresolved_sources"].append({"document_id":":".join(identity),"reason":"conflicting_workspace_sources"})
                        continue
                source["metadata"]=dict(source.get("metadata",{}))
                name=author_names.get(identity[:2])
                if name:source["metadata"]["creator_name"]=name
                def sanitize(value, location):
                    if isinstance(value,dict):
                        clean={}
                        for key,item in value.items():
                            sensitive_url = False
                            if isinstance(item, str) and item.startswith(("https://", "http://")):
                                parsed = urlsplit(item)
                                sensitive_url = bool(parsed.username or parsed.password or any(_CREDENTIAL.search(k) or k.lower() == "authorization" for k, _ in parse_qsl(parsed.query)))
                            if _CREDENTIAL.search(key) or key.lower() in {"authorization","auth","bearer"} or sensitive_url:
                                report["redacted_metadata"].append({"document_id":":".join(identity),"field":location+"."+key})
                            else:clean[key]=sanitize(item,location+"."+key)
                        return clean
                    if isinstance(value,list):return [sanitize(item,location+"[]") for item in value]
                    return value
                source["metadata"]=sanitize(source["metadata"],"metadata")
                if provenance is not None:
                    before_redaction = len(report["redacted_metadata"])
                    provenance["legacy"] = sanitize(provenance["legacy"], "provenance.legacy")
                    if len(report["redacted_metadata"]) > before_redaction:
                        provenance["legacy"]["redacted_fields"] = [item["field"] for item in report["redacted_metadata"][before_redaction:]]
                record={"schema_version":1,"kind":"document","source":source,"translations":translations,"provenance":provenance}
                record["record_sha256"]=digest_json(record)
                stream.write(canonical_json(record)+b"\n")
                report["documents"]+=1;report["translated"]+=translations is not None
                counts[identity[:2]]["works"]+=1;counts[identity[:2]]["translated"]+=translations is not None
            report["source_only"]=report["documents"]-report["translated"]
            report["authors"]=[{"provider":p,"creator_id":c,**stats} for (p,c),stats in sorted(counts.items())]
            report["source_assets"]=[{"path":p,"sha256":h} for p,h in sorted(assets.items())]
            stream.flush();os.fsync(stream.fileno())
        os.replace(temp,output)
    finally:
        if temp.exists():temp.unlink()
    return report

def main(arguments=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source",type=Path,required=True);parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--report",type=Path,required=True)
    args=parser.parse_args(arguments)
    root=args.source.resolve();output=args.output.resolve();report=args.report.resolve()
    if args.report.is_symlink() or report.is_relative_to(root) or output.is_relative_to(root) or report==output:
        raise ValidationError("输出包和报告必须独立且位于旧库之外。")
    if report.exists() and output.exists() and report.samefile(output):
        raise ValidationError("报告不能覆盖导出包。")
    result=export_corpus(root,output)
    atomic_write_json(report,result)
    print(json.dumps({k:v for k,v in result.items() if k!="source_assets"},ensure_ascii=False))
    return 0

if __name__=="__main__":raise SystemExit(main())
