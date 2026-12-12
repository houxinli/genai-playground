"""译文的来源声明、未知字段和逐段归因。"""
from __future__ import annotations
import copy
from datetime import datetime
from .errors import ValidationError
from .storage import digest_json

_FIELDS={"schema_version","attestation_id","candidate_id","producer","purpose","parent_candidate_id",
         "task_id","task_digest","result_digest","result_candidate_key","legacy_label","knowledge_snapshot_id","created_at"}

def validate_attestation(record: dict) -> dict:
    try:
        if set(record)!=_FIELDS or type(record["schema_version"]) is not int or record["schema_version"]!=1: raise ValueError()
        producer=record["producer"]
        if set(producer)!={"type","name","model","harness"} or producer["type"] not in {"api","harness","human","legacy"}: raise ValueError()
        if not isinstance(producer["name"],str) or not producer["name"].strip(): raise ValueError()
        if any(producer[k] is not None and (not isinstance(producer[k],str) or not producer[k]) for k in ("model","harness")): raise ValueError()
        if not isinstance(record["purpose"],str) or not record["purpose"].strip(): raise ValueError()
        for field in _FIELDS-{"schema_version","producer"}:
            if record[field] is not None and not isinstance(record[field],str): raise ValueError()
        if not record["candidate_id"].startswith("cand_") or len(record["candidate_id"])!=69: raise ValueError()
        if producer["type"] in {"api","harness"} and any(not record[k] for k in ("task_id","task_digest","result_digest","result_candidate_key")): raise ValueError()
        moment=datetime.fromisoformat(record["created_at"])
        if moment.tzinfo is None: raise ValueError()
        core={k:v for k,v in record.items() if k not in {"schema_version","attestation_id"}}
        if record["attestation_id"]!="att_"+digest_json({"attestation_identity_version":"attestation-identity-v1",**core}): raise ValueError()
    except (KeyError,TypeError,ValueError,AttributeError):
        raise ValidationError("旧来源声明格式或哈希无效。") from None
    return record

def legacy_provenance(segments: list[dict], attestations: list[dict], *, legacy: dict) -> dict:
    selected={s["candidate_id"] for s in segments}
    origins={}
    by_candidate={}
    for record in attestations:
        if record.get("candidate_id") not in selected: continue
        validate_attestation(record)
        identity=record["attestation_id"]
        semantics="source_publication" if record["producer"]["type"]=="legacy" else "declared_completion"
        if record["created_at"].startswith("1970-"):semantics="unknown"
        completed=record["created_at"] if semantics=="declared_completion" else None
        origins[identity]={**record,"completed_at":completed,"time_semantics":semantics}
        by_candidate.setdefault(record["candidate_id"],set()).add(identity)
    body=[s for s in segments if s["kind"]=="body"]
    return {"schema_version":1,"origin":"legacy-current","quality_status":"unreviewed",
            "pipeline_id":"legacy-workspace","pipeline_version":None,"pipeline_status":"inferred",
            "prompt_sha256":None,"translation_completed_at":None,"legacy":legacy,
            "origins":dict(sorted(origins.items())),"attestations":sorted(origins),
            "segment_origins":[sorted(by_candidate.get(s["candidate_id"],())) for s in body],
            "metadata_origins":{s["kind"]:sorted(by_candidate.get(s["candidate_id"],())) for s in segments if s["kind"]!="body"}}

def validate_provenance(value: dict|None, segment_count: int) -> dict|None:
    if value is None: return None
    try:
        if value["schema_version"]!=1 or not isinstance(value["origins"],dict) or len(value["segment_origins"])!=segment_count: raise ValueError()
        if any(not isinstance(row,list) or any(not isinstance(k,str) or k not in value["origins"] for k in row) for row in value["segment_origins"]): raise ValueError()
        if any(not isinstance(v,dict) for v in value["origins"].values()): raise ValueError()
        for key,record in value["origins"].items():
            if key.startswith("att_"):
                validate_attestation({k:v for k,v in record.items() if k in _FIELDS})
                if key!=record["attestation_id"]: raise ValueError()
        digest_json(value)
    except (KeyError,TypeError,ValueError):
        raise ValidationError("译文溯源与正文段落不一致。") from None
    return copy.deepcopy(value)

def provenance_summary(value: dict|None) -> dict:
    if value and value.get("storage") == "sha256-json-v1":
        return copy.deepcopy(value["summary"])
    if not value:
        return {"available":False,"models":[],"executors":[],"unknown_model_segments":0,"ambiguous_segments":0,"manual_segments":0}
    models=set();executors=set();requested_models=set();response_models=set();unknown=ambiguous=manual=0
    for refs in value["segment_origins"]:
        declarations=[value["origins"][k] for k in refs]
        producers=[d.get("producer",d) for d in declarations]
        requested_models.update(d["model"] for d in declarations if d.get("kind")=="api" and d.get("model"))
        response_models.update(d["response_model"] for d in declarations if d.get("kind")=="api" and d.get("response_model"))
        known={p.get("model") for p in producers if p.get("model")}
        models.update(known);executors.update(p.get("name") or p.get("executor") for p in producers if p.get("name") or p.get("executor"))
        is_manual=any(p.get("type",p.get("kind"))=="human" for p in producers)
        manual+=is_manual
        unknown+=not known and not is_manual
        signatures={(p.get("type",p.get("kind")),p.get("name",p.get("executor")),p.get("model")) for p in producers}
        ambiguous+=len(signatures)>1
    return {"available":True,"models":sorted(models),"executors":sorted(executors),
            "requested_models":sorted(requested_models),"response_models":sorted(response_models),
            "unknown_model_segments":unknown,"ambiguous_segments":ambiguous,"manual_segments":manual,
            "segments":len(value["segment_origins"]),"origin":value.get("origin"),
            "legacy_version_created_at":value.get("legacy",{}).get("version_created_at"),"quality_status":value.get("quality_status","unreviewed"),
            "pipeline_id":value.get("pipeline_id"),"pipeline_version":value.get("pipeline_version"),
            "pipeline_status":value.get("pipeline_status"),"prompt_sha256":value.get("prompt_sha256"),
            "selection_reason":value.get("legacy",{}).get("selection_reason"),
            "legacy_version_id":value.get("legacy",{}).get("version_id"),
            "translation_completed_at":value.get("translation_completed_at")}

def provenance_reference(value: dict, count: int) -> dict:
    validate_provenance(value, count)
    return {"schema_version":1, "storage":"sha256-json-v1", "sha256":digest_json(value), "summary":provenance_summary(value)}

def derive_provenance(base: dict|None, count: int, indices: list[int], origin: dict, *, extra: dict|None=None) -> dict:
    value=validate_provenance(base,count) or {"schema_version":1,"origins":{},"segment_origins":[[] for _ in range(count)],"metadata_origins":{}}
    identity="origin_"+digest_json(origin)
    value["origins"][identity]=copy.deepcopy(origin)
    for index in indices:
        if type(index) is not int or not 0<=index<count: raise ValidationError("溯源段号无效。")
        value["segment_origins"][index]=[identity]
    if extra: value.update(extra)
    return value
