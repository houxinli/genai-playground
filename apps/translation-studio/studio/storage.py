"""Canonical JSON, durable replacement, and advisory locks for a local volume."""

import hashlib
import json
import os
import re
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import fcntl

from .errors import ConflictError, StudioError, ValidationError

_ID = re.compile(r"[0-9a-f]{64}")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def require_id(value: str) -> str:
    if not isinstance(value, str) or _ID.fullmatch(value) is None:
        raise ValidationError("对象 ID 格式无效。")
    return value


def canonical_json(value: Any) -> bytes:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode(
            "utf-8"
        )
    except (TypeError, ValueError, RecursionError):
        raise ValidationError("数据必须是有效的 UTF-8 JSON。") from None


def digest_json(value: Any) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_bytes())
    except FileNotFoundError:
        raise
    except (OSError, ValueError, RecursionError):
        raise StudioError("工作台数据无法读取。") from None


def _sync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _ensure_directory(path: Path) -> None:
    if path.is_dir():
        return
    _ensure_directory(path.parent)
    try:
        path.mkdir()
    except FileExistsError:
        if not path.is_dir():
            raise
    _sync_directory(path.parent)


def atomic_write_json(path: Path, value: Any) -> None:
    """Write a complete object and fsync before durably replacing its destination."""
    data = canonical_json(value) + b"\n"
    temporary = None
    try:
        _ensure_directory(path.parent)
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".write-", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        _sync_directory(path.parent)
    except OSError:
        raise StudioError("工作台数据无法写入。") from None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def write_immutable(path: Path, value: dict) -> None:
    """Create an object under its owner's lock, or confirm identical existing content."""
    try:
        existing = read_json(path)
    except FileNotFoundError:
        atomic_write_json(path, value)
    else:
        if canonical_json(existing) != canonical_json(value):
            raise ConflictError("同一对象 ID 对应不同内容。")


@contextmanager
def file_lock(path: Path) -> Iterator[None]:
    """Hold an exclusive flock for the duration of the enclosed operation."""
    try:
        _ensure_directory(path.parent)
        with path.open("ab") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            yield
    except OSError:
        raise StudioError("工作台数据无法锁定或写入。") from None
