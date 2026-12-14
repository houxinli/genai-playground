import hashlib
import json
import sqlite3
from contextlib import closing
from zipfile import ZipFile

import pytest

from studio import readings


def test_missing_dictionary_keeps_first_inflection_and_never_creates_files(tmp_path):
    from studio.lexicon import lookup_segment

    result = lookup_segment(tmp_path, "猫が走りました。猫が走る。")
    assert result["tokens"] == [
        dict(text="猫", lemma="猫", reading="ねこ", pos="名词", meaning=""),
        dict(text="走りました", lemma="走る", reading="はしる", pos="动词", meaning=""),
    ]
    assert list(tmp_path.iterdir()) == []
    assert result["source_url"].startswith("https://github.com/greyindex/")
    assert result["license_url"] == "https://creativecommons.org/licenses/by-sa/4.0/"
    assert "Stephen Kraus" in result["source"]


def test_corrupt_file_and_irregular_forms(tmp_path):
    from studio.lexicon import lookup_segment

    path = tmp_path / "lexicon.sqlite3"
    path.write_bytes(b"broken")
    words = lookup_segment(tmp_path, "学校へ来た。眠かった。読んでいる。")["tokens"]
    assert [(w["text"], w["lemma"], w["reading"]) for w in words] == [
        ("学校", "学校", "がっこう"), ("来た", "来る", "くる"),
        ("眠かった", "眠い", "ねむい"), ("読んでいる", "読む", "よむ"),
    ]
    assert all(w["meaning"] == "" for w in words)
    assert path.read_bytes() == b"broken"


def test_bounds_and_unavailable_tokenizer(tmp_path, monkeypatch):
    from studio.lexicon import lookup_segment

    assert lookup_segment(tmp_path, "猫" * 3000)["tokens"] == []
    assert lookup_segment(tmp_path, "。！　\n")["tokens"] == []
    monkeypatch.setattr(readings, "_TOKENIZER", None)
    monkeypatch.setattr(readings, "_UNAVAILABLE_UNTIL", float("inf"))
    assert lookup_segment(tmp_path, "私の本")["tokens"] == []


def _entry(term, kana, pos, meaning, score=1, seq=1):
    gloss = {"data": {"content": "glossary"}, "content": {"tag": "li", "content": meaning}}
    sense = {"data": {"content": "sense"}, "content": [gloss]}
    tag = {"data": {"content": "part-of-speech-info", "code": pos}}
    group = {"data": {"content": "sense-group"}, "content": [tag, sense]}
    return [term, kana, "", "", score, [{"type": "structured-content", "content": [group]}], seq, ""]


def test_build_and_lookup_selects_correct_reading_pos_priority_and_normalization(tmp_path, monkeypatch):
    from deploy import build_lexicon
    from studio.lexicon import lookup_segment

    rows = [
        _entry("本", "もと", "n", "根源", 100),
        _entry("本", "ほん", "n", "书籍", 50),
        _entry("本", "ほん", "ctr", "根", 200),
        _entry("本", "ほん", "n", "底本"),
        _entry("読む", "よむ", "v5m", "阅读"),
        _entry("食べる", "たべる", "v1", "吃"),
        _entry("今日", "きょう", "n", "存疑", seq=2),
        _entry("猫", "ねこま", "n", "古读音"),
    ]
    girl = _entry("少女", "しょうじょ", "n", "女孩")
    archaic = {"data": {"content": "misc-info", "code": "arch"}}
    ancient_gloss = {"data": {"content": "glossary"}, "content": {"tag": "li", "content": "古义"}}
    girl[5][0]["content"][0]["content"].append({"data": {"content": "sense"}, "content": [archaic, ancient_gloss]})
    rows.append(girl)
    rows.append(_entry("ない", "ない", "adj-i", "后缀", 0))
    rows.append(_entry("無い", "ない", "adj-i", "没有", 200))
    with ZipFile(tmp_path / build_lexicon.ARCHIVE, "w") as z:
        z.writestr("index.json", '{"attribution":"upstream"}')
        z.writestr("term_bank_1.json", json.dumps(rows))
    (tmp_path / "uncertain.csv").write_text("jmdict_id\n2\n")
    (tmp_path / "NOTICE.md").write_text("notice")
    (tmp_path / "LICENSE").write_text("license")
    path = tmp_path / "lexicon.sqlite3"
    for p in tmp_path.iterdir():
        monkeypatch.setitem(build_lexicon.DIGESTS, p.name, hashlib.sha256(p.read_bytes()).hexdigest())
    build_lexicon.build(tmp_path, path)
    with closing(sqlite3.connect(path)) as db:
        assert {"upstream", "notice", "license"} <= {r[0] for r in db.execute("SELECT value FROM credits")}
    before = path.read_bytes()
    words = lookup_segment(tmp_path, "今日、本を読んだ。猫がたべた。")["tokens"]
    assert [(w["lemma"], w["meaning"]) for w in words] == [
        ("今日", ""), ("本", "书籍"), ("読む", "阅读"), ("猫", ""), ("たべる", "吃"),
    ]
    words = lookup_segment(tmp_path, "少女は食べたくなかった。お金がない。")["tokens"]
    assert words[0]["meaning"] == "女孩"
    assert words[1]["text"] == "食べたくなかった"
    assert words[-1]["meaning"] == "没有"
    assert path.read_bytes() == before
    (tmp_path / "uncertain.csv").write_text("changed")
    with pytest.raises(ValueError, match="uncertain.csv"):
        build_lexicon.build(tmp_path, path)
    assert path.read_bytes() == before


def test_tap_words_exact_offsets_and_later_inflections(tmp_path):
    from studio.lexicon import tap_words
    source="　🌙猫が走りました。猫は走る。"
    [items]=tap_words(tmp_path,[source])
    assert [w["text"] for w in items if w["lemma"]=="猫"]==["猫","猫"]
    assert [w["text"] for w in items if w["lemma"]=="走る"]==["走りました","走る"]
    assert any(w["text"]=="は" and w["pos"]=="助词" and w["meaning"] for w in items)
    assert next(w for w in items if w["text"]=="走りました")["spoken"]=="はしりました"
    for word in items:
        start=word["start"]
        assert source[start:start+len(word["text"])]==word["text"]
    assert tap_words(tmp_path,["猫"*3000])==[[]]


def test_story_names_are_scoped_and_join_split_morphemes(tmp_path):
    from studio.lexicon import apply_terms, tap_words, story_terms
    source="綱手が自来也と会った。"
    [words]=tap_words(tmp_path,[source])
    assert apply_terms(source,words,story_terms({"tags":["別の作品"]}))==words
    named=apply_terms(source,words,story_terms({"tags":["NARUTO"]}))
    assert named[0]["pos"]=="作品用语" and named[0]["reading"]=="つなで"
    assert any(w["text"]=="自来也" and w["reading"]=="じらいや" for w in named)
    assert "".join(w["text"] for w in named)==source[:-1]


def test_function_words_and_conservative_alternate_pos(tmp_path):
    from studio.lexicon import tap_words
    path=tmp_path/"lexicon.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE words(term,kana,pos,meaning,priority)")
        db.executemany("INSERT INTO words VALUES(?,?,?,?,1)",[
            ("猫","ねこ","形状詞","样例参考义"), ("犬","けん","名詞","错误读音"),
            ("鳥","とり","形状詞","义一"),("鳥","とり","副詞","义二")])
    [items]=tap_words(tmp_path,["猫だ。犬と鳥だ。"])
    assert all(t["meaning"] for t in items if t["text"]=="だ")
    assert next(w for w in items if w["text"]=="猫")["gloss_kind"]=="related"
    assert all(not w["meaning"] for w in items if w["text"] in ("犬","鳥"))
