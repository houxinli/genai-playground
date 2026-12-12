"""Render TXT and EPUB3 from immutable, selected document versions."""

import hashlib
import io
import os
import re
import secrets
from contextlib import nullcontext
from pathlib import Path
from xml.etree import ElementTree
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from .config import validate_disjoint_paths
from .errors import ConflictError, NotFoundError, ValidationError
from .job_inputs import validate_payload
from .package_files import open_binary, stage_file, stage_package, stage_stream
from .storage import canonical_json, file_lock, read_json, require_id, utc_now

_CONTAINER = (
    '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">'
    '<rootfiles><rootfile full-path="EPUB/book.opf" media-type="application/oebps-package+xml"/>'
    "</rootfiles></container>"
)
_MIME = b"application/epub+zip"


def _xhtml(title, body):
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="zh">'
        f"<head><title>{escape(title)}</title></head><body>{body}</body></html>"
    )


def _epub(identity, title, chapters, created_at):
    stream = io.BytesIO()
    files = {"META-INF/container.xml": _CONTAINER}
    nav, items, spine = [], [], []
    for index, (heading, lines) in enumerate(chapters, start=1):
        name = f"chapter-{index}.xhtml"
        nav.append(f'<li><a href="{name}">{escape(heading)}</a></li>')
        items.append(f'<item id="c{index}" href="{name}" media-type="application/xhtml+xml"/>')
        spine.append(f'<itemref idref="c{index}"/>')
        body = f"<h1>{escape(heading)}</h1>" + "".join(f"<p>{escape(line)}</p>" for line in lines)
        files["EPUB/" + name] = _xhtml(heading, body)
    files["EPUB/nav.xhtml"] = _xhtml(
        title, '<nav epub:type="toc"><h1>目录</h1><ol>' + "".join(nav) + "</ol></nav>"
    )
    files["EPUB/book.opf"] = (
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f'<dc:identifier id="uid">urn:sha256:{identity}</dc:identifier><dc:title>{escape(title)}</dc:title>'
        f'<dc:language>zh</dc:language><meta property="dcterms:modified">{created_at[:19]}Z</meta></metadata>'
        '<manifest><item id="nav" href="nav.xhtml" properties="nav" media-type="application/xhtml+xml"/>'
        + "".join(items)
        + "</manifest><spine>"
        + "".join(spine)
        + "</spine></package>"
    )
    with ZipFile(stream, "w", ZIP_DEFLATED) as archive:
        archive.writestr("mimetype", _MIME, ZIP_STORED)
        for name, xml in files.items():
            try:
                ElementTree.fromstring(xml)
            except ElementTree.ParseError:
                raise ValidationError("章节中含有无效的 XML 字符。") from None
            archive.writestr(name, xml)
    stream.seek(0)
    with ZipFile(stream) as archive:
        if archive.testzip() is not None:
            raise ValidationError("EPUB 文件校验失败。")
    return stream.getvalue()


def _filename(title, variant, fmt):
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "_", title).strip(" .") or "选集"
    clean = clean.encode("utf-8")[:190].decode("utf-8", errors="ignore")
    return f"{clean}（{'中文' if variant == 'zh' else '日中对照'}）.{fmt}"


class PackageService:
    def __init__(self, library, data_dir, *, commit_guard=nullcontext):
        self.library = library
        self.root = Path(data_dir).absolute() / "packages"
        validate_disjoint_paths(self.root.parent, [])
        self.commit_guard = commit_guard

    def get_package(self, package_id):
        try:
            manifest = read_json(self.root / require_id(package_id) / "manifest.json")
        except FileNotFoundError:
            raise NotFoundError("找不到打包产物。") from None
        if (
            manifest["id"] != package_id
            or manifest["format"] not in ("txt", "epub")
            or manifest["filename"] != _filename(manifest["title"], manifest["variant"], manifest["format"])
        ):
            raise ValidationError("产物清单格式无效。")
        return manifest

    def list_packages(self):
        manifests = [
            self.get_package(p.name) for p in self.root.glob("*") if re.fullmatch("[0-9a-f]{64}", p.name)
        ]
        return sorted(manifests, key=lambda m: m["created_at"], reverse=True)

    def package_path(self, package_id):
        m = self.get_package(package_id)
        path = self.root / package_id / m["filename"]
        with open_binary(path):
            pass
        return path


    def provenance_path(self, package_id):
        manifest = self.get_package(package_id)
        if manifest.get("provenance_filename") != "provenance.zip":
            raise NotFoundError("旧产物未提供独立溯源包。")
        path = self.root / require_id(package_id) / "provenance.zip"
        with open_binary(path) as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != manifest["provenance_sha256"]:
                raise ConflictError("溯源包校验失败。")
        return path

    def _write_provenance_archive(self, stage, manifest):
        with stage_stream(stage, "provenance.zip") as stream:
            with ZipFile(stream, "w", ZIP_DEFLATED) as archive:
                archive.writestr("manifest.json", canonical_json(manifest))
                included = set()
                for document in manifest["documents"]:
                    reference = document.get("provenance")
                    if not reference or reference.get("storage") != "sha256-json-v1":
                        continue
                    checksum = require_id(reference["sha256"])
                    if checksum in included:
                        continue
                    path = self.library.data_dir / "library" / require_id(document["id"]) / "provenance" / (checksum + ".json")
                    with open_binary(path) as source:
                        raw = source.read()
                    if not raw.endswith(b"\n") or hashlib.sha256(raw[:-1]).hexdigest() != checksum:
                        raise ConflictError("来源证据与版本指纹不符。")
                    archive.writestr("provenance-" + checksum + ".json", raw)
                    included.add(checksum)
            size = stream.tell()
            stream.seek(0)
            return {"provenance_filename": "provenance.zip", "provenance_size": size,
                    "provenance_sha256": hashlib.file_digest(stream, "sha256").hexdigest()}

    def _existing(self, identity, request):
        try:
            m = self.get_package(identity)
        except NotFoundError:
            return None
        params = {k: m[k] for k in ("variant", "format", "title")}
        params["document_ids"] = [d["id"] for d in m["documents"]]
        if params != request:
            raise ConflictError("同一产物 ID 的打包参数不同。")
        with open_binary(self.root / identity / m["filename"]) as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != m["sha256"]:
                raise ConflictError("既有产物校验失败。")
        return m

    def build(self, document_ids, variant, format, title, *, package_id=None):
        params = {"document_ids": document_ids, "variant": variant, "format": format, "title": title}
        validate_payload("package", params)
        identity = secrets.token_hex(32) if package_id is None else require_id(package_id)
        with file_lock(self.root / ".locks" / identity):
            existing = self._existing(identity, params)
            if existing is not None:
                return existing
            chapters, snapshots = [], []
            for did in document_ids:
                doc = self.library.get_document(did)
                if doc["stale"] or not doc["version_id"] or any(not s["text"] for s in doc["segments"]):
                    raise ConflictError("打包需要每篇当前原文的完整译文。")
                version = self.library.get_version(did, doc["version_id"], with_provenance=False)
                metadata = self.library.translated_metadata(version)
                heading = (metadata["values"].get("metadata.title") if metadata else None) or doc["metadata"].get("title_zh") or doc["title"]
                lines = []
                for segment in doc["segments"]:
                    if variant == "bilingual":
                        lines.append(segment["source"])
                    lines.append(segment["text"])
                chapters.append((heading, lines))
                snapshots.append(
                    {"id": did, "revision_id": doc["revision_id"], "version_id": doc["version_id"],
                     "producer": version["producer"], "provenance": version.get("provenance")}
                )
            now = utc_now()
            filename = _filename(title, variant, format)
            book_title = title + ("（中文）" if variant == "zh" else "（日中对照）")
            if format == "epub":
                content = _epub(identity, book_title, chapters, now)
            else:
                sections = [book_title] + ["\n\n".join([heading, *lines]) for heading, lines in chapters]
                content = ("\n\n".join(sections) + "\n").encode("utf-8")
            m = {
                "id": identity,
                "title": title,
                "variant": variant,
                "format": format,
                "filename": filename,
                "sha256": hashlib.sha256(content).hexdigest(),
                "size": len(content),
                "documents": snapshots,
                "created_at": now,
            }
            with stage_package(self.root, identity) as (stage, publish):
                stage_file(stage, filename, content)
                m.update(self._write_provenance_archive(stage, m))
                stage_file(stage, "manifest.json", canonical_json(m))
                os.fsync(stage)
                with self.commit_guard():
                    publish()
            return m
