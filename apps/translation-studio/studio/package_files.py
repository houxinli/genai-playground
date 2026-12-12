"""Descriptor-relative staging and reads for immutable packages."""

import os
import secrets
from contextlib import contextmanager

from .errors import StudioError
from .storage import _open_directory, _open_file


@contextmanager
def open_binary(path):
    try:
        with (
            _open_directory(path.parent) as parent,
            os.fdopen(_open_file(parent, path.name, os.O_RDONLY), "rb") as stream,
        ):
            yield stream
    except OSError:
        raise StudioError("无法读取产物文件。") from None


@contextmanager
def stage_package(root, identity):
    name = ".stage-" + secrets.token_hex(16)
    try:
        with _open_directory(root, create=True) as root_fd:
            os.mkdir(name, 0o700, dir_fd=root_fd)
            stage_fd = os.open(name, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW, dir_fd=root_fd)
            committed = False

            def publish():
                nonlocal committed
                os.rename(name, identity, src_dir_fd=root_fd, dst_dir_fd=root_fd)
                committed = True
                os.fsync(root_fd)

            try:
                yield stage_fd, publish
            finally:
                if not committed:
                    for entry in os.listdir(stage_fd):
                        os.unlink(entry, dir_fd=stage_fd)
                os.close(stage_fd)
                if not committed:
                    os.rmdir(name, dir_fd=root_fd)
    except OSError:
        raise StudioError("产物暂存目录无法读写。") from None


def stage_file(descriptor, name, content):
    with os.fdopen(_open_file(descriptor, name, os.O_CREAT | os.O_EXCL | os.O_WRONLY), "wb") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())

@contextmanager
def stage_stream(descriptor, name):
    with os.fdopen(_open_file(descriptor, name, os.O_CREAT | os.O_EXCL | os.O_RDWR), "w+b") as stream:
        yield stream
        stream.flush()
        os.fsync(stream.fileno())
