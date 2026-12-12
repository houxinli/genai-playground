import json
import httpx
import pytest
from fastapi.testclient import TestClient
from studio.api import create_app
from studio.config import Settings
from studio.library import Library
from studio.provenance import legacy_provenance, provenance_summary
from studio.packaging import PackageService
from studio.errors import ConflictError,StudioError
from test_corpus import attestation
from test_translation import setup,response

def seed(tmp_path):
 lib=Library(tmp_path);candidate="cand_"+"a"*64
 provenance=legacy_provenance([{"kind":"body","index":i,"candidate_id":candidate} for i in range(2)],
                           [attestation(candidate,None,"legacy-engine")],legacy={"version_id":"old"})
 source={"provider":"pixiv","creator_id":"10","source_id":"20","title":"合成","text":"甲\n乙","metadata":{"creator_name":"合成作者"}}
 result=lib.create_published(source,["一","二"],producer={"name":"legacy-current"},provenance=provenance)
 return lib,result,provenance

def test_baseline_manual_and_summary_round_trip(tmp_path):
 lib,result,p=seed(tmp_path)
 version=lib.get_version(result["document_id"],result["version_id"])
 assert version["provenance"]==p and version["parent_version_id"] is None
 assert lib.get_summary(result["document_id"])["creator_name"]=="合成作者"
 changed=lib.edit(result["document_id"],0,"人工修改",result["version_id"])
 assert changed["provenance"]["segment_origins"][1]==p["segment_origins"][1]
 summary=provenance_summary(changed["provenance"])
 assert summary["manual_segments"]==1 and summary["unknown_model_segments"]==1
 doc=lib.get_document(result["document_id"])
 assert doc["versions"][0]["provenance_summary"]["available"]
 assert "origins" not in json.dumps(doc["versions"])

def test_protected_provenance_and_package_manifest(tmp_path):
 lib,result,p=seed(tmp_path);did,vid=result["document_id"],result["version_id"]
 with TestClient(create_app(Settings(data_dir=tmp_path,access_token="fixture"))) as c:
  url=f"/api/v1/documents/{did}/versions/{vid}/provenance"
  assert c.get(url).status_code==401
  headers={"Authorization":"Bearer fixture"}
  assert c.get(url,headers=headers).json()["provenance"]==p
  d=c.get(f"/api/v1/documents/{did}",headers=headers).json()
  assert d["selected_version"]["provenance_summary"]["unknown_model_segments"]==2
  assert "attestations" not in json.dumps(d)
  pkg=PackageService(lib,tmp_path).build([did],"zh","txt","Fixture")
  assert pkg["documents"][0]["provenance"]["sha256"]
  assert c.get(f"/api/v1/packages/{pkg['id']}/manifest",headers=headers).json()["documents"][0]["provenance"]["sha256"]
  assert c.get(f"/api/v1/packages/{pkg['id']}/provenance",headers=headers).content.startswith(b"PK")
  assert "attestations" not in c.get("/api/v1/packages",headers=headers).text

def test_api_partial_keeps_previous_segment_provenance_and_records_pipeline(tmp_path):
 lib,did,service,args=setup(tmp_path,lambda r:response("译句"))
 initial=service.translate(did,**args)
 assert initial["provenance"]["pipeline_version"] and initial["provenance"]["prompt_sha256"]
 before=initial["provenance"]["segment_origins"]
 args["checkpoint_path"]=tmp_path/"runs"/("b"*64)/"checkpoint.json"
 partial=service.translate(did,base_version_id=initial["id"],segment_indices=[1],**args)
 assert partial["provenance"]["segment_origins"][0]==before[0]
 assert partial["provenance"]["segment_origins"][1]!=before[1]
 assert partial["provenance"]["segment_origins"][2]==before[2]

def test_prompt_change_cannot_resume_old_checkpoint(tmp_path,monkeypatch):
 import studio.translation as module
 calls=[]
 def handler(r):
  calls.append(r);return response("译句") if len(calls)==1 else httpx.Response(400)
 lib,did,service,args=setup(tmp_path,handler)
 with pytest.raises(StudioError):service.translate(did,**args)
 monkeypatch.setattr(module,"_SYSTEM",module._SYSTEM+" 新规则")
 with pytest.raises(ConflictError):service.translate(did,**args)
 assert len(calls)==2


def test_reading_does_not_load_provenance_evidence_blobs(tmp_path,monkeypatch):
 import studio.library as module
 lib,result,p=seed(tmp_path)
 file=tmp_path/"library"/result["document_id"]/"versions"/(result["version_id"]+".json")
 stored=json.loads(file.read_text())
 assert stored["provenance"]["sha256"]
 read=module.read_json
 def guarded(path):
  assert path.parent.name!="provenance","Reader loaded full evidence blob"
  return read(path)
 with monkeypatch.context() as patch:
  patch.setattr(module,"read_json",guarded)
  assert lib.get_document(result["document_id"])["segments"][0]["text"]=="一"
 assert lib.get_version(result["document_id"],result["version_id"])["provenance"]==p

def test_full_translation_after_source_change_starts_fresh_lineage(tmp_path):
 lib,did,service,args=setup(tmp_path,lambda r:response("译句"))
 first=service.translate(did,**args)
 from test_translation import SOURCE
 lib.ingest(dict(SOURCE,text="新しい原文"))
 args["checkpoint_path"]=tmp_path/"runs"/("c"*64)/"checkpoint.json"
 second=service.translate(did,base_version_id=first["id"],**args)
 assert len(second["provenance"]["segment_origins"])==1
 assert not set(first["provenance"]["origins"])&set(second["provenance"]["origins"])

def test_packaging_keeps_small_manifest_and_exports_evidence_separately(tmp_path):
 import io,zipfile
 lib,result,p=seed(tmp_path);pkg=PackageService(lib,tmp_path).build([result["document_id"]],"zh","txt","Fixture")
 assert "origins" not in json.dumps(pkg)
 with zipfile.ZipFile(PackageService(lib,tmp_path).provenance_path(pkg["id"])) as archive:
  manifest=json.loads(archive.read("manifest.json"))
  ref=manifest["documents"][0]["provenance"]
  assert json.loads(archive.read("provenance-"+ref["sha256"]+".json"))==p


def test_requested_and_returned_models_are_not_conflated(tmp_path):
 def handler(request):
  data=response("译句").json();data["model"]="returned-model";return httpx.Response(200,json=data)
 lib,did,service,args=setup(tmp_path,handler)
 value=service.translate(did,**args)
 summary=provenance_summary(value["provenance"])
 assert summary["requested_models"]==["test-model"]
 assert summary["response_models"]==["returned-model"]
