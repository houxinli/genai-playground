"""私人书架与学习记录。与翻译队列及不可变作品文件分开保存。"""
import json
import secrets
from datetime import datetime, timezone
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
CREATE TABLE IF NOT EXISTS practice_progress(target TEXT PRIMARY KEY,body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS book_marks(id TEXT PRIMARY KEY,body TEXT NOT NULL,deleted INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS reading_history(
    document_id TEXT, revision_id TEXT, position INTEGER, fraction REAL, updated_at TEXT,
    UNIQUE(document_id,revision_id,updated_at)
);
CREATE TABLE IF NOT EXISTS reading_explanations(id TEXT PRIMARY KEY, body TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS reading_requests(at TEXT);
CREATE TABLE IF NOT EXISTS study_device(id INTEGER PRIMARY KEY, seen REAL NOT NULL);
CREATE TABLE IF NOT EXISTS study_selections(
    ticket TEXT PRIMARY KEY, cache_id TEXT NOT NULL, document_id TEXT NOT NULL, span TEXT NOT NULL,
    created REAL NOT NULL, state TEXT NOT NULL, error TEXT
);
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
CREATE INDEX IF NOT EXISTS cards_lemma ON cards(
    json_extract(snapshot,'$.token.lemma'),json_extract(snapshot,'$.token.reading')
) WHERE word!='';
CREATE INDEX IF NOT EXISTS cards_recent ON cards(updated_at DESC, id);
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

    def save(self, document_id, *, revision_id, index, fraction, finished, expected_seq, writer=None, order=0, read_at=None):
        with self.db(True) as db:
            doc = self._check(document_id, revision_id, index)
            now = datetime.now(timezone.utc)
            timestamp = now.isoformat()
            if read_at is not None:
                if read_at > now.timestamp()*1000 + 300000:
                    raise ValidationError("本机时钟超前，请调整系统时间。")
                timestamp = min(now, datetime.fromtimestamp(read_at/1000, timezone.utc)).isoformat()
            current = db.execute("SELECT * FROM reading WHERE document_id=?", (document_id,)).fetchone()
            same_writer = current and writer and current["writer"] == writer
            stale = (current["seq"] if current else 0) != expected_seq
            if same_writer and order <= current["ordinal"]:
                if read_at is not None:
                    return self._get(db, doc)
                raise ConflictError("其他页面已更新进度，请重新打开文章以继续。")
            if stale and not same_writer:
                if (read_at is None or not current or current["revision_id"] != revision_id or
                        not current["updated_at"] or expected_seq > current["seq"]):
                    raise ConflictError("其他页面已更新进度，请重新打开文章以继续。")
                local_loses = current["updated_at"] >= timestamp
                losing = (index, fraction, timestamp) if local_loses else (
                    current["index"], current["fraction"], current["updated_at"])
                db.execute("""INSERT OR IGNORE INTO reading_history
                            (document_id,revision_id,position,fraction,updated_at) VALUES(?,?,?,?,?)""",
                           (document_id, revision_id, *losing))
                db.execute("DELETE FROM reading_history WHERE rowid IN (SELECT rowid FROM reading_history "
                           "ORDER BY updated_at DESC LIMIT -1 OFFSET 150)")
                if local_loses:
                    return self._get(db, doc) | {"conflict":True}
            db.execute("""INSERT INTO reading(document_id,revision_id,position,fraction,finished,updated_at,seq,writer,ordinal)
                          VALUES(?,?,?,?,?,?,1,?,?) ON CONFLICT(document_id) DO UPDATE SET
                          revision_id=excluded.revision_id, position=excluded.position, fraction=excluded.fraction,
                          finished=excluded.finished, updated_at=excluded.updated_at, seq=reading.seq+1,
                          writer=excluded.writer, ordinal=excluded.ordinal""",
                       (document_id, revision_id, index, fraction, finished, timestamp, writer, order))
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
        refs = lookup_index(self.root)
        tokens = []
        for token in result["tokens"]:
            word = token | {"saved": saved.get(token["text"])}
            if ref := evidence(refs, token["lemma"]):
                word["exam"] = ref
            tokens.append(word)
        return {**result, "tokens": tokens}

    def add(self, document_id, *, revision_id, index, version_id, word="", note="", capture_id=None, word_offset=None):
        if capture_id is not None:
            require_id(capture_id)
            if not word or note or word_offset is None:
                raise ValidationError("自动收词需要词形和原文位置。")
        self._check(document_id, revision_id, index)
        doc = self.library.get_document(document_id, None if capture_id else version_id)
        if capture_id:
            version_id = doc["version_id"]
        if doc["revision_id"] != revision_id or doc["version_id"] != version_id:
            raise ConflictError("译文版本已变化，请刷新后再收藏。")
        segment = doc["segments"][index]
        snapshot = {"title": doc["title"], "version_id": version_id, "source": segment["source"],
                    "translation": segment["text"], "created_at": utc_now()}
        if word:
            from .lexicon import story_terms, story_vocabulary, tap_words, apply_terms, credits
            terms = story_terms(doc["metadata"])
            if capture_id is not None:
                text = segment["source"]
                words = apply_terms(text, tap_words(self.root, [text])[0], terms)
                token = next((w for w in words if w["start"] == word_offset and w["text"] == word), None)
                result = credits()
            else:
                result = (story_vocabulary(self.root, segment["source"], terms) if terms
                          else lookup_segment(self.root, segment["source"]))
                token = next((tok for tok in result["tokens"] if tok["text"] == word), None)
                if not token:
                    candidates = tap_words(self.root, [segment["source"]])[0]
                    token = next((tok for tok in candidates if tok["text"] == word), None)
            if not token:
                raise ValidationError("没有找到对应的日文词语。")
            snapshot.update(token=token, credit={k: v for k, v in result.items() if k != "tokens"})
        key = (document_id, revision_id, index, word)
        with self.db(True) as db:
            if capture_id:
                # Both devices can open the same lemma concurrently. Deduplicate under BEGIN IMMEDIATE.
                old = db.execute("""SELECT * FROM cards WHERE word!=''
                    AND json_extract(snapshot,'$.token.lemma')=? AND json_extract(snapshot,'$.token.reading')=?
                    ORDER BY updated_at DESC LIMIT 1""", (token["lemma"], token.get("reading",""))).fetchone()
                if old:
                    return _card(old)
                if db.execute("SELECT 1 FROM cards WHERE id=?", (capture_id,)).fetchone():
                    raise ConflictError("收词请求已使用。")
            db.execute("""INSERT INTO cards(id,document_id,revision_id,position,word,snapshot,note,updated_at)
                          VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(document_id,revision_id,position,word) DO NOTHING""",
                       (capture_id or secrets.token_hex(32), *key, json.dumps(snapshot, ensure_ascii=False), note, utc_now()))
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
        from .practice import annotate
        for item in items:
            annotate(self, item)
            if item.get("token") and (ref := evidence(refs, item["token"].get("lemma"))):
                item["token"]["exam"] = ref
            try:
                summary = self.library.get_summary(item["document_id"])
                item["stale"] = summary["revision_id"] != item["revision_id"]
                item["translation_changed"] = summary["current_version_id"] != item["version_id"]
            except NotFoundError:
                item["stale"] = True
        return {"items": items, "total": total}
