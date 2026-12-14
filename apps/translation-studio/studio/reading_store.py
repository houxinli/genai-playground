"""私人书架与学习记录。与翻译队列及不可变作品文件分开保存。"""
import json
import secrets
from contextlib import contextmanager

import apsw

from .catalog import reading_for
from .jlpt import evidence, lookup as lookup_index
from .errors import ConflictError, NotFoundError, StudioError, ValidationError
from .storage import _open_directory, file_lock, require_id, utc_now


def lookup_segment(root, source):
    from .lexicon import lookup_segment as lookup
    return lookup(root, source)


_SCHEMA = """
CREATE TABLE IF NOT EXISTS reading(
    document_id TEXT PRIMARY KEY, revision_id TEXT, position INTEGER, fraction REAL DEFAULT 0,
    finished INTEGER DEFAULT 0, favorite INTEGER DEFAULT 0, updated_at TEXT, seq INTEGER DEFAULT 0, writer TEXT, ordinal INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS cards(
    id TEXT PRIMARY KEY, document_id TEXT NOT NULL, revision_id TEXT NOT NULL,
    position INTEGER NOT NULL, word TEXT NOT NULL, snapshot TEXT NOT NULL, note TEXT DEFAULT '',
    mastered INTEGER DEFAULT 0, updated_at TEXT NOT NULL, seq INTEGER DEFAULT 1,
    UNIQUE(document_id, revision_id, position, word)
);
CREATE INDEX IF NOT EXISTS cards_recent ON cards(updated_at DESC, id);
CREATE TABLE IF NOT EXISTS mastery(
    kind TEXT NOT NULL, name TEXT NOT NULL, reading TEXT NOT NULL, state TEXT NOT NULL,
    seq INTEGER NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY(kind,name,reading)
);
INSERT OR IGNORE INTO mastery(kind,name,reading,state,seq,updated_at)
SELECT 'word', json_extract(snapshot,'$.token.lemma'), coalesce(json_extract(snapshot,'$.token.reading'),''),
       'known',1,max(updated_at) FROM cards WHERE word!='' GROUP BY 2,3 HAVING min(mastered)=1;
"""


def _row(cursor, values):
    data = dict(zip((c[0] for c in cursor.get_description()), values))
    for key in ("favorite", "finished", "mastered"):
        if key in data:
            data[key] = bool(data[key])
    if "position" in data:
        data["index"] = data.pop("position")
    return data


def _card(row):
    snapshot = json.loads(row.pop("snapshot"))
    return {**row, **snapshot, "kind": "word" if row["word"] else "bookmark"}


class ReadingStore:
    def __init__(self, library):
        self.library = library
        self.root = library.data_dir
        with file_lock(self.root / ".reader-init.lock"), self.db() as db:
            db.execute("PRAGMA journal_mode=WAL").fetchall()
            db.execute(_SCHEMA)

    @contextmanager
    def db(self, write=False):
        try:
            with _open_directory(self.root, create=True):
                flags = apsw.SQLITE_OPEN_READWRITE | apsw.SQLITE_OPEN_CREATE | apsw.SQLITE_OPEN_NOFOLLOW
                db = apsw.Connection(str(self.root / "reader.sqlite3"), flags=flags)
                try:
                    db.set_busy_timeout(5000)
                    db.set_row_trace(_row)
                    if write:
                        db.execute("BEGIN IMMEDIATE")
                    yield db
                    if write:
                        db.execute("COMMIT")
                finally:
                    db.close()
        except (OSError, apsw.Error):
            raise StudioError("读书记录暂时无法保存或读取。") from None

    def all(self):
        with self.db() as db:
            return {r["document_id"]: r for r in db.execute("SELECT * FROM reading")}

    @staticmethod
    def _get(db, doc):
        row = db.execute("SELECT * FROM reading WHERE document_id=?", (doc["id"],)).fetchone()
        return reading_for(doc, row)

    def positions(self) -> list[dict]:
        """Return only device reconciliation fields, excluding favorites, notes and writer identity."""
        with self.db() as db:
            return list(db.execute("""SELECT document_id,revision_id,position,fraction,finished,updated_at,seq
                                      FROM reading WHERE position IS NOT NULL AND updated_at IS NOT NULL"""))

    def latest(self) -> dict | None:
        """Resolve the latest reading anchor without scanning the full shelf on every job poll."""
        with self.db() as db:
            row = db.execute("""SELECT document_id, revision_id, position FROM reading
                                WHERE position IS NOT NULL AND updated_at IS NOT NULL
                                ORDER BY updated_at DESC, document_id LIMIT 1""").fetchone()
        if not row:
            return None
        try:
            doc = self.library.get_summary(row["document_id"])
        except NotFoundError:
            return None
        if doc["revision_id"] == row["revision_id"]:
            return {"id": doc["id"], "title": doc["title"], "index": row["index"]}
        return None

    def get(self, doc):
        with self.db() as db:
            return self._get(db, doc)

    def favorite(self, document_id, value):
        doc = self.library.get_summary(document_id)
        with self.db(True) as db:
            db.execute("""INSERT INTO reading(document_id,favorite) VALUES(?,?)
                          ON CONFLICT(document_id) DO UPDATE SET favorite=excluded.favorite""", (document_id, value))
            return self._get(db, doc)

    def _check(self, document_id, revision_id, index):
        doc = self.library.get_summary(document_id)
        if revision_id != doc["revision_id"]:
            raise ConflictError("原文已更新，请重新打开作品。")
        if not 0 <= index < doc["segment_count"]:
            raise ValidationError("段号不在本文范围内。")
        return doc

    def save(self, document_id, *, revision_id, index, fraction, finished, expected_seq, writer=None, order=0):
        with self.db(True) as db:
            doc = self._check(document_id, revision_id, index)
            current = db.execute("SELECT seq,writer,ordinal FROM reading WHERE document_id=?", (document_id,)).fetchone()
            same_writer = current and writer and current["writer"] == writer
            if ((same_writer and order <= current["ordinal"]) or
                    (not same_writer and (current["seq"] if current else 0) != expected_seq)):
                raise ConflictError("其他页面已更新进度，请重新打开文章以继续。")
            db.execute("""INSERT INTO reading(document_id,revision_id,position,fraction,finished,updated_at,seq,writer,ordinal)
                          VALUES(?,?,?,?,?,?,1,?,?) ON CONFLICT(document_id) DO UPDATE SET
                          revision_id=excluded.revision_id, position=excluded.position, fraction=excluded.fraction,
                          finished=excluded.finished, updated_at=excluded.updated_at, seq=reading.seq+1,
                          writer=excluded.writer, ordinal=excluded.ordinal""",
                       (document_id, revision_id, index, fraction, finished, utc_now(), writer, order))
            return self._get(db, doc)

    def bookmarks(self, doc):
        if not doc["segments"]:
            return
        with self.db() as db:
            rows = db.execute("""SELECT id,position,note,seq FROM cards
                                 WHERE document_id=? AND revision_id=? AND word='' AND position BETWEEN ? AND ?""",
                              (doc["id"], doc["revision_id"], doc["segments"][0]["index"], doc["segments"][-1]["index"]))
            marks = {r["index"]: r for r in rows}
        for segment in doc["segments"]:
            segment["bookmark"] = marks.get(segment["index"])

    def mastery(self) -> list[dict]:
        with self.db() as db:
            return list(db.execute("SELECT * FROM mastery ORDER BY updated_at DESC"))

    @staticmethod
    def _mark(db, kind, name, reading, state, expected_seq=None, skip_card=None):
        key = kind, name.strip(), reading.strip()
        if (not key[1] or (kind == "grammar" and key[2]) or
                any(not text.isprintable() for text in key[1:])):
            raise ValidationError("学习项目格式无效。")
        query = "SELECT * FROM mastery WHERE kind=? AND name=? AND reading=?"
        current = db.execute(query, key).fetchone()
        if current and current["state"] == state:
            return current
        if expected_seq is not None and expected_seq != (current["seq"] if current else 0):
            raise ConflictError("其他设备已修改这个学习项目。")
        db.execute("""INSERT INTO mastery(kind,name,reading,state,seq,updated_at) VALUES(?,?,?,?,1,?)
                      ON CONFLICT(kind,name,reading) DO UPDATE SET
                        state=excluded.state,seq=seq+1,updated_at=excluded.updated_at""", (*key, state, utc_now()))
        if kind == "word":
            known = int(state == "known")
            db.execute("""UPDATE cards SET mastered=?,seq=seq+1 WHERE word!='' AND id IS NOT ? AND mastered!=?
                          AND json_extract(snapshot,'$.token.lemma')=?
                          AND coalesce(json_extract(snapshot,'$.token.reading'),'')=?""",
                       (known, skip_card, known, *key[1:]))
        return db.execute(query, key).fetchone()

    def mark(self, *, kind: str, name: str, reading: str, state: str, expected_seq: int) -> dict:
        with self.db(True) as db:
            return self._mark(db, kind, name, reading, state, expected_seq)

    def lookup(self, document_id, revision_id, index):
        self._check(document_id, revision_id, index)
        from .lexicon import story_terms, story_vocabulary
        source = self.library.get_revision(document_id, revision_id)
        text = source["segments"][index]["source"]
        terms = story_terms(source["metadata"])
        result = story_vocabulary(self.root, text, terms) if terms else lookup_segment(self.root, text)
        with self.db() as db:
            rows = db.execute("""SELECT id,word,note,seq FROM cards WHERE document_id=? AND revision_id=?
                                 AND position=? AND word!=''""", (document_id, revision_id, index))
            saved = {r["word"]: r for r in rows}
            familiar = {(row["name"], row["reading"]) for row in db.execute(
                "SELECT name, reading FROM mastery WHERE kind='word' AND state='known'"
            )}
        refs = lookup_index(self.root)
        tokens = []
        for token in result["tokens"]:
            word = token | {"saved": saved.get(token["text"])}
            if (token["lemma"], token.get("reading", "")) in familiar:
                word["familiar"] = True
            if ref := evidence(refs, token["lemma"]):
                word["exam"] = ref
            tokens.append(word)
        return {**result, "tokens": tokens}

    def add(self, document_id, *, revision_id, index, version_id, word="", note=""):
        self._check(document_id, revision_id, index)
        doc = self.library.get_document(document_id, version_id)
        if doc["revision_id"] != revision_id or doc["version_id"] != version_id:
            raise ConflictError("译文版本已变化，请刷新后再收藏。")
        segment = doc["segments"][index]
        snapshot = {"title": doc["title"], "version_id": version_id, "source": segment["source"],
                    "translation": segment["text"], "created_at": utc_now()}
        if word:
            from .lexicon import story_terms, story_vocabulary
            terms = story_terms(doc["metadata"])
            result = (story_vocabulary(self.root, segment["source"], terms) if terms
                      else lookup_segment(self.root, segment["source"]))
            token = next((tok for tok in result["tokens"] if tok["text"] == word), None)
            if not token:
                from .lexicon import tap_words
                candidates = tap_words(self.root, [segment["source"]])[0]
                token = next((tok for tok in candidates if tok["text"] == word), None)
            if not token:
                raise ValidationError("没有找到对应的日文词语。")
            snapshot.update(token=token, credit={k: v for k, v in result.items() if k != "tokens"})
        key = (document_id, revision_id, index, word)
        with self.db(True) as db:
            known = word and db.execute(
                "SELECT 1 FROM mastery WHERE kind='word' AND name=? AND reading=? AND state='known'",
                (token["lemma"], token.get("reading", "")),
            ).fetchone()
            db.execute("""INSERT INTO cards(id,document_id,revision_id,position,word,snapshot,note,updated_at,mastered)
                          VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(document_id,revision_id,position,word) DO NOTHING""",
                       (secrets.token_hex(32), *key, json.dumps(snapshot, ensure_ascii=False), note, utc_now(),
                        int(bool(known))))
            card = _card(db.execute("""SELECT * FROM cards WHERE document_id=? AND revision_id=?
                                       AND position=? AND word=?""", key).fetchone())
            if note and note != card["note"]:
                raise ConflictError("这段已有另一条笔记。请先复制草稿，再去学习本合并。")
            return card

    def change(self, identity, expected_seq, *, remove=False, note=None, mastered=None):
        require_id(identity)
        with self.db(True) as db:
            current = db.execute("SELECT * FROM cards WHERE id=?", (identity,)).fetchone()
            if not current:
                raise NotFoundError("找不到这条学习记录。")
            if current["seq"] != expected_seq:
                raise ConflictError("这条记录已在其他页面修改，请刷新。")
            if remove:
                db.execute("DELETE FROM cards WHERE id=?", (identity,))
                return {"removed": True}
            if mastered is not None and current["word"]:
                token = json.loads(current["snapshot"])["token"]
                self._mark(db, "word", token["lemma"], token.get("reading", ""),
                           "known" if mastered else "normal", skip_card=identity)
            db.execute("""UPDATE cards SET note=coalesce(?,note),mastered=coalesce(?,mastered),
                          seq=seq+1, updated_at=? WHERE id=?""", (note, mastered, utc_now(), identity))
            return _card(db.execute("SELECT * FROM cards WHERE id=?", (identity,)).fetchone())

    def cards(self, offset=0, limit=20, kind="", state="", search="", document_id=""):
        clauses, args = ["1"], []
        if document_id:
            clauses.append("document_id=?")
            args.append(require_id(document_id))
        refs = lookup_index(self.root)
        if kind:
            clauses.append("word=''" if kind == "bookmark" else "word!=''")
        if kind == "n2":
            clauses.append("n2_match(json_extract(snapshot,'$.token.lemma'))")
        if state:
            clauses.append("mastered=?")
            args.append(int(state == "mastered"))
        if search.strip():
            fields = ("title", "source", "translation", "token.lemma", "token.reading", "token.meaning")
            text = " || ' ' || ".join(f"coalesce(json_extract(snapshot,'$.{field}'),'')" for field in fields)
            clauses.append(f"instr(lower({text} || ' ' || note),lower(?))>0")
            args.append(search.strip())
        sql = " FROM cards WHERE " + " AND ".join(clauses)
        with self.db() as db:
            if kind == "n2":
                db.create_scalar_function("n2_match", lambda lemma: int(bool(evidence(refs, lemma))), 1)
            total = db.execute("SELECT count(*) AS n" + sql, args).fetchone()["n"]
            items = [_card(row) for row in db.execute("SELECT *" + sql + " ORDER BY updated_at DESC,id LIMIT ? OFFSET ?",
                                                        (*args, limit, offset))]
        for item in items:
            if item.get("token") and (ref := evidence(refs, item["token"].get("lemma"))):
                item["token"]["exam"] = ref
            try:
                summary = self.library.get_summary(item["document_id"])
                item["stale"] = summary["revision_id"] != item["revision_id"]
                item["translation_changed"] = summary["current_version_id"] != item["version_id"]
            except NotFoundError:
                item["stale"] = True
        return {"items": items, "total": total}
