"""Validate the durable job payload before it reaches SQLite."""

import re
from pathlib import PurePosixPath

from .errors import ValidationError
from .storage import canonical_json, require_id

BOUND_ROOT_PATTERN = r"^[0-9]{1,10}-[0-9a-f]{64}$"

_FIELDS = {
    "pixiv_sync": {"library", "picks"},
    "import": {"root_id", "relative_path"},
    "download": {"creator_id", "provider", "limit"},
    "translate": {"document_id", "revision_id", "executor", "base_version_id", "model", "segment_indices", "bundle_id"},
    "package": {"document_ids", "variant", "format", "title"},
    "upload": {"package_id"},
}


def checked(ok):
    if not ok:
        raise ValidationError("任务参数格式无效。")


def safe_identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", value) is not None


def validate_indices(indices):
    checked(isinstance(indices, list) and 0 < len(indices) <= 100000)
    checked(all(type(i) is int and i >= 0 for i in indices) and len(set(indices)) == len(indices))


def validate_payload(kind, payload):
    checked(isinstance(kind, str) and kind in _FIELDS and isinstance(payload, dict))
    checked(not set(payload).difference(_FIELDS[kind]) and len(canonical_json(payload)) <= 1024 * 1024)
    if kind == "pixiv_sync":
        checked(set(payload) == _FIELDS[kind] and all(type(v) is bool for v in payload.values()) and any(payload.values()))
    elif kind == "download":
        checked(payload.get("provider") in ("pixiv", "fanbox") and safe_identifier(payload.get("creator_id")))
        checked(type(payload.get("limit", 20)) is int and 1 <= payload.get("limit", 20) <= 500)
    elif kind == "translate":
        require_id(payload.get("document_id"))
        executor = payload.get("executor", "api")
        checked(executor in ("api", "codex"))
        if "bundle_id" in payload:
            checked(executor == "codex")
            require_id(payload["bundle_id"])
        if executor == "codex":
            checked("model" not in payload)
        if "revision_id" in payload:
            require_id(payload["revision_id"])
        if payload.get("base_version_id") is not None:
            require_id(payload["base_version_id"])
        if "model" in payload:
            checked(isinstance(payload["model"], str) and len(payload["model"]) <= 256)
        if "segment_indices" in payload:
            validate_indices(payload["segment_indices"])
    elif kind == "package":
        ids = payload.get("document_ids")
        checked(isinstance(ids, list) and 0 < len(ids) <= 500)
        for identity in ids:
            require_id(identity)
        checked(len(set(ids)) == len(ids) and payload.get("format") in ("txt", "epub"))
        checked(payload.get("variant") in ("zh", "bilingual"))
        title = payload.get("title")
        checked(isinstance(title, str) and title.strip() and len(title) <= 200 and title.isprintable())
    elif kind == "upload":
        require_id(payload.get("package_id"))
    else:
        root_id = payload.get("root_id")
        if not isinstance(root_id, str) or not re.fullmatch(BOUND_ROOT_PATTERN, root_id):
            raise ValidationError("导入目录缺少有效绑定，请重新选择并预检。")
        path = payload.get("relative_path", "")
        checked(isinstance(path, str) and len(path) <= 4096 and "\x00" not in path and "\\" not in path)
        checked(not PurePosixPath(path).is_absolute() and ".." not in PurePosixPath(path).parts)
