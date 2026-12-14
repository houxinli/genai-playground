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

def test_zero_width_punctuation_after_ellipsis_preserves_neighbors():
 class Token:
  def __init__(self,a,b,t,r):self.a,self.b,self.t,self.r=a,b,t,r
  def begin(self):return self.a
  def end(self):return self.b
  def surface(self):return self.t
  def reading_form(self):return self.r
  def is_oov(self):return False
  def part_of_speech(self):return ("補助記号","句点")
 tokens=[Token(0,1,"雨","アメ"),Token(1,2,"…","…"),Token(2,2,"","."),Token(2,3,"駅","エキ")]
 assert reading_spans("雨…駅",tokenize=lambda _:tokens)==[
  {"text":"雨","reading":"あめ"},{"text":"…","reading":None},{"text":"駅","reading":"えき"}]
 tokens[2]=Token(2,2,"別",".")
 assert reading_spans("雨…駅",tokenize=lambda _:tokens) is None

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


@pytest.mark.parametrize("text,expected",[("神","かみ"),("塚","つか")])
def test_compatibility_kanji_keep_glyph_and_receive_reading(text,expected):
 assert reading_spans(text)==[{"text":text,"reading":expected}]

def test_bad_alignment_only_skips_affected_paragraph():
 data=ReadingService().page({"id":"r","title":"雨㍻","segments":[{"index":0,"source":"雨㍻"},{"index":1,"source":"京都です。"}]},0,60)
 assert data["segments"][0]["spans"] is None
 assert any(s["reading"]=="きょうと" for s in data["segments"][1]["spans"])

def test_page_budget_bounds_total_analysis():
 seen=[]
 service=ReadingService(analyze=lambda text:(seen.append(text) or [{"text":text,"reading":None}]))
 data=service.page({"id":"r","title":"題名","segments":[{"index":i,"source":"漢"*1000} for i in range(60)]},0,60)
 assert sum(map(len,seen))<=20000 and any(s["status"]=="page_limit" for s in data["segments"])


def test_dictionary_initialization_failure_has_bounded_retry(monkeypatch):
 import sudachipy
 import studio.readings as module
 calls=[]
 def unavailable(**kwargs):calls.append(1);raise RuntimeError("unavailable")
 monkeypatch.setattr(sudachipy,"Dictionary",unavailable)
 monkeypatch.setattr(module,"_TOKENIZER",None);monkeypatch.setattr(module,"_DICTIONARY",None);monkeypatch.setattr(module,"_UNAVAILABLE_UNTIL",0)
 module._cached_spans.cache_clear()
 data=ReadingService().page({"id":"r","title":"漢字","segments":[{"index":0,"source":"東京"},{"index":1,"source":"京都"}]},0,60)
 assert len(calls)==1 and all(s["spans"] is None for s in data["segments"])
 module._cached_spans.cache_clear()
