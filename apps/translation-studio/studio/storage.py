"""Canonical JSON, durable replacement, and advisory locks for a local volume."""

import hashlib
import json
import os
import re
import stat
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager, nullcontext
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import fcntl

from .errors import ConflictError, StudioError, ValidationError

_ID = re.compile(r"[0-9a-f]{64}")
_DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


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


@contextmanager
def _open_directory(path: Path, *, create: bool = False) -> Iterator[int]:
    """Walk and create storage directories relative to descriptors with no symlink traversal."""
    full_path = path.absolute()
    if ".." in full_path.parts:
        raise ValidationError("工作台目录路径无效。")
    descriptor = os.open(full_path.anchor, _DIRECTORY_FLAGS)
    try:
        for name in full_path.parts[1:]:
            try:
                child = os.open(name, _DIRECTORY_FLAGS, dir_fd=descriptor)
            except FileNotFoundError:
                if not create:
                    raise
                try:
                    os.mkdir(name, dir_fd=descriptor)
                except FileExistsError:
                    pass
                os.fsync(descriptor)
                child = os.open(name, _DIRECTORY_FLAGS, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        yield descriptor
    finally:
        os.close(descriptor)


def _open_file(parent: int, name: str, flags: int) -> int:
    descriptor = os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=parent)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ValidationError("工作台文件必须是普通文件。")
    except (OSError, ValidationError):
        os.close(descriptor)
        raise
    return descriptor


def read_json(path: Path) -> Any:
    try:
        with _open_directory(path.parent) as parent, os.fdopen(_open_file(parent, path.name, os.O_RDONLY), "rb") as stream:
            return json.load(stream)
    except FileNotFoundError:
        raise
    except (OSError, ValueError, RecursionError):
        raise StudioError("工作台数据无法读取。") from None


class _PreparedJSON:
    """Stage files under pinned parent directories before taking the queue write lock."""

    def __init__(self, stack: ExitStack):
        self.stack = stack
        self.parents = {}
        self.pending = {}
        self.immutable_by_parent = {}

    def parent_fd(self, directory):
        if directory not in self.parents:
            self.parents[directory] = self.stack.enter_context(_open_directory(directory, create=True))
        return self.parents[directory]

    def write(self, path: Path, value: Any):
        data = canonical_json(value) + b"\n"
        parent = self.parent_fd(path.parent)
        temporary = f".write-{uuid4().hex}"
        descriptor = _open_file(parent, temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL)

        def discard():
            try:
                os.unlink(temporary, dir_fd=parent)
            except FileNotFoundError:
                pass

        self.stack.callback(discard)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        self.pending[path] = parent, temporary

    def immutable(self, path: Path, value: dict):
        # A previous failed directory fsync may have left an identical visible
        # object. Re-sync its directory even when its bytes can be reused.
        parent = self.parent_fd(path.parent)
        self.immutable_by_parent.setdefault(parent, []).append(path)
        if path in self.pending:
            existing = read_json(path.parent / self.pending[path][1])
        else:
            try:
                existing = read_json(path)
            except FileNotFoundError:
                self.write(path, value)
                return
        if canonical_json(existing) != canonical_json(value):
            raise ConflictError("同一对象 ID 对应不同内容。")

    def commit(self):
        for path, (parent, _) in self.pending.items():
            try:
                mode = os.stat(path.name, dir_fd=parent, follow_symlinks=False).st_mode
            except FileNotFoundError:
                continue
            if not stat.S_ISREG(mode):
                raise ValidationError("工作台文件必须是普通文件。")
        # An immutable object's directory entry must be durable before a
        # published reference can select it. Sync once per object directory.
        for parent, paths in self.immutable_by_parent.items():
            for path in paths:
                staged = self.pending.pop(path, None)
                if staged is not None:
                    os.replace(staged[1], path.name, src_dir_fd=parent, dst_dir_fd=parent)
            os.fsync(parent)
        for path, (parent, temporary) in self.pending.items():
            os.replace(temporary, path.name, src_dir_fd=parent, dst_dir_fd=parent)
            os.fsync(parent)


@contextmanager
def json_batch(commit_guard=nullcontext):
    """Call under the object's flock. Fence ownership only for final replacements."""
    try:
        with ExitStack() as stack:
            batch = _PreparedJSON(stack)
            yield batch
            with commit_guard():
                batch.commit()
    except OSError:
        raise StudioError("工作台数据无法写入。") from None


def atomic_write_json(path: Path, value: Any, *, commit_guard=nullcontext) -> None:
    with json_batch(commit_guard) as batch:
        batch.write(path, value)


def write_immutable(path: Path, value: dict) -> None:
    """Create an object under its owner's lock, or confirm identical existing content."""
    with json_batch() as batch:
        batch.immutable(path, value)


@contextmanager
def file_lock(path: Path) -> Iterator[None]:
    """Hold an exclusive flock on a regular file for the enclosed operation."""
    try:
        with _open_directory(path.parent, create=True) as parent:
            # On Darwin, competing O_CREAT|O_NOFOLLOW opens of a missing lock
            # can return ENOENT. Elect one creator, then open the existing inode.
            try:
                descriptor = _open_file(parent, path.name, os.O_RDWR | os.O_CREAT | os.O_EXCL)
            except FileExistsError:
                descriptor = _open_file(parent, path.name, os.O_RDWR)
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX)
                yield
            finally:
                os.close(descriptor)
    except OSError:
        raise StudioError("工作台数据无法锁定或写入。") from None
