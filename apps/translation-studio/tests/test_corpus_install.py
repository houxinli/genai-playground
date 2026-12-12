import io,json
import pytest
from studio.corpus_install import stage_corpus,install_corpus,library_fingerprint
from studio.library import Library
from studio.storage import digest_json
from studio.errors import ConflictError,StudioError

def record(identity="1",translations=None):
 value={"schema_version":1,"kind":"document","source":{"provider":"pixiv","creator_id":"10","source_id":identity,
        "title":"合成","text":"雨。","metadata":{"creator_name":"合成作者"}},"translations":translations,"provenance":None}
 return {**value,"record_sha256":digest_json(value)}
def stream(*items):return io.BytesIO(b"".join(json.dumps(r,ensure_ascii=False).encode()+b"\n" for r in items))

def test_staging_is_read_only_and_install_enriches_only_same_bootstrap(tmp_path):
 lib=Library(tmp_path);r=record(translations=["雨。"])
 old=lib.create_published(r["source"],r["translations"],producer={"name":"paperbridge-snapshot"})
 before=library_fingerprint(tmp_path)
 report=stage_corpus(tmp_path,stream(r,record("2")))
 assert library_fingerprint(tmp_path)==before
 assert report["created"]==1 and report["enriched"]==1
 install_corpus(tmp_path,report["id"],writers_stopped=True)
 assert len(lib.list_documents())==2
 assert len(lib.get_document(old["document_id"])["versions"])==1
 replay=stage_corpus(tmp_path,stream(r,record("2")))
 install_corpus(tmp_path,replay["id"],writers_stopped=True)
 assert len(lib.list_documents())==2 and len(lib.get_document(old["document_id"])["versions"])==1

def test_manual_current_is_preserved_and_concurrent_edits_abort_install(tmp_path):
 lib=Library(tmp_path);r=record(translations=["下雨。"])
 old=lib.create_published(r["source"],r["translations"],producer={"name":"paperbridge-snapshot"})
 manual=lib.edit(old["document_id"],0,"人工修订。",old["version_id"])
 report=stage_corpus(tmp_path,stream(r))
 assert report["preserved"]==1
 lib.edit(old["document_id"],0,"更新的人工修订。",manual["id"])
 before=library_fingerprint(tmp_path)
 with pytest.raises(ConflictError):install_corpus(tmp_path,report["id"],writers_stopped=True)
 assert library_fingerprint(tmp_path)==before

def test_install_failure_restores_original_library(tmp_path,monkeypatch):
 import studio.corpus_install as module
 lib=Library(tmp_path);r=record(translations=["下雨。"])
 old=lib.create_published(r["source"],r["translations"],producer={"name":"paperbridge-snapshot"})
 report=stage_corpus(tmp_path,stream(r,record("2")));before=library_fingerprint(tmp_path)
 replace=module.os.replace;failed=False
 def fail(src,dst,*a,**kw):
  nonlocal failed
  if str(src).endswith("/next/library") and not failed:
   failed=True;raise OSError("simulated switch interruption")
  return replace(src,dst,*a,**kw)
 monkeypatch.setattr(module.os,"replace",fail)
 with pytest.raises(StudioError):install_corpus(tmp_path,report["id"],writers_stopped=True)
 assert library_fingerprint(tmp_path)==before
 assert lib.get_document(old["document_id"])["current_version_id"]==old["version_id"]

def test_tampered_bundle_and_unquiesced_install_rejected(tmp_path):
 from studio.errors import ValidationError
 r=record();r["source"]["text"]="changed"
 with pytest.raises(ValidationError):stage_corpus(tmp_path,stream(r))
 assert Library(tmp_path).list_documents()==[]
 report=stage_corpus(tmp_path,stream(record()))
 with pytest.raises(ValidationError):install_corpus(tmp_path,report["id"],writers_stopped=False)
