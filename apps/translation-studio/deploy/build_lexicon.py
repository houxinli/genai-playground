"""Build an offline Chinese gloss index from the pinned Jitendex Chinese release."""

import argparse
import csv
import hashlib
import json
import re
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from zipfile import ZipFile

from studio.readings import _hiragana

ARCHIVE = "jitendex-yomitan-zh-full-review-dedup-20260927.zip"
DIGESTS = {
    ARCHIVE: "9872fc32d05e3f7ea9b5b70a253610e49d99b6eef7db519b96faad1bbec2b678",
    "uncertain.csv": "f17391c9ad9db1226fbea7cc771ff9a27d6f0c2c8cb46ee72f213961cb814a5c",
    "NOTICE.md": "aa70df4704209c1c9aceadc8eef6f1f4dfb26cc3768510a5408acb6f8febaa41",
    "LICENSE": "e990a361cfedf3223472fa9a7a8160c35b9e553bced041be3038d0d8baf2ccab",
}


def _nodes(value, *, stop=None):
    if isinstance(value, list):
        for item in value:
            yield from _nodes(item, stop=stop)
    elif isinstance(value, dict):
        yield value
        if not stop or _kind(value) != stop:
            yield from _nodes(value.get("content"), stop=stop)


def _plain(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(map(_plain, value))
    return _plain(value.get("content")) if isinstance(value, dict) else ""


def _kind(node):
    return node.get("data", {}).get("content")


def _categories(code):
    if code.startswith("vs"):
        return ["名詞", "動詞"]
    for prefix, pos in (("v", "動詞"), ("n", "名詞"), ("adj-i", "形容詞"), ("adj-na", "形状詞"),
                        ("adj-pn", "連体詞"), ("adv", "副詞")):
        if code.startswith(prefix):
            return [pos]
    return {"pn": ["代名詞"], "conj": ["接続詞"], "int": ["感動詞"]}.get(code, [])


def _skip(nodes):
    return any(_kind(n) == "misc-info" and n["data"].get("code") in {"arch", "obs", "rare", "vulg"}
               for n in nodes)


def _glosses(group):
    categories = set()
    parts = list(_nodes(group, stop="sense"))
    if _skip(parts):
        return
    for node in parts:
        if _kind(node) == "part-of-speech-info":
            categories.update(_categories(node["data"]["code"]))
    glosses = []
    for sense in parts:
        if _kind(sense) != "sense" or _skip(_nodes(sense)):
            continue
        for node in _nodes(sense):
            if _kind(node) != "glossary":
                continue
            for item in _nodes(node.get("content")):
                if item.get("tag") == "li":
                    gloss = _plain(item).strip()
                    if re.search("[一-鿿]", gloss) and gloss not in glosses:
                        glosses.append(gloss)
        if len(glosses) >= 3:
            break
    if glosses:
        for category in sorted(categories):
            yield category, "；".join(glosses[:3])[:100]


def _entries(archive, excluded):
    for name in archive.namelist():
        if not re.fullmatch(r"term_bank_\d+\.json", name):
            continue
        for term, kana, _, _, priority, definitions, seq, *_ in json.loads(archive.read(name)):
            if seq in excluded:
                continue
            for node in _nodes(definitions, stop="sense-group"):
                if _kind(node) == "sense-group":
                    for pos, gloss in _glosses(node):
                        yield term, _hiragana(kana or term), pos, gloss, priority


def build(sources: Path, output: Path) -> int:
    """Verify local inputs and atomically replace only a completed database."""
    for name, expected in DIGESTS.items():
        with (sources / name).open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                raise ValueError(f"Checksum mismatch: {name}")
    with (sources / "uncertain.csv").open(encoding="utf-8-sig") as f:
        excluded = {int(r["jmdict_id"]) for r in csv.DictReader(f)}
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(sources / ARCHIVE) as archive, tempfile.TemporaryDirectory(dir=output.parent) as temp:
        path = Path(temp) / "lexicon.sqlite3"
        credits = {
            "NOTICE.md": (sources / "NOTICE.md").read_text(encoding="utf-8"),
            "LICENSE": (sources / "LICENSE").read_text(encoding="utf-8"),
            "attribution": json.loads(archive.read("index.json"))["attribution"],
            "changes": "Translation Studio 筛选并节选中文释义，按词形、读音和词性建索引。CC BY-SA 4.0",
        }
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
                CREATE TABLE credits(name TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE words(term TEXT, kana TEXT, pos TEXT, meaning TEXT, priority INTEGER,
                                   PRIMARY KEY(term, kana, pos)) WITHOUT ROWID;
            """)
            db.executemany("INSERT INTO credits VALUES (?, ?)", credits.items())
            db.executemany("""
                INSERT INTO words VALUES (?, ?, ?, ?, ?)
                ON CONFLICT DO UPDATE SET meaning=excluded.meaning, priority=excluded.priority
                WHERE excluded.priority > words.priority
            """, _entries(archive, excluded))
            count = db.execute("SELECT count(*) FROM words").fetchone()[0]
            if not count:
                raise ValueError("No glosses found")
            db.commit()
            db.execute("VACUUM")
        path.chmod(0o444)
        path.replace(output)
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(build(args.sources, args.output), "entries")
