"""Durable SQLite leases. A write transaction serializes final commits with takeover."""

import json
import os
import re
import secrets
import stat
import time
from contextlib import contextmanager
from pathlib import Path

import apsw

from .config import validate_disjoint_paths
from .errors import ConflictError, NotFoundError, StudioError, ValidationError
from .job_inputs import validate_payload
from .storage import _open_directory, canonical_json, require_id, utc_now

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL, status TEXT NOT NULL,
    progress TEXT DEFAULT '', completed INTEGER DEFAULT 0, total INTEGER DEFAULT 0,
    attempt INTEGER DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    error TEXT, result TEXT, cancel_requested INTEGER DEFAULT 0,
    lease_owner TEXT, lease_until REAL, idem TEXT UNIQUE, losses INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS jobs_page ON jobs(created_at,id);
CREATE INDEX IF NOT EXISTS jobs_next ON jobs(status,created_at);
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY, job_id TEXT NOT NULL, created_at TEXT NOT NULL, level TEXT NOT NULL, message TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS events_job ON events(job_id,seq);
"""


def _safe_message(message):
    secret_names = (
        "ACCESS_TOKEN",
        "LLM_API_KEY",
        "PIXIV_REFRESH_TOKEN",
        "FANBOX_SESSION_ID",
        "GOOGLE_CLIENT_SECRET",
        "GOOGLE_REFRESH_TOKEN",
        "GOOGLE_ACCESS_TOKEN",
    )
    message = str(message)
    for name in secret_names:
        value = os.environ.get("STUDIO_" + name)
        if value:
            message = message.replace(value, "[已隐藏]")
    message = re.sub(r"(?i)\bBearer\s+[^\s,;]+", "Bearer [已隐藏]", message)
    return " ".join(message.splitlines())[:1024]


def _record(cursor, values):
    return dict(zip((c[0] for c in cursor.get_description()), values))


def _decode(row):
    row.pop("idem")
    row.pop("losses")
    row["payload"] = json.loads(row["payload"])
    row["result"] = json.loads(row["result"]) if row["result"] is not None else None
    row["cancel_requested"] = bool(row["cancel_requested"])
    return row


class JobQueue:
    def __init__(self, data_dir):
        self.data_dir = Path(data_dir).absolute()
        validate_disjoint_paths(self.data_dir, [])
        with self._connection() as db:
            db.execute("PRAGMA journal_mode=WAL").fetchall()
            db.execute(_SCHEMA)

    @contextmanager
    def _connection(self, *, write=False):
        try:
            with _open_directory(self.data_dir, create=True) as directory:
                for suffix in ("", "-journal", "-wal", "-shm"):
                    try:
                        mode = os.stat(
                            "runtime.sqlite3" + suffix, dir_fd=directory, follow_symlinks=False
                        ).st_mode
                    except FileNotFoundError:
                        continue
                    if not stat.S_ISREG(mode):
                        raise ValidationError("队列文件必须是普通文件。")
                flags = apsw.SQLITE_OPEN_READWRITE | apsw.SQLITE_OPEN_CREATE | apsw.SQLITE_OPEN_NOFOLLOW
                db = apsw.Connection(str(self.data_dir / "runtime.sqlite3"), flags=flags)
                try:
                    db.set_busy_timeout(10000)
                    db.set_row_trace(_record)
                    if write:
                        db.execute("BEGIN IMMEDIATE")
                    yield db
                    if write:
                        db.execute("COMMIT")
                finally:
                    db.close()
        except (apsw.Error, OSError):
            raise StudioError("任务队列无法读写。") from None

    @staticmethod
    def _row(db, job_id):
        row = db.execute("SELECT * FROM jobs WHERE id=?", (require_id(job_id),)).fetchone()
        if row is None:
            raise NotFoundError("找不到任务。")
        return row

    @staticmethod
    def _event(db, job_id, message, level="info"):
        db.execute(
            "INSERT INTO events(job_id,created_at,level,message) VALUES(?,?,?,?)",
            (job_id, utc_now(), level, message),
        )

    def enqueue(self, kind, payload, idempotency_key=None):
        validate_payload(kind, payload)
        if idempotency_key is not None and not (
            isinstance(idempotency_key, str) and 0 < len(idempotency_key) <= 256
        ):
            raise ValidationError("幂等键格式无效。")
        encoded = canonical_json(payload).decode()
        with self._connection(write=True) as db:
            old = db.execute("SELECT * FROM jobs WHERE idem=?", (idempotency_key,)).fetchone()
            if old:
                if old["kind"] != kind or old["payload"] != encoded:
                    raise ConflictError("同一幂等键的任务参数已改变。")
                return _decode(old)
            if kind == "pixiv_sync" and db.execute(
                "SELECT 1 FROM jobs WHERE kind='pixiv_sync' AND status IN ('queued','running')"
            ).fetchone():
                raise ConflictError("已有 Pixiv 同步任务，请前往任务页查看。")
            if kind == "translate" and payload.get("executor") == "codex":
                previous = db.execute(
                    "SELECT * FROM jobs WHERE kind='translate' AND status IN ('queued','running') AND payload=?",
                    (encoded,),
                ).fetchone()
                if previous:
                    if idempotency_key is not None:
                        raise ConflictError("已有相同翻译任务，请查看任务队列。")
                    return _decode(previous)
            identity, now = secrets.token_hex(32), utc_now()
            db.execute(
                "INSERT INTO jobs(id,kind,payload,status,created_at,updated_at,idem) VALUES(?,?,?,'queued',?,?,?)",
                (identity, kind, encoded, now, now, idempotency_key),
            )
            self._event(db, identity, "任务已排队。")
            return _decode(self._row(db, identity))

    def find_idempotent(self, key: str) -> dict | None:
        with self._connection() as db:
            row = db.execute("SELECT * FROM jobs WHERE idem=?", (key,)).fetchone()
            return _decode(row) if row is not None else None

    def list_jobs(self, limit=100):
        return self.job_page(limit)["items"]

    def job_page(self, limit: int = 100, cursor: str | None = None) -> dict:
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValidationError("任务数量限制无效。")
        with self._connection() as db:
            query = "SELECT * FROM jobs"
            params = []
            if cursor is not None:
                anchor = db.execute("SELECT created_at FROM jobs WHERE id=?", (require_id(cursor),)).fetchone()
                if anchor is None:
                    raise ValidationError("任务分页游标无效。")
                query += " WHERE (created_at,id) < (?,?)"
                params.extend((anchor["created_at"], cursor))
            rows = list(db.execute(query + " ORDER BY created_at DESC,id DESC LIMIT ?", (*params, limit + 1)))
        return {"items": [_decode(row) for row in rows[:limit]],
                "next_cursor": rows[limit - 1]["id"] if len(rows) > limit else None}

    def get(self, job_id):
        with self._connection() as db:
            return _decode(self._row(db, job_id))

    def events(self, job_id):
        with self._connection() as db:
            self._row(db, job_id)
            return list(db.execute("SELECT * FROM events WHERE job_id=? ORDER BY seq", (job_id,)))

    @staticmethod
    def _release(db, job_id, status, error=None, result=None):
        db.execute(
            """UPDATE jobs SET status=?,error=?,result=?,updated_at=?,lease_owner=NULL,lease_until=NULL
                      WHERE id=?""",
            (status, error, result, utc_now(), job_id),
        )
        JobQueue._event(db, job_id, error or status, "error" if status == "failed" else "info")

    def pixiv_pending(self, waiting_id=None):
        """A missing local login leaves the user request cancellable, without taking a lease."""
        with self._connection(write=bool(waiting_id)) as db:
            row = db.execute("SELECT id,progress FROM jobs WHERE kind='pixiv_sync' AND status='queued' "
                             "ORDER BY created_at,id LIMIT 1").fetchone()
            if not row:
                return None
            if row["id"] == waiting_id and not row["progress"]:
                message = "等待 Mac 读取 Pixiv 登录配置。请在导入页查看本机连接说明。"
                db.execute("UPDATE jobs SET progress=?,updated_at=? WHERE id=?", (message, utc_now(), row["id"]))
                self._event(db, row["id"], message)
            return row["id"]

    def claim(self, worker_id, lease_seconds=60, *, codex=False, pixiv=False, intended=None):
        if not worker_id or not 0 < lease_seconds <= 86400:
            raise ValidationError("租约参数无效。")
        with self._connection(write=True) as db:
            now = time.time()
            for row in list(
                db.execute("SELECT * FROM jobs WHERE status='running' AND lease_until<=?", (now,))
            ):
                if row["cancel_requested"]:
                    self._release(db, row["id"], "cancelled")
                elif row["losses"] >= 2:
                    self._release(db, row["id"], "failed", "worker_lost")
                else:
                    self._release(db, row["id"], "queued")
                    db.execute("UPDATE jobs SET losses=losses+1 WHERE id=?", (row["id"],))
            # Separate SSH workers can overlap. Reserve each document under this same write lock.
            active = list(db.execute(
                """SELECT json_extract(payload,'$.document_id') AS doc FROM jobs
                   WHERE status='running' AND kind='translate' AND json_extract(payload,'$.executor')='codex'"""
            )) if codex else []
            if pixiv and db.execute("SELECT 1 FROM jobs WHERE kind='pixiv_sync' AND status='running'").fetchone():
                return None
            if len(active) >= 2:
                return None
            busy = active[0]["doc"] if active else None
            row = db.execute(
                """SELECT id FROM jobs WHERE status='queued'
                   AND (kind='pixiv_sync')=?
                   AND (? IS NULL OR id=?)
                   AND (kind='translate' AND coalesce(json_extract(payload,'$.executor'),'api')='codex')=?
                   AND (? IS NULL OR json_extract(payload,'$.document_id') IS NOT ?)
                   ORDER BY created_at,id LIMIT 1""", (int(pixiv), intended, intended, int(codex), busy, busy)
            ).fetchone()
            if not row:
                return None
            db.execute(
                """UPDATE jobs SET status='running',lease_owner=?,lease_until=?,updated_at=?,attempt=attempt+1
                          WHERE id=?""",
                (worker_id, now + lease_seconds, utc_now(), row["id"]),
            )
            self._event(db, row["id"], "开始处理任务。")
            return _decode(self._row(db, row["id"]))

    def _owned(self, db, job_id, worker_id, *, allow_cancel=False):
        row = self._row(db, job_id)
        if (
            row["status"] != "running"
            or row["lease_owner"] != worker_id
            or row["lease_until"] <= time.time()
            or (row["cancel_requested"] and not allow_cancel)
        ):
            raise ConflictError("任务已取消或租约已失效。")
        return row

    @contextmanager
    def commit_guard(self, job_id, worker_id):
        with self._connection(write=True) as db:
            self._owned(db, job_id, worker_id)
            yield

    @contextmanager
    def publication(self, job_id, owner, result):
        """在同一写锁内检查租约、提交作品并完成任务。"""
        with self._connection(write=True) as db:
            self._owned(db, job_id, owner)
            yield
            info = result()
            count = info["translated"]
            db.execute("UPDATE jobs SET completed=?, total=?, progress=? WHERE id=?",
                       (count, count, "译文已发布。", job_id))
            self._release(db, job_id, "succeeded", result=canonical_json(info).decode())

    def heartbeat(self, job_id, worker_id, lease_seconds=60):
        with self._connection(write=True) as db:
            self._owned(db, job_id, worker_id)
            db.execute(
                "UPDATE jobs SET lease_until=?,updated_at=? WHERE id=?",
                (time.time() + lease_seconds, utc_now(), job_id),
            )

    def progress(self, job_id, worker_id, completed, total, message):
        with self._connection(write=True) as db:
            self._owned(db, job_id, worker_id)
            message = _safe_message(message)
            if not 0 <= completed <= total:
                raise ValidationError("任务进度无效。")
            db.execute(
                "UPDATE jobs SET completed=?,total=?,progress=?,updated_at=? WHERE id=?",
                (completed, total, message, utc_now(), job_id),
            )
            self._event(db, job_id, message)

    def finish(self, job_id, worker_id, result):
        with self._connection(write=True) as db:
            self._owned(db, job_id, worker_id)
            self._release(db, job_id, "succeeded", result=canonical_json(result).decode())

    def fail(self, job_id, worker_id, error):
        with self._connection(write=True) as db:
            row = self._owned(db, job_id, worker_id, allow_cancel=True)
            if row["cancel_requested"]:
                self._release(db, job_id, "cancelled")
            else:
                self._release(db, job_id, "failed", _safe_message(error))

    def cancel(self, job_id):
        with self._connection(write=True) as db:
            status = self._row(db, job_id)["status"]
            if status in ("running", "queued"):
                db.execute("UPDATE jobs SET cancel_requested=1,updated_at=? WHERE id=?", (utc_now(), job_id))
                if status == "queued":
                    self._release(db, job_id, "cancelled")
                else:
                    self._event(db, job_id, "已请求取消。")
            return _decode(self._row(db, job_id))

    def retry(self, job_id):
        with self._connection(write=True) as db:
            row = self._row(db, job_id)
            if row["kind"] == "pixiv_sync" and db.execute(
                "SELECT 1 FROM jobs WHERE kind='pixiv_sync' AND status IN ('queued','running')"
            ).fetchone():
                raise ConflictError("已有 Pixiv 同步任务。")
            if row["kind"] == "translate" and db.execute(
                "SELECT 1 FROM jobs WHERE kind='translate' AND payload=? AND status IN ('queued','running') AND id!=?",
                (row["payload"], job_id),
            ).fetchone():
                raise ConflictError("已有相同翻译任务正在等待或执行。")
            if row["status"] not in ("failed", "cancelled"):
                raise ConflictError("仅失败或取消的任务可以重试。")
            db.execute(
                """UPDATE jobs SET status='queued',error=NULL,cancel_requested=0,completed=0,total=0,
                          progress='',losses=0,updated_at=? WHERE id=?""",
                (utc_now(), job_id),
            )
            self._event(db, job_id, "任务重新排队。")
            return _decode(self._row(db, job_id))

    def is_cancelled(self, job_id, worker_id):
        with self._connection() as db:
            try:
                self._owned(db, job_id, worker_id)
            except ConflictError:
                return True
            return False
