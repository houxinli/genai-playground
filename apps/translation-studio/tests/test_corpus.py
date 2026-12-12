import json
from pathlib import Path
import pytest
from studio.corpus import export_corpus
from studio.provenance import validate_attestation, legacy_provenance, provenance_summary
from studio.errors import ValidationError
from studio.storage import digest_json
from test_migration import _workspace, _file_hashes

def records(path): return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
def attestation(candidate,model=None,name="old-import",kind="legacy"):
 core={"candidate_id":candidate,"producer":{"type":kind,"name":name,"model":model,"harness":None},
       "purpose":"legacy" if kind=="legacy" else "translate","parent_candidate_id":None,"task_id":None,
       "task_digest":None,"result_digest":None,"result_candidate_key":None,"legacy_label":"old",
       "knowledge_snapshot_id":None,"created_at":"2005-01-01T00:00:00Z"}
 if kind=="api":
  core.update(task_id="task-fixture",task_digest="d"*64,result_digest="e"*64,result_candidate_key="key-fixture")
 return {"schema_version":1,"attestation_id":"att_"+digest_json({"attestation_identity_version":"attestation-identity-v1",**core}),**core}

def test_current_only_export_does_not_require_parent_history(tmp_path):
 root=tmp_path/"legacy";version=_workspace(root)
 store=root/"workspaces/pixiv-10/store"
 p=store/"document-version/pixiv/10/20.jsonl";p.write_text(json.dumps(version)+"\n")
 before=_file_hashes(root);out=tmp_path/"bundle.jsonl"
 report=export_corpus(root,out)
 data=records(out);works=[x for x in data if x["kind"]=="document"]
 assert report["documents"]==1 and report["translated"]==1
 assert len(works)==1 and works[0]["translations"]==["春天到了。","花开了。"]
 provenance=works[0]["provenance"]
 assert provenance["legacy"]["version_id"]==version["version_id"]
 assert provenance["legacy"]["parent_version_id"]==version["parent_version_id"]
 assert _file_hashes(root)==before

def test_published_collection_resolves_conflicting_currents(tmp_path):
 root=tmp_path/"legacy";wanted=_workspace(root)
 _workspace(root,name="single-experiment",other_current=True)
 p=root/"workspaces/_collection-10/collection_manifest.json";p.parent.mkdir()
 p.write_text(json.dumps({"provider":"pixiv","creator_id":"10","author_name":"Fixture",
                         "documents":[{"source_id":"20","version_id":wanted["version_id"]}]}))
 out=tmp_path/"bundle";report=export_corpus(root,out)
 work=next(x for x in records(out) if x["kind"]=="document")
 assert work["translations"]==["春天到了。","花开了。"]
 assert work["provenance"]["legacy"]["selection_reason"]=="published_collection_current"
 assert len(report["resolved_conflicts"])==1

def test_source_only_and_secret_exclusion(tmp_path):
 root=tmp_path/"legacy";p=root/"pixiv/10/20.txt";p.parent.mkdir(parents=True)
 p.write_text("---\nnovel_id: 20\nauthor:\n  id: 10\n  name: Fixture\ntitle: 雨\n---\n雨です。\n")
 (root/"config.json").write_text('{"secret":"must-not-be-read"}')
 (root/"pixiv/10_bilingual").mkdir();(root/"pixiv/10_bilingual/20.txt").write_text("output-copy")
 out=tmp_path/"bundle";report=export_corpus(root,out)
 work=next(x for x in records(out) if x["kind"]=="document")
 assert report["documents"]==1 and report["translated"]==0
 assert work["translations"] is None and work["source"]["provider"]=="pixiv"
 assert all("config" not in x["path"] and "bilingual" not in x["path"] for x in report["source_assets"])
 assert "must-not-be-read" not in out.read_text()

def test_attestation_digest_and_unknown_model_semantics():
 value=attestation("cand_"+"a"*64)
 assert validate_attestation(value)==value
 bad={**value,"created_at":"2026-01-01T00:00:00Z"}
 with pytest.raises(ValidationError):validate_attestation(bad)
 p=legacy_provenance([{"index":0,"candidate_id":value["candidate_id"],"kind":"body"}],[value],legacy={})
 summary=provenance_summary(p)
 assert summary["models"]==[] and summary["unknown_model_segments"]==1
 assert summary["executors"]==["old-import"]
 assert p["origins"][value["attestation_id"]]["completed_at"] is None
 assert p["origins"][value["attestation_id"]]["time_semantics"]=="source_publication"

def test_multiple_attestations_keep_all_sources_and_epoch_is_unknown():
 candidate="cand_"+"a"*64
 first=attestation(candidate);second=attestation(candidate,"model-fixture","engine","api")
 epoch=attestation(candidate,None,"epoch");core={k:v for k,v in epoch.items() if k not in ("attestation_id","schema_version")}
 core["created_at"]="1970-01-01T00:00:00Z"
 epoch={**core,"schema_version":1,"attestation_id":"att_"+digest_json({"attestation_identity_version":"attestation-identity-v1",**core})}
 p=legacy_provenance([{"index":0,"candidate_id":candidate,"kind":"body"}],[second,first,second,epoch],legacy={})
 assert len(p["attestations"])==3 and len(p["segment_origins"][0])==3
 summary=provenance_summary(p)
 assert summary["models"]==["model-fixture"] and summary["ambiguous_segments"]==1
 assert p["origins"][epoch["attestation_id"]]["completed_at"] is None
