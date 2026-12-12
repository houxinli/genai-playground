"""本地假名注音；严格保留原文表面形式，失败时不影响阅读。"""
from functools import lru_cache
import re
from threading import RLock

MAX_SEGMENT_BYTES = 8192
MAX_PAGE_CHARACTERS = 20_000
_HAN = re.compile(r"[\u3400-\u9fff\U00020000-\U0003134f々〆]")
_KANA = re.compile(r"[ぁ-ゖーゝゞ]+")
_LOCK = RLock()
_DICTIONARY = None
_TOKENIZER = None

def _hiragana(value):
    return "".join(chr(ord(c)-0x60) if 0x30A1<=ord(c)<=0x30F6 or c in "ヽヾ" else c for c in value)

def _convert(text, tokenize):
    spans=[];cursor=0
    for token in tokenize(text):
        start,end=token.begin(),token.end()
        if not 0<=cursor<=start<end<=len(text) or text[start:end]!=token.surface():
            raise ValueError("Invalid reading alignment")
        if start>cursor:spans.append((text[cursor:start],None))
        surface=text[start:end];reading=None
        if _HAN.search(surface) and not token.is_oov():
            candidate=_hiragana(token.reading_form())
            if _KANA.fullmatch(candidate):reading=candidate
        spans.append((surface,reading));cursor=end
    if cursor<len(text):spans.append((text[cursor:],None))
    if "".join(value for value,_ in spans)!=text:raise ValueError("Invalid reading alignment")
    return tuple(spans)

@lru_cache(maxsize=128)
def _cached_spans(text):
    global _DICTIONARY,_TOKENIZER
    if not _HAN.search(text):return ((text,None),) if text else ()
    with _LOCK:
        if _TOKENIZER is None:
            from sudachipy import Dictionary, SplitMode
            _DICTIONARY=Dictionary(dict="core")
            _TOKENIZER=_DICTIONARY.create(SplitMode.C)
        return _convert(text,_TOKENIZER.tokenize)

def reading_spans(text: str, *, tokenize=None) -> list[dict] | None:
    if len(text.encode("utf-8"))>MAX_SEGMENT_BYTES:return None
    try:
        values=_convert(text,tokenize) if tokenize else _cached_spans(text)
        return [{"text":surface,"reading":reading} for surface,reading in values]
    except Exception:
        return None

class ReadingService:
    def __init__(self, analyze=reading_spans):
        self.analyze=analyze

    def page(self, source: dict, offset: int, limit: int) -> dict:
        budget=MAX_PAGE_CHARACTERS;failed=False
        def annotate(text):
            nonlocal budget,failed
            if len(text.encode("utf-8"))>MAX_SEGMENT_BYTES:return {"spans":None,"status":"too_long"}
            if len(text)>budget:return {"spans":None,"status":"page_limit"}
            if failed:return {"spans":None,"status":"unavailable"}
            budget-=len(text)
            try:spans=self.analyze(text)
            except Exception:spans=None
            if spans is None:failed=True
            return {"spans":spans,"status":"ready" if spans is not None else "unavailable"}
        title=annotate(source["title"])
        segments=[{"index":s["index"],**annotate(s["source"])} for s in source["segments"][offset:offset+limit]]
        return {"revision_id":source["id"],"offset":offset,"limit":limit,"title":title,"segments":segments}
