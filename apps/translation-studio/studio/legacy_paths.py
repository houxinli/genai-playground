"""Read legacy files beneath an open directory without following symlinks."""

import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

from .errors import ValidationError

MAX_FILES = 10_000
MAX_FILE_BYTES = 20 * 1024 * 1024
_DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def relative_selection(value: str) -> PurePosixPath:
    if not isinstance(value, str) or "\x00" in value or "\\" in value:
        raise ValidationError("导入路径格式无效。")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts:
        raise ValidationError("导入路径必须位于所选根目录中。")
    return path


@contextmanager
def _directory(descriptor: int, parts: tuple[str, ...]) -> Iterator[int]:
    current = os.dup(descriptor)
    try:
        for component in parts:
            child = os.open(component, _DIRECTORY_FLAGS, dir_fd=current)
            os.close(current)
            current = child
        yield current
    finally:
        os.close(current)


@contextmanager
def open_root(path: Path) -> Iterator[int]:
    try:
        descriptor = os.open(path, _DIRECTORY_FLAGS)
    except OSError:
        raise ValidationError("导入根目录不可读取或是符号链接。") from None
    try:
        yield descriptor
    finally:
        os.close(descriptor)


def inventory(root: int, selected: PurePosixPath) -> list[tuple[PurePosixPath, str | None]]:
    """List regular files and describe inaccessible entries without opening their contents."""
    files: list[tuple[PurePosixPath, str | None]] = []
    if selected.parts:
        try:
            with _directory(root, selected.parts[:-1]) as parent:
                mode = os.stat(selected.name, dir_fd=parent, follow_symlinks=False).st_mode
        except OSError:
            raise ValidationError("导入路径不存在、不可读取或经过符号链接。") from None
        if stat.S_ISREG(mode):
            return [(selected, None)]
        if not stat.S_ISDIR(mode):
            raise ValidationError("导入路径必须是普通文件或目录。")

    pending = [selected]
    visited = 0
    while pending:
        directory = pending.pop()
        try:
            with _directory(root, directory.parts) as descriptor, os.scandir(descriptor) as entries:
                for entry in entries:
                    visited += 1
                    if visited > MAX_FILES * 5:
                        raise ValidationError("导入范围过大，请选择较小的范围。")
                    if entry.name.startswith("."):
                        continue
                    path = directory / entry.name
                    if entry.is_dir(follow_symlinks=False):
                        pending.append(path)
                    elif entry.is_symlink():
                        files.append((path, "已拒绝符号链接。"))
                    elif entry.is_file(follow_symlinks=False):
                        files.append((path, None))
                    else:
                        files.append((path, "已拒绝非普通文件。"))
                    if len(files) > MAX_FILES:
                        raise ValidationError("导入范围超过 10000 个文件，请选择较小的范围。")
        except OSError:
            if directory == selected:
                raise ValidationError("无法读取所选导入目录。") from None
            files.append((directory, "无法读取目录。"))
            if len(files) > MAX_FILES:
                raise ValidationError("导入范围超过 10000 个文件，请选择较小的范围。")
    return sorted(files)


def read_legacy_file(root: int, path: PurePosixPath) -> bytes:
    """Open only a bounded regular file with no symlink components below root."""
    try:
        with _directory(root, path.parts[:-1]) as parent:
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
            descriptor = os.open(path.name, flags, dir_fd=parent)
            with os.fdopen(descriptor, "rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode):
                    raise ValidationError("导入对象必须是普通文件。")
                if info.st_size > MAX_FILE_BYTES:
                    raise ValidationError("文件超过 20 MiB。")
                content = stream.read(MAX_FILE_BYTES + 1)
                if len(content) > MAX_FILE_BYTES:
                    raise ValidationError("文件超过 20 MiB。")
                return content
    except OSError:
        raise ValidationError("文件无法读取或经过符号链接。") from None
