import concurrent.futures
import json
import pytest
from fastapi.testclient import TestClient
from studio.readings import reading_spans, ReadingService, MAX_SEGMENT_BYTES
from studio.api import create_app
from studio.config import Settings
from studio.library import Library

def test_real_dictionary_has_hiragana_and_preserves_every_character():
 text=" 😀東京で日本語を勉強します。\t食べる。\r\n"
 spans=reading_spans(text)
 assert "".join(s["text"] for s in spans)==text
 assert any(s["text"]=="東京" and s["reading"]=="とうきょう" for s in spans)
 assert all(not s["reading"] or all("ぁ"<=c<="ゖ" or c in "ーゝゞ" for c in s["reading"]) for s in spans)

@pytest.mark.parametrize("text",[""," \t\r\n","カタカナ only <script>x</script>","𠮷😀田　食べ物","彼は取り戻す。"])
def test_surface_is_never_normalized_or_dropped(text):
 assert "".join(s["text"] for s in reading_spans(text))==text

def test_oov_and_invalid_offsets_do_not_invent_readings():
 class Token:
  def begin(self):return 0
  def end(self):return 2
  def surface(self):return "未知"
  def reading_form(self):return "ミチ"
  def is_oov(self):return True
 assert reading_spans("未知",tokenize=lambda _: [Token()])==[{"text":"未知","reading":None}]
 assert reading_spans("別語",tokenize=lambda _: [Token()]) is None

def test_service_bounds_and_failure_leave_original_available():
 service=ReadingService(analyze=lambda text: (_ for _ in ()).throw(RuntimeError("private-body")))
 source={"id":"r","title":"title","segments":[{"index":0,"source":"漢字"}]}
 result=service.page(source,0,60)
 assert result["segments"][0]["spans"] is None and "private-body" not in json.dumps(result)
 result=ReadingService().page({"id":"r","title":"x","segments":[{"index":0,"source":"漢"*(MAX_SEGMENT_BYTES//3+1)}]},0,60)
 assert result["segments"][0]["status"]=="too_long"

def test_readings_are_authenticated_revision_bound_and_read_only(tmp_path):
 lib=Library(tmp_path);doc=lib.ingest({"provider":"local","creator_id":"a","source_id":"b","title":"東京","text":"日本語。"})
 old=doc["revision_id"];lib.ingest({"provider":"local","creator_id":"a","source_id":"b","title":"雨","text":"雨です。"})
 before={str(p):p.read_bytes() for p in tmp_path.rglob("*.json")}
 with TestClient(create_app(Settings(data_dir=tmp_path,access_token="fixture"))) as client:
  url=f"/api/v1/documents/{doc['id']}/readings?revision_id={old}"
  assert client.get(url).status_code==401
  headers={"Authorization":"Bearer fixture"}
  data=client.get(url,headers=headers).json()
  assert data["revision_id"]==old and "".join(s["text"] for s in data["segments"][0]["spans"])=="日本語。"
  assert client.get(url+"&limit=61",headers=headers).status_code==422
  assert client.get(url.replace(old,"0"*64),headers=headers).status_code==404
 assert {str(p):p.read_bytes() for p in tmp_path.rglob("*.json")}==before

def test_concurrent_readings_do_not_mix_sources():
 texts=["東京で学ぶ。","京都の雨。"]*6
 with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool: results=list(pool.map(reading_spans,texts))
 assert ["".join(s["text"] for s in spans) for spans in results]==texts
