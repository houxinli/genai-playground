"""Reference only public vocabulary options in the site's N2 library."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import sys
import unicodedata
from contextlib import closing
from functools import lru_cache
from pathlib import Path

FILE = "n2-option-links.json"


def key(term: str) -> str:
    return hashlib.sha256(unicodedata.normalize("NFKC", term).strip().encode()).hexdigest()


def build(source: Path) -> dict:
    """Exclude reading distractors, incomplete stems, usage sentences and non-public items."""
    result = {}
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        for paper, number, options in db.execute(
            """SELECT paper_id, number, options FROM questions
               WHERE section='vocabulary' AND public=1 AND block IN (2,4,5)
               ORDER BY paper_id DESC, number"""
        ):
            for term in json.loads(options):
                if isinstance(term, str) and re.fullmatch("[ぁ-ゖァ-ヺー一-鿿々]{2,16}", term.strip()):
                    result.setdefault(key(term), {"paper":paper, "number":number})
    return result


def _validate(entries: dict) -> dict:
    if not isinstance(entries, dict) or not entries:
        raise ValueError("No JLPT references")
    for digest, ref in entries.items():
        if (not re.fullmatch("[0-9a-f]{64}", digest) or not isinstance(ref, dict)
                or set(ref) != {"paper", "number"} or not re.fullmatch(r"20[0-9]{2}-(07|12)", ref["paper"])
                or type(ref["number"]) is not int or not 0 < ref["number"] < 100):
            raise ValueError("Invalid reference")
    return entries


@lru_cache(maxsize=2)
def _read(path: Path, inode: int, modified: int) -> dict:
    from .storage import read_json
    return _validate(read_json(path))


def lookup(root: Path) -> dict:
    from .errors import StudioError
    try:
        path = root / FILE
        stat = path.stat()
        return _read(path, stat.st_ino, stat.st_mtime_ns)
    except (OSError, TypeError, ValueError, StudioError):
        return {}


def evidence(index: dict, lemma: str | None) -> dict | None:
    return index.get(key(lemma)) if index and lemma else None


def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "build":
        print(json.dumps(_validate(build(Path(sys.argv[2])))))
    elif sys.argv[1:] == ["install"]:
        from .config import Settings
        from .storage import atomic_write_json
        entries = _validate(json.loads(sys.stdin.buffer.read(4 * 1024 * 1024)))
        atomic_write_json(Settings.from_env().data_dir / FILE, entries)
        print("Installed N2 word references:", len(entries))
    else:
        raise SystemExit("jlpt.py build PATH | python -m studio.jlpt install")


if __name__ == "__main__":
    main()
