"""Verified, resumable Google Drive uploads scoped to one configured parent."""

import hashlib
import os
import re
from contextlib import nullcontext
from pathlib import Path

from .errors import ConflictError, ValidationError
from .http_client import ConnectorError, client_scope, json_object, request, trusted_url
from .job_inputs import safe_identifier
from .package_files import open_binary
from .storage import atomic_write_json, digest_json, file_lock, read_json, require_id, utc_now

_FILES = "https://www.googleapis.com/drive/v3/files"
_UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
_FIELDS = "id,name,parents,appProperties,size,md5Checksum,trashed"
_SESSION_HOSTS = {"www.googleapis.com", "content.googleapis.com", "upload.googleapis.com"}


class _Session:
    def __init__(self, settings, client, active):
        self.settings, self.client, self.active = settings, client, active
        self.token = settings.google_access_token
        self.refreshed = False
        if not self.token:
            self.refresh()

    def refresh(self):
        cfg = self.settings
        if not (cfg.google_client_id and cfg.google_client_secret and cfg.google_refresh_token):
            raise ConnectorError(
                "需要 STUDIO_GOOGLE_ACCESS_TOKEN 或完整的 STUDIO_GOOGLE_CLIENT_ID、"
                "STUDIO_GOOGLE_CLIENT_SECRET、STUDIO_GOOGLE_REFRESH_TOKEN。"
            )
        data = {
            "grant_type": "refresh_token",
            "client_id": cfg.google_client_id,
            "client_secret": cfg.google_client_secret,
            "refresh_token": cfg.google_refresh_token,
        }
        result = json_object(
            request(
                self.client,
                "POST",
                "https://oauth2.googleapis.com/token",
                data=data,
                before_request=self.active,
            )
        )
        token = result.get("access_token")
        if not isinstance(token, str) or not token:
            raise ConnectorError("authentication_required：Drive 未签发访问令牌。")
        self.token = token
        self.refreshed = True

    def call(self, method, url, *, headers=None, **kwargs):
        stream = kwargs.get("content")
        start = stream.tell() if stream is not None else None

        def send():
            return request(
                self.client,
                method,
                url,
                headers={**(headers or {}), "Authorization": "Bearer " + self.token},
                before_request=self.active,
                **kwargs,
            )

        try:
            return send()
        except ConnectorError as exc:
            if exc.status != 401 or self.refreshed or not self.settings.google_refresh_token:
                raise
        if stream is not None:
            stream.seek(start)
        self.refresh()
        return send()

    def find(self, folder, identity, sha256):
        query = (
            f"'{folder}' in parents and trashed = false and "
            f"appProperties has {{ key='package_id' and value='{identity}' }} and "
            f"appProperties has {{ key='sha256' and value='{sha256}' }}"
        )
        params = {
            "q": query,
            "fields": "nextPageToken,incompleteSearch,files(" + _FIELDS + ")",
            "pageSize": 100,
            "spaces": "drive",
            "supportsAllDrives": "true",
            "includeItemsFromAllDrives": "true",
        }
        pages = set()
        while True:
            data = json_object(self.call("GET", _FILES, params=params))
            files = data.get("files")
            if not isinstance(files, list) or data.get("incompleteSearch"):
                raise ConnectorError("无法确认云端是否已有相同产物。")
            if files:
                return files[0]
            token = data.get("nextPageToken")
            if not token:
                return None
            if not isinstance(token, str) or token in pages or len(pages) >= 100:
                raise ConnectorError("Drive 查询分页无效。")
            pages.add(token)
            params["pageToken"] = token


def _get_file(session, identity):
    return json_object(
        session.call("GET", _FILES + "/" + identity, params={"fields": _FIELDS, "supportsAllDrives": "true"})
    )


def _verified(session, remote, size, md5, folder, properties, expected_id):
    if not isinstance(remote, dict) or not safe_identifier(remote.get("id")):
        raise ConnectorError("Drive 未返回有效文件 ID。")
    identity = remote["id"]
    if expected_id is not None and identity != expected_id:
        raise ConnectorError("Drive 文件 ID 与预留 ID 不一致。")
    if any(
        remote.get(field) is None for field in ("md5Checksum", "size", "parents", "appProperties", "trashed")
    ):
        remote = _get_file(session, identity)
    parents, props = remote.get("parents"), remote.get("appProperties")
    if (
        remote.get("id") != identity
        or remote.get("trashed") is not False
        or str(remote.get("size")) != str(size)
        or remote.get("md5Checksum") != md5
        or not isinstance(parents, list)
        or folder not in parents
        or not isinstance(props, dict)
        or not all(props.get(k) == v for k, v in properties.items())
    ):
        raise ConnectorError("Drive 文件标识、目录、大小或 MD5 校验失败。")
    return identity


class DriveClient:
    def __init__(self, settings, client=None, *, commit_guard=nullcontext, cancelled=lambda: False):
        self.settings, self.client = settings, client
        self.commit_guard, self.cancelled = commit_guard, cancelled

    def _active(self):
        if self.cancelled():
            raise ConflictError("任务已取消或租约已失效。")

    def upload(self, package_path, manifest, *, receipt_path):
        self._active()
        folder = self.settings.drive_folder_id
        if not safe_identifier(folder):
            raise ValidationError("需要有效的 STUDIO_DRIVE_FOLDER_ID。")
        identity, sha256 = require_id(manifest["id"]), require_id(manifest["sha256"])
        path, receipt = Path(package_path).absolute(), Path(receipt_path).absolute()
        if (
            not path.is_relative_to(self.settings.data_dir)
            or not receipt.is_relative_to(self.settings.data_dir)
            or ".." in path.parts
            or ".." in receipt.parts
            or path.name != manifest["filename"]
        ):
            raise ValidationError("上传产物或收据路径无效。")
        with open_binary(path) as stream:
            size = os.fstat(stream.fileno()).st_size
            if size != manifest["size"] or hashlib.file_digest(stream, "sha256").hexdigest() != sha256:
                raise ConflictError("本地产物 SHA256 或大小不匹配。")
            stream.seek(0)
            md5 = hashlib.file_digest(stream, "md5").hexdigest()
            self._active()
            with client_scope(self.client) as client:
                session = _Session(self.settings, client, self._active)
                remote = session.find(folder, identity, sha256)
                reserved_id = None
                props = {"package_id": identity, "sha256": sha256}
                if remote is None:
                    reserved_id = self._reserve(session, folder, props)
                    try:
                        remote = self._upload(session, stream, manifest, folder, reserved_id)
                    except ConnectorError as exc:
                        if exc.status != 409:
                            raise
                        remote = _get_file(session, reserved_id)
                remote_id = _verified(session, remote, size, md5, folder, props, reserved_id)
            # Construct a stable Drive URL from the verified ID; session URLs are secret.
            result = {
                "folder_id": folder,
                "package_id": identity,
                "file_id": remote_id,
                "name": path.name,
                "web_view_link": f"https://drive.google.com/open?id={remote_id}",
                "md5_checksum": md5,
                "size": size,
                "uploaded_at": utc_now(),
                "sha256": sha256,
            }
            self._active()
            with self.commit_guard():
                try:
                    old = read_json(receipt)
                except FileNotFoundError:
                    old = None
                if old and all(old.get(k) == v for k, v in result.items() if k != "uploaded_at"):
                    return {**result, "uploaded_at": old["uploaded_at"]}
                atomic_write_json(receipt, result)
            return result

    def _reserve(self, session, folder, properties):
        binding = {"folder_id": folder, **properties}
        key = digest_json(binding)
        root = self.settings.data_dir / "uploads" / ".intents"
        path = root / (key + ".json")

        def existing():
            try:
                data = read_json(path)
            except FileNotFoundError:
                return None
            if data.get("binding") != binding or not safe_identifier(data.get("file_id")):
                raise ConflictError("既有上传意图格式无效。")
            return data["file_id"]

        if reserved := existing():
            return reserved
        self._active()
        result = json_object(
            session.call(
                "GET", _FILES + "/generateIds", params={"count": 1, "space": "drive", "type": "files"}
            )
        )
        ids = result.get("ids")
        if not isinstance(ids, list) or len(ids) != 1 or not safe_identifier(ids[0]):
            raise ConnectorError("Drive 未返回可用的预留文件 ID。")
        # Another worker can allocate concurrently. Only the first durable ID is used.
        self._active()
        with file_lock(root / ".locks" / key), self.commit_guard():
            if reserved := existing():
                return reserved
            atomic_write_json(path, {"binding": binding, "file_id": ids[0]})
        return ids[0]

    def _upload(self, session, stream, manifest, folder, reserved_id):
        identity, sha256 = manifest["id"], manifest["sha256"]
        size = manifest["size"]
        mime = "application/epub+zip" if manifest["filename"].endswith(".epub") else "text/plain"
        meta = {
            "id": reserved_id,
            "name": manifest["filename"],
            "parents": [folder],
            "appProperties": {"package_id": identity, "sha256": sha256},
        }
        self._active()
        init = session.call(
            "POST",
            _UPLOAD,
            params={"uploadType": "resumable", "fields": _FIELDS, "supportsAllDrives": "true"},
            json=meta,
            headers={"X-Upload-Content-Type": mime, "X-Upload-Content-Length": str(size)},
        )
        location = trusted_url(init.headers.get("Location"), hosts=_SESSION_HOSTS)
        offset = 0
        for attempt in range(3):
            self._active()
            stream.seek(offset)
            headers = {"Content-Type": mime, "Content-Length": str(size - offset)}
            if offset:
                headers["Content-Range"] = f"bytes {offset}-{size - 1}/{size}"
            try:
                return json_object(
                    session.call("PUT", location, content=stream, headers=headers, attempts=1, timeout=120)
                )
            except ConnectorError as exc:
                if exc.status != 308 and not exc.transient:
                    raise
                remote = session.find(folder, identity, sha256)
                if remote is not None:
                    return remote
                if attempt == 2:
                    raise ConnectorError("Drive 上传结果仍未确认，请重试核验。") from None
            # Probe the original session before resending bytes on an ambiguous PUT.
            self._active()
            probe = session.call(
                "PUT",
                location,
                headers={"Content-Length": "0", "Content-Range": f"bytes */{size}"},
                attempts=1,
                accepted=(308,),
            )
            if probe.status_code != 308:
                return json_object(probe)
            acknowledged = probe.headers.get("Range")
            match = re.fullmatch(r"bytes=0-(\d+)", acknowledged or "")
            if acknowledged is not None and (not match or int(match[1]) >= size):
                raise ConnectorError("Drive 续传位置无效。")
            offset = int(match[1]) + 1 if match else 0


def list_uploads(data_dir):
    root = Path(data_dir) / "uploads"
    receipts = [read_json(path) for path in root.glob("*.json") if re.fullmatch("[0-9a-f]{64}", path.stem)]
    return sorted(receipts, key=lambda r: r["uploaded_at"], reverse=True)
