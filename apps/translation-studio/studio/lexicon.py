"""Local paragraph vocabulary. No document content goes to the dictionary publisher."""

from contextlib import closing
from os.path import commonprefix
from pathlib import Path

import apsw

from .readings import MAX_SEGMENT_BYTES, _hiragana, _KANA, locked_tokenizer

_POS = {
    "名詞": "名词", "動詞": "动词", "形容詞": "形容词", "形状詞": "形容动词", "副詞": "副词",
    "代名詞": "代词", "連体詞": "连体词", "接続詞": "接续词", "感動詞": "感叹词",
}
_CREDITS = {
    "source": "Jitendex 中文版（greyindex，机器翻译节选）· © Stephen Kraus 2023–2026 · JMdict / EDRDG",
    "source_url": "https://github.com/greyindex/jitendex-yomitan-zh/blob/v2026.08.11-zh.4/NOTICE.md",
    "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
}
_MAX_WORDS = 96


def _lemma_reading(token, tokenizer):
    """Preserve the contextual reading of the stem when reverting inflected kana."""
    surface, lemma = token.surface(), token.dictionary_form()
    kana = _hiragana(token.reading_form())
    if surface == lemma:
        return kana
    stem = commonprefix([surface, lemma])
    if stem and token.part_of_speech()[-2] not in ("カ行変格", "サ行変格"):
        ending = _hiragana(surface[len(stem):])
        if kana.endswith(ending):
            return kana.removesuffix(ending) + _hiragana(lemma[len(stem):])
    return _hiragana("".join(t.reading_form() for t in tokenizer.tokenize(lemma)))


def _inflection_end(tokens, start):
    end = start + 1
    if tokens[start].part_of_speech()[0] not in ("動詞", "形容詞"):
        return end
    while end < len(tokens):
        current = tokens[end]
        pos = current.part_of_speech()
        if pos[0] == "助動詞" or (pos[:2] == ("助詞", "接続助詞") and current.surface() in {"て", "で", "ば"}):
            end += 1
        elif current.dictionary_form() == "ない" and pos[0] == "形容詞":
            end += 1
        elif tokens[end - 1].surface() in {"て", "で"} and current.dictionary_form() in {"いる", "しまう", "おく"}:
            end += 1
        else:
            break
    return end


def _vocabulary(text, tokenizer):
    words = {}
    tokens = tokenizer.tokenize(text)
    i = 0
    while i < len(tokens) and len(words) < _MAX_WORDS:
        token = tokens[i]
        i = _inflection_end(tokens, i)
        pos, subcategory = token.part_of_speech()[:2]
        lemma = token.dictionary_form()
        if pos not in _POS or subcategory == "数詞" or token.is_oov() or lemma in words:
            continue
        reading = _lemma_reading(token, tokenizer)
        if not _KANA.fullmatch(reading):
            continue
        surface = text[token.begin():tokens[i - 1].end()]
        word = dict(text=surface, lemma=lemma, reading=reading, pos=_POS[pos], meaning="")
        words[lemma] = word, token.normalized_form(), pos
    return list(words.values())


def _translate(path: Path, words: list) -> None:
    flags = apsw.SQLITE_OPEN_READONLY | apsw.SQLITE_OPEN_NOFOLLOW | apsw.SQLITE_OPEN_URI
    with closing(apsw.Connection(path.absolute().as_uri() + "?immutable=1", flags=flags)) as db:
        for word, normalized, pos in words:
            row = db.execute(
                "SELECT meaning FROM words WHERE term IN (?, ?) AND kana=? AND pos=? "
                "ORDER BY priority DESC, term=? DESC LIMIT 1",
                (word["lemma"], normalized, word["reading"], pos, word["lemma"]),
            ).fetchone()
            if row:
                word["meaning"] = row[0]


def lookup_segment(data_dir: Path, text: str) -> dict:
    """Return first occurrences with dictionary readings, even when the gloss index is absent."""
    if not text or len(text.encode("utf-8")) > MAX_SEGMENT_BYTES:
        return {**_CREDITS, "tokens": []}
    try:
        with locked_tokenizer() as tokenizer:
            words = _vocabulary(text, tokenizer)
    except Exception:
        return {**_CREDITS, "tokens": []}
    if words:
        try:
            _translate(data_dir / "lexicon.sqlite3", words)
        except (apsw.Error, OSError):
            pass
    return {**_CREDITS, "tokens": [word for word, _, _ in words]}
