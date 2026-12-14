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


def credits() -> dict:
    return _CREDITS.copy()


_RELATED = {
    "名詞": {"形状詞", "代名詞", "副詞"},
    "形状詞": {"名詞", "副詞", "連体詞"},
    "副詞": {"形状詞", "名詞"},
    "連体詞": {"形状詞"},
    "代名詞": {"名詞"},
}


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
            elif pos in _RELATED:
                # Never infer a sense from spelling alone or silently adopt a different reading.
                candidates = list(db.execute(
                    "SELECT DISTINCT pos, meaning FROM words WHERE term=? AND kana=? LIMIT 2",
                    (word["lemma"], word["reading"]),
                ))
                if len(candidates) == 1 and candidates[0][0] in _RELATED[pos]:
                    word["meaning"] = candidates[0][1]
                    word["gloss_kind"] = "related"


def lookup_segment(data_dir: Path, text: str) -> dict:
    """Return first occurrences with dictionary readings, even when the gloss index is absent."""
    if any(k in text for k in _IDIOMS):
        return story_vocabulary(data_dir, text, {})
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

_FUNCTIONS = {
    "助動詞": {
        "だ": "表示判断或说明，相当于“是”。「で、な、なら」也可能是它的活用。接在动词后的「だ」也可能表示过去。",
        "です": "礼貌的判断或叙述，常对应“是”。", "た": "表示过去、完成或结果状态。浊音后可变成「だ」。",
        "ます": "使动词带有礼貌语气。", "ない": "表示否定。", "ぬ": "表示否定，常见于书面语或固定表达。",
        "たい": "说话人想做某事。", "らしい": "表示听说、推断，或符合某种典型特征。",
        "れる": "结合主语判断被动、可能、自发或尊敬。", "られる": "可表示被动、可能、自发或尊敬。",
        "せる": "使役，让或使某人做。", "させる": "使役，让或使某人做。",
        "ようだ": "像是……，根据观察作出推测或比喻。", "ん": "有时是否定「ぬ」的口语形式，需结合接续判断。",
    },
    "接頭辞": {"お": "接在词前表示礼貌、尊敬或美化。", "ご": "常接汉语词表示尊敬或礼貌。", "第": "表示次序，相当于“第”。"},
    "接尾辞": {
        "さ": "常把形容词词干变成表示程度、性质的名词。", "たち": "接在人称或人名后，表示一群人。",
        "くん": "称呼同辈或晚辈时常用的称呼后缀。", "君": "接在人名后，可用于同辈或晚辈的称呼。",
        "ちゃん": "亲昵的称呼后缀。", "ども": "表示复数，依上下文可含自谦或轻蔑语气。",
        "年生": "表示在读的年级。", "やすい": "接动词连用形表示容易做、容易发生。",
        "にくい": "接动词连用形表示难以做。", "すぎる": "表示超过合适的程度。",
    },
}
_PARTICLES = {
    "や": "列举部分例子，相当于“……和……等”。句末也可能带感叹语气。",
    "さ": "口语里用来停顿、引起注意，或在句末加强语气。",
    "ん": "口语中常是「の」的缩略，如「んだ」用于说明背景。",
    "じゃ": "常是「では」的口语缩略，如「じゃない」。",
    "し": "可列举理由或并列性质。", "ぞ": "句末加强断言或提醒的语气，较随意。",
    "ずつ": "表示均分或逐次的相同数量。", "くらい": "表示大约的数量、程度或举例。",
    "ば": "假设条件，表示如果……就……。", "たり": "列举有代表性的动作或状态。",
    "すら": "连……都，举出极端例子。", "さえ": "甚至、连……都。与条件呼应时可表示只要。",
    "とて": "即使……也，或表示理由，偏书面。", "しも": "用于加强语气，如「必ずしも～ない」表示未必。",
    "は": "提示话题，或把这一项和其他情况对比。", "が": "标出主语或焦点。接在句末也可能表示转折或留有余地。",
    "を": "标出动作的对象，也可表示经过或离开的地点。", "に": "标出到达点、对象、存在地点或时间。",
    "へ": "表示移动或行动的方向。", "で": "表示动作发生的地点、手段、原因或范围。",
    "の": "连接名词，也可以让前面的内容名词化。", "と": "常引出引用内容、共同参与者或条件。",
    "も": "也、连……都。结合否定时留意是否表示全盘否定。", "から": "表示起点或理由。",
    "まで": "表示终点、时限或意外的范围。", "って": "口语中常用来引用，或提出话题。",
    "だけ": "限定范围，只有……。", "しか": "与否定呼应，表示只有……。",
    "なんて": "举出例子，往往还带有惊讶、轻视或自谦。", "ほど": "表示程度或比较的基准。",
    "ながら": "同时做两件事，或表示虽然……却……。结合后半句判断。", "のに": "表示与预期相反，也可能表示用途。",
    "より": "标出比较基准或起点。", "など": "列举例子，语气上也可能是轻视或自谦。",
    "様": "接在人名后表示敬意。", "さん": "接在人名或身份后表示礼貌。",
    "ばかり": "表示限定、反复发生或刚刚做完，注意前面的接续。",
    "て": "连接前后动作，也常与后面的补助动词一起表示状态。", "ので": "说明原因或理由。",
    "けど": "表示转折或铺垫，也可以让语气更委婉。", "か": "疑问、不确定或选择。",
    "ね": "向对方确认或寻求共鸣。", "よ": "把信息或自己的判断明确告诉对方。",
}


def _occurrences(text: str, tokenizer) -> list:
    """Keep repeated surfaces and Unicode code-point offsets for direct selection."""
    if not text or len(text.encode("utf-8")) > MAX_SEGMENT_BYTES:
        return []
    morphs = tokenizer.tokenize(text)
    words = []
    i = 0
    while i < len(morphs):
        token = morphs[i]
        start = i
        i = _inflection_end(morphs, i)
        pos = token.part_of_speech()[0]
        if pos in {"空白", "補助記号", "記号"}:
            continue
        surface = text[token.begin():morphs[i-1].end()]
        lemma = token.dictionary_form() or surface
        try:
            reading = _lemma_reading(token, tokenizer)
        except (ValueError, RuntimeError):
            reading = ""
        spoken = _hiragana("".join(morphs[k].reading_form() for k in range(start, i)))
        if pos == "助詞":
            spoken = {"は":"わ","へ":"え","を":"お"}.get(surface, spoken)
        label = _POS.get(pos, {"助詞":"助词", "助動詞":"助动词", "接尾辞":"后缀", "接頭辞":"前缀"}.get(pos,"词语"))
        word = dict(text=surface, start=token.begin(), lemma=lemma, pos=label,
                    reading=reading if _KANA.fullmatch(reading) else "",
                    spoken=spoken if _KANA.fullmatch(spoken) else "",
                    meaning=_PARTICLES.get(surface, "") if pos in {"助詞", "接尾辞"} else "")
        if not word["meaning"] and pos in _FUNCTIONS:
            word["meaning"] = _FUNCTIONS[pos].get(surface) or _FUNCTIONS[pos].get(lemma, "")
        if word["meaning"]:
            word["gloss_kind"] = "usage"
        words.append((word, token.normalized_form(), pos))
    return words


def _compounds(path: Path, texts, pages):
    """只合并分词边界完整、确有词条且读音唯一的连续汉字。"""
    candidates = set()
    for text, words in zip(texts, pages):
        ends = {w["start"]+len(w["text"]) for w in words}
        for word in words:
            start = word["start"]
            for size in (6,5,4):
                if len(word["text"])>=size or start+size not in ends:
                    continue
                term = text[start:start+size]
                if all("一"<=ch<="鿿" or ch=="々" for ch in term):
                    candidates.add(term)
    if not candidates:
        return pages
    terms = {}
    flags = apsw.SQLITE_OPEN_READONLY | apsw.SQLITE_OPEN_NOFOLLOW | apsw.SQLITE_OPEN_URI
    try:
        with closing(apsw.Connection(path.absolute().as_uri()+"?immutable=1",flags=flags)) as db:
            for term in sorted(candidates,key=lambda s:(-len(s),s)):
                rows = list(db.execute("SELECT kana,meaning FROM words WHERE term=? ORDER BY priority DESC", (term,)))
                if rows and _KANA.fullmatch(rows[0][0]) and len({k for k,_ in rows})==1:
                    terms[term] = rows[0]
    except (apsw.Error,OSError):
        return pages
    if not terms:
        return pages
    return [apply_terms(text,words,terms,compound=True) for text,words in zip(texts,pages)]


def _whole_ruby(row):
    spans = row["spans"]
    if not spans:
        return
    fixes = {w["start"]:w for w in row["words"] if w["pos"] in {"四字熟语","复合词","作品用语"}}
    if not fixes:
        return
    merged, offset, skip = [],0,0
    ends = set()
    for span in spans:
        offset += len(span["text"])
        ends.add(offset)
    offset = 0
    for span in spans:
        word = fixes.get(offset)
        if offset>=skip:
            if word and offset+len(word["text"]) in ends:
                merged.append({"text":word["text"],"reading":word["spoken"]})
                skip = offset+len(word["text"])
            else:
                merged.append(span)
        offset += len(span["text"])
    row["spans"] = merged


def tap_words(data_dir: Path, texts: list[str]) -> list[list[dict]]:
    """One dictionary connection and one lookup per distinct lexeme for the whole page."""
    from .jlpt import evidence, lookup
    from .readings import MAX_PAGE_CHARACTERS
    refs = lookup(data_dir)
    budget = MAX_PAGE_CHARACTERS
    pages, unique = [], {}
    for text in texts:
        page = []
        pages.append(page)
        if len(text) > budget:
            continue
        budget -= len(text)
        try:
            with locked_tokenizer() as tokenizer:
                entries = _occurrences(text, tokenizer)
        except Exception:
            continue
        for word, normalized, pos in entries:
            key = (word["lemma"], word["reading"], normalized, pos)
            page.append((word, key))
            if not word["meaning"] and word["reading"]:
                unique.setdefault(key, (word, normalized, pos))
    if unique:
        try:
            _translate(data_dir / "lexicon.sqlite3", list(unique.values()))
        except (apsw.Error, OSError):
            pass
    for page in pages:
        for word, key in page:
            if key in unique:
                word["meaning"] = unique[key][0]["meaning"]
                if "gloss_kind" in unique[key][0]:
                    word["gloss_kind"] = unique[key][0]["gloss_kind"]
            if ref := evidence(refs, word["lemma"]):
                word["exam"] = ref
    words = [[word for word, _ in page] for page in pages]
    return _compounds(data_dir / "lexicon.sqlite3", texts, words)


# Story-specific senses are applied only to novels carrying the corresponding fandom tag.
_NINJA_TERMS = {
    "日向ヒナタ": ("ひゅうがひなた", "日向雏田。这里「日向」是家族姓氏。"),
    "白眼": ("びゃくがん", "白眼，日向一族的瞳术。"),
    "千手綱手": ("せんじゅつなで", "千手纲手。"),
    "ヒナタ": ("ひなた", "雏田。"),
    "綱手": ("つなで", "纲手，木叶的第五代火影。"),
    "自来也": ("じらいや", "自来也，木叶三忍之一。"),
    "カカシ": ("かかし", "卡卡西，木叶忍者。"),
    "火影": ("ほかげ", "火影，木叶村首领的称号。"),
    "大蛇丸": ("おろちまる", "大蛇丸，木叶三忍之一。"),
    "ナルト": ("なると", "鸣人。"),
    "シズネ": ("しずね", "静音，纲手的弟子。"),
    "木ノ葉": ("このは", "木叶村。"),
}


def story_terms(metadata: dict) -> dict:
    labels = metadata.get("tags", [])
    if isinstance(labels, str):
        labels = labels.split(",")
    if isinstance(labels, list) and any(str(t).strip() in ("NARUTO", "NARUTO疾風伝", "火影忍者", "綱手", "千手綱手", "綱手姫") for t in labels):
        return _NINJA_TERMS
    return {}


_IDIOMS = {
    "消化試合": ("しょうかじあい", "结果已定后剩下的比赛，也比喻只为走完流程的事。"),
    "瞠目結舌": ("どうもくけつぜつ", "惊得瞪大眼睛，说不出话。瞠目（どうもく）＋結舌（けつぜつ）。"),
    "一目瞭然": ("いちもくりょうぜん", "一看就明白，清清楚楚。"),
    "呆然自失": ("ぼうぜんじしつ", "惊呆了，一时回不过神。"),
    "半信半疑": ("はんしんはんぎ", "将信将疑。"),
}


def apply_terms(text: str, words: list[dict], terms: dict, *, compound=False) -> list[dict]:
    terms = {k:v for k,v in terms.items() if k in text} | {k:v for k,v in _IDIOMS.items() if k in text}
    if not terms:
        return words
    result = []
    end = 0
    for word in words:
        start = word["start"]
        if start < end:
            continue
        name = next((term for term in terms if text.startswith(term, start)), None)
        if not name or any(t["start"] < start+len(name) < t["start"]+len(t["text"]) for t in words):
            result.append(word)
            continue
        reading, meaning = terms[name]
        result.append(dict(start=start, text=name, lemma=name, reading=reading, spoken=reading,
                           pos="四字熟语" if name in _IDIOMS else "复合词" if compound else "作品用语",
                           meaning=meaning, uncommon=not compound, gloss_kind="compound" if compound else "term"))
        end = start + len(name)
    return result


def story_vocabulary(root: Path, text: str, terms: dict) -> dict:
    words = apply_terms(text, tap_words(root, [text])[0], terms)
    return {**_CREDITS, "tokens": [w for w in words if w["pos"] in _POS.values() or w["pos"] in {"四字熟语","复合词","作品用语"}]}


def add_tap_words(data_dir: Path, source: dict, page: dict, common_kanji: frozenset[str]) -> dict:
    texts = [source["segments"][row["index"]]["source"] for row in page["segments"]]
    terms = story_terms(source.get("metadata", {}))
    for row, text, words in zip(page["segments"], texts, tap_words(data_dir, texts)):
        row["words"] = apply_terms(text, words, terms)
        _whole_ruby(row)
        for word in row["words"]:
            if common_kanji and any("一" <= c <= "鿿" and c not in common_kanji for c in word["lemma"]):
                word["uncommon"] = True
    page["dictionary"] = _CREDITS
    page["word_version"] = 4
    return page
