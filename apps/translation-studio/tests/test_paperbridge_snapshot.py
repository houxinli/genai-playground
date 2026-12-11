import copy
import pytest
from studio.library import Library
from studio.paperbridge_snapshot import import_snapshot
from studio.config import Settings
from studio.errors import ValidationError
from studio.packaging import PackageService

def work():
 return {"key":"pixiv:12:34","creator_name":"合成作者","title":"雨","title_zh":"细雨","version_id":"version_old",
 "segments":[{"n":0,"kind":"metadata.title","src":"雨","zh":"细雨"},{"n":3,"kind":"body","src":"庭に雨。","zh":"庭院里下着雨。"},{"n":4,"kind":"body","src":"傘を開く。","zh":"打开伞。"}]}

def test_snapshot_copies_complete_body_and_replay_preserves_manual_edit(tmp_path):
 lib=Library(tmp_path/"data"); original=work(); before=copy.deepcopy(original)
 result=import_snapshot(lib,original); assert result["status"]=="created"
 doc=lib.get_document(result["document_id"])
 assert (doc["provider"],doc["creator_id"],doc["source_id"])==("pixiv","12","34")
 assert [x["source"] for x in doc["segments"]]==["庭に雨。","傘を開く。"]
 assert [x["text"] for x in doc["segments"]]==["庭院里下着雨。","打开伞。"]
 assert doc["metadata"]["title_zh"]=="细雨"
 changed=lib.edit(doc["id"],0,"院子里下雨了。",doc["current_version_id"])
 assert import_snapshot(lib,original)["status"]=="existing"
 assert lib.get_document(doc["id"])["current_version_id"]==changed["id"]
 assert original==before
 pkg=PackageService(lib,tmp_path/"data").build([doc["id"]],"zh","txt","合成合集")
 assert "细雨" in PackageService(lib,tmp_path/"data").package_path(pkg["id"]).read_text()

def test_invalid_snapshot_never_creates_partial_source(tmp_path):
 lib=Library(tmp_path/"data"); data=work(); data["segments"][-1]["zh"]=""
 with pytest.raises(ValidationError):import_snapshot(lib,data)
 assert lib.list_documents()==[]

def test_secret_file_is_private_runtime_configuration(tmp_path,monkeypatch):
 file=tmp_path/"token";file.write_text("synthetic-service-key\n")
 monkeypatch.delenv("STUDIO_ACCESS_TOKEN",raising=False);monkeypatch.setenv("STUDIO_ACCESS_TOKEN_FILE",str(file))
 assert Settings.from_env().access_token=="synthetic-service-key"
 monkeypatch.setenv("STUDIO_ACCESS_TOKEN","other")
 with pytest.raises(ValidationError):Settings.from_env()

def test_public_integration_config_never_returns_internal_key(tmp_path):
 from fastapi.testclient import TestClient
 from studio.api import create_app
 with TestClient(create_app(Settings(data_dir=tmp_path/"data",access_token="private-internal-fixture"))) as client:
  assert client.get("/integration.json").json()=={"auth_mode":"token"}
  assert client.get("/api/v1/documents").status_code==401

@pytest.mark.parametrize("bad", ["one\ntwo", "one\rtwo", "one\u2028two"])
def test_multiline_snapshot_source_never_creates_partial_work(tmp_path,bad):
 lib=Library(tmp_path/"data"); value=work(); value["segments"][1]["src"]=bad
 with pytest.raises(ValidationError):import_snapshot(lib,value)
 assert lib.list_documents()==[]

def test_container_source_layout_does_not_assume_repository_depth(tmp_path,monkeypatch):
 import studio.config as module
 monkeypatch.setattr(module,"__file__","/app/studio/config.py")
 assert Settings(data_dir=tmp_path/"data").data_dir==tmp_path/"data"
 with pytest.raises(ValidationError):
  Settings(data_dir=tmp_path/"repo/tasks/translation/data")

@pytest.mark.parametrize("target", ["current.json","document.json"])
def test_snapshot_interrupted_commit_retries_complete_without_partial_document(tmp_path,monkeypatch,target):
 import studio.storage as storage
 from studio.errors import StudioError
 lib=Library(tmp_path/"data")
 replace=storage.os.replace
 def fail(src,dst,**kwargs):
  if dst==target: raise OSError("simulated interruption")
  return replace(src,dst,**kwargs)
 with monkeypatch.context() as patch:
  patch.setattr(storage.os,"replace",fail)
  with pytest.raises(StudioError): import_snapshot(lib,work())
 assert lib.list_documents()==[]
 outcome=import_snapshot(lib,work())
 assert outcome["status"]=="created"
 doc=lib.get_document(outcome["document_id"])
 assert doc["current_version_id"] and len(doc["segments"])==2
 assert all(s["text"] for s in doc["segments"])
