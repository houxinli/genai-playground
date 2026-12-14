"""Authenticated HTTP entry point for Studio's library and worker queue."""

from collections import Counter
from contextlib import asynccontextmanager
import logging
from functools import partial
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, FastAPI, Query, Request, Security
from fastapi.concurrency import contextmanager_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.security import HTTPBearer
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import iterate_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .api_boundary import APIBoundary
from .api_models import (AgentResult, GlossaryInput, ImportSelection, JobInput, SegmentEdit,
                         SourceInput, TxtUpload, VersionRestore)
from .config import Settings
from .codex_bridge import pairing_status
from .drive import list_uploads
from .errors import ConflictError, NotFoundError, StudioError, ValidationError
from .job_inputs import validate_payload
from .jobs import JobQueue
from .library import Library
from .catalog import Catalog
from .reading_store import ReadingStore
from .reader_api import register_reader
from .shell_cache import register_shell
from .readings import ReadingService
from .migration import LegacyImporter, parse_txt_source
from .package_files import open_binary
from .packaging import PackageService
from .storage import digest_json
from .translation import export_bundle, import_result

_WEB = Path(__file__).with_name("web")
Offset = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=200)]
_TRANSLATION_BINDING = ("revision_id", "base_version_id", "model", "bundle_id")
_CLIENT_ERRORS = {NotFoundError: 404, ConflictError: 409, ValidationError: 422}


def _page(items: list, offset: int, limit: int) -> dict:
    return {"items": items[offset:offset + limit], "total": len(items)}


def _public_job(job: dict) -> dict:
    return {k: v for k, v in job.items() if k not in {"lease_owner", "lease_until"}}


def _config(settings: Settings) -> dict:
    refresh_drive = settings.google_client_id and settings.google_client_secret and settings.google_refresh_token
    return {
        **pairing_status(settings.data_dir),
        "llm_configured": bool(settings.llm_api_key and settings.llm_model and settings.llm_base_url),
        "drive_configured": bool(settings.drive_folder_id and (settings.google_access_token or refresh_drive)),
        "pixiv_configured": bool(settings.pixiv_refresh_token),
        "fanbox_configured": bool(settings.fanbox_session_id),
        "model": settings.llm_model,
    }


class PackageDownload(StreamingResponse):
    def __init__(self, path: Path, manifest: dict):
        self.path = path
        media_type = {"epub":"application/epub+zip", "zip":"application/zip"}.get(manifest["format"], "text/plain")
        super().__init__(iter(()), media_type=media_type, headers={
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(manifest["filename"], safe=""),
            "Content-Length": str(manifest["size"]),
        })

    async def __call__(self, scope, receive, send):
        async with contextmanager_in_threadpool(open_binary(self.path)) as stream:
            self.body_iterator = iterate_in_threadpool(iter(partial(stream.read, 128 * 1024), b""))
            await super().__call__(scope, receive, send)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Bind one Studio data root to the API without starting a worker."""
    settings = settings or Settings.from_env()
    settings.require_access_token()
    library = Library(settings.data_dir)
    catalog = Catalog(library)
    store = ReadingStore(library)
    readings = ReadingService()
    queue = JobQueue(settings.data_dir)
    legacy = LegacyImporter(library, settings.import_roots)
    packages = PackageService(library, settings.data_dir)
    @asynccontextmanager
    async def lifespan(_app):
        # 健康检查通过前先加载一次，避免首位读者承担整个书架的文件读取。
        try:
            catalog.list_documents()
        except (StudioError, OSError, ValueError, KeyError, TypeError):
            logging.getLogger(__name__).warning("Shelf warm-up skipped. Request will retry.")
        yield

    app = FastAPI(
        lifespan=lifespan, title="Translation Studio", docs_url=None, redoc_url=None, openapi_url="/api/v1/openapi.json",
    )
    if settings.trusted_hosts:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.trusted_hosts)
    app.add_middleware(APIBoundary, token=settings.access_token)
    router = APIRouter(prefix="/api/v1", dependencies=[Security(HTTPBearer(auto_error=False))])

    register_shell(app, _WEB)
    register_reader(router, catalog, store)

    @app.exception_handler(StudioError)
    async def studio_error(_request: Request, error: StudioError) -> JSONResponse:
        status = next((code for kind, code in _CLIENT_ERRORS.items() if isinstance(error, kind)), 500)
        return JSONResponse({"detail": str(error)}, status_code=status)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, _error: RequestValidationError) -> JSONResponse:
        return JSONResponse({"detail": "请求数据无效，请检查必填字段及格式。"}, status_code=422)

    def replay(kind: str, payload: dict, key: str | None) -> dict | None:
        previous = queue.find_idempotent(key) if key else None
        if previous is None:
            return None
        original = previous["payload"]
        if kind == "translate":
            original = {name: value for name, value in original.items()
                        if name not in _TRANSLATION_BINDING or name in payload}
        if kind != previous["kind"] or payload != original:
            raise ConflictError("同一幂等键的任务参数已改变。")
        return previous

    def enqueue(kind: str, payload: dict, idempotency_key: str | None = None) -> dict:
        validate_payload(kind, payload)
        if kind == "translate" and payload.get("executor") == "codex" and "segment_indices" in payload:
            payload = payload | {"segment_indices": sorted(payload["segment_indices"])}
        if "bundle_id" in payload:
            raise ValidationError("任务包由服务端签发。")
        previous = replay(kind, payload, idempotency_key)
        if previous is not None:
            return previous
        try:
            return queue.enqueue(kind, validated_payload(kind, payload), idempotency_key)
        except (ConflictError, NotFoundError):
            # Another request can claim the key while this one reads its document binding.
            previous = replay(kind, payload, idempotency_key)
            if previous is not None:
                return previous
            raise

    def check_executor(payload: dict) -> None:
        availability = _config(settings)
        if payload.get("executor") == "codex":
            if not availability["codex_paired"]:
                raise ValidationError("尚未连接 Mac 上的 Codex，可先导出 Agent 任务包。")
        elif not availability["llm_configured"]:
            raise ValidationError("API 模型或密钥尚未配置，请改选 Codex 或手动 Agent。")

    def validated_payload(kind: str, payload: dict) -> dict:
        if kind == "translate":
            document = library.get_summary(payload["document_id"])
            frozen = {
                "revision_id": document["revision_id"], "base_version_id": document["current_version_id"],
                "model": settings.llm_model,
            }
            if payload.get("model", settings.llm_model) != settings.llm_model:
                raise ValidationError("请选择服务端配置的模型。")
            if any(key in payload and payload[key] != frozen[key] for key in ("revision_id", "base_version_id")):
                raise ConflictError("原文或当前译文已改变，请刷新作品。")
            indices = payload.get("segment_indices")
            if indices is not None:
                if max(indices) >= document["segment_count"]:
                    raise ValidationError("段落编号超出范围。")
                if document["stale"] or document["current_version_id"] is None:
                    raise ConflictError("定向重译需要当前原文的完整译文。")
            check_executor(payload)
            if payload.get("executor") == "codex":
                frozen.pop("model")
                bundle = export_bundle(library, document["id"])
                if any(bundle[key] != value for key, value in frozen.items()):
                    raise ConflictError("原文或译文已改变，请刷新作品。")
                frozen["bundle_id"] = bundle["bundle_id"]
            payload = payload | frozen
        elif kind == "package":
            for document_id in payload["document_ids"]:
                document = library.get_summary(document_id)
                if document["stale"] or document["current_version_id"] is None:
                    raise ConflictError("打包需要每篇作品的当前原文都有完整译文。")
        elif kind == "upload":
            packages.get_package(payload["package_id"])
        elif kind == "import":
            legacy.validate_selection(payload["root_id"])
        return payload

    def detail(
        document_id: str, version_id: str | None, offset: int, limit: int, qa_only: bool, version_offset: int,
        resume: bool = False,
    ) -> dict:
        from .editions import attach_guide
        doc = library.get_document(document_id, version_id)
        attach_guide(library, doc)
        doc.pop("text")
        translated = library.translated_metadata(library.get_version(document_id, doc["version_id"], with_provenance=False)) if doc["version_id"] else None
        doc["title_zh"] = ((translated or {}).get("values") or {}).get("metadata.title") or doc["metadata"].get("title_zh", "")
        matching = [segment for segment in doc["segments"] if segment["flags"]] if qa_only else doc["segments"]
        doc["segments_total"] = len(matching)
        doc["reading"] = store.get(doc)
        if resume and not qa_only:
            start = ((doc["reading"]["index"] or 0) // 60) * 60
            offset, limit = max(0, start - 1), 62
        doc["segments"] = matching[offset:offset + limit]
        store.bookmarks(doc)
        doc["selected_version"] = next(
            (version for version in doc["versions"] if version["id"] == doc["version_id"]), None,
        )
        doc["versions_total"] = len(doc["versions"])
        doc["versions"] = doc["versions"][version_offset:version_offset + 25]
        return doc

    @app.get("/integration.json", include_in_schema=False)
    def integration() -> dict:
        return {"auth_mode": "token"}

    @app.get("/health")
    def health() -> dict:
        return {"ok": True}

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(_WEB / "index.html", media_type="text/html")

    @router.get("/config")
    def config() -> dict:
        return _config(settings)

    @router.get("/dashboard")
    def dashboard() -> dict:
        documents = catalog.list_documents()
        jobs = [_public_job(job) for job in queue.list_jobs(10)]
        return {
            "documents": len(documents),
            "translated": sum(bool(doc["current_version_id"]) and not doc["stale"] for doc in documents),
            "document_states": dict(Counter(
                "stale" if doc["stale"] else "translated" if doc["current_version_id"] else "untranslated"
                for doc in documents
            )),
            "continue_reading": catalog.continue_reading(documents, store.all()),
            "recent_documents": documents[:6],
            "recent_jobs": jobs,
        }

    @router.get("/documents")
    def documents(offset: Offset = 0, limit: Limit = 100) -> dict:
        return _page(catalog.list_documents(), offset, limit)

    @router.post("/documents", status_code=201)
    def create_document(source: SourceInput) -> dict:
        return library.ingest(source.model_dump())

    @router.get("/documents/{document_id}")
    def document(
        document_id: str, offset: Offset = 0, limit: Limit = 40, qa_only: bool = False,
        version_offset: Offset = 0, resume: bool = False,
    ) -> dict:
        return detail(document_id, None, offset, limit, qa_only, version_offset, resume)

    @router.get("/documents/{document_id}/readings")
    def document_readings(document_id: str, revision_id: str, offset: Offset = 0,
                          limit: Annotated[int, Query(ge=1, le=60)] = 60, with_words: bool = False) -> dict:
        from .lexicon import add_tap_words
        source = library.get_revision(document_id, revision_id)
        page = readings.page(source, offset, limit)
        return add_tap_words(settings.data_dir, source, page, catalog.common_kanji) if with_words else page

    @router.get("/documents/{document_id}/versions/{version_id}")
    def document_version(
        document_id: str, version_id: str, offset: Offset = 0, limit: Limit = 40,
        qa_only: bool = False, version_offset: Offset = 0,
    ) -> dict:
        return detail(document_id, version_id, offset, limit, qa_only, version_offset)

    @router.get("/documents/{document_id}/versions/{version_id}/provenance")
    def version_provenance(document_id: str, version_id: str) -> dict:
        version = library.get_version(document_id, version_id)
        return {key: version.get(key) for key in ("id", "document_id", "revision_id", "parent_version_id", "created_at", "producer", "provenance", "manual", "manual_segment_index")}

    @router.patch("/documents/{document_id}/segments/{index}")
    def edit_segment(document_id: str, index: int, edit: SegmentEdit) -> dict:
        return library.edit(document_id, index, **edit.model_dump())

    @router.post("/documents/{document_id}/restore")
    def restore_version(document_id: str, restore: VersionRestore) -> dict:
        return library.restore(document_id, **restore.model_dump())

    @router.get("/documents/{document_id}/bundle")
    def bundle(document_id: str) -> dict:
        return export_bundle(library, document_id)

    @router.post("/documents/{document_id}/result")
    def result(document_id: str, agent_result: AgentResult) -> dict:
        if agent_result.document_id != document_id:
            raise ValidationError("Agent 结果的作品 ID 与当前作品不匹配。")
        library.get_summary(document_id)
        return import_result(library, agent_result.model_dump())

    def glossary_snapshot(items: list[dict]) -> dict:
        return {"items": items, "revision_id": digest_json(items)}

    @router.get("/glossary")
    def glossary() -> dict:
        return glossary_snapshot(library.get_glossary())

    @router.put("/glossary")
    def set_glossary(glossary: GlossaryInput) -> dict:
        items = [entry.model_dump(exclude_none=True) for entry in glossary.items]
        return glossary_snapshot(library.set_glossary(items, expected_revision_id=glossary.expected_revision_id))

    def linked_job(entry: dict, titles: dict) -> dict:
        item = _public_job(entry)
        if item["kind"] == "translate":
            identity = item["payload"]["document_id"]
            if identity not in titles:
                try:
                    titles[identity] = library.get_summary(identity)["title"]
                except NotFoundError:
                    titles[identity] = None
            item["document_title"] = titles[identity]
        return item

    @router.get("/jobs")
    def jobs(limit: Limit = 100, cursor: str | None = None) -> dict:
        page = queue.job_page(limit, cursor)
        titles = {}
        page["items"] = [linked_job(entry, titles) for entry in page["items"]]
        page["last_read"] = store.latest()
        return page

    @router.post("/jobs", status_code=202)
    def create_job(job: JobInput) -> dict:
        return _public_job(enqueue(job.kind, job.payload, job.idempotency_key))

    @router.get("/jobs/{job_id}")
    def job(job_id: str) -> dict:
        return linked_job(queue.get(job_id), {})

    @router.get("/jobs/{job_id}/events")
    def job_events(job_id: str, offset: Offset = 0, limit: Limit = 100) -> dict:
        events = queue.events(job_id)
        start = max(0, len(events) - offset - limit)
        end = max(0, len(events) - offset)
        return {"items": events[start:end], "total": len(events)}

    @router.post("/jobs/{job_id}/cancel")
    def cancel_job(job_id: str) -> dict:
        return _public_job(queue.cancel(job_id))

    @router.post("/jobs/{job_id}/retry")
    def retry_job(job_id: str) -> dict:
        entry = queue.get(job_id)
        if entry["kind"] == "translate":
            payload = entry["payload"]
            check_executor(payload)
            if payload.get("executor", "api") == "api" and payload.get("model") != settings.llm_model:
                raise ConflictError("API 模型配置已变化，请重新选择翻译方式。")
        return _public_job(queue.retry(job_id))

    @router.get("/import-roots")
    def import_roots() -> dict:
        return {"items": legacy.list_roots()}

    @router.post("/imports/parse-txt")
    def preview_txt(upload: TxtUpload) -> dict:
        return parse_txt_source(upload.text, upload.filename)

    @router.post("/imports/preview")
    def preview_import(selection: ImportSelection) -> dict:
        payload = selection.model_dump()
        validate_payload("import", payload)
        return legacy.preview(**payload)

    @router.post("/imports", status_code=202)
    def create_import(selection: ImportSelection) -> dict:
        return enqueue("import", selection.model_dump())

    @router.get("/imports")
    def imports(offset: Offset = 0, limit: Limit = 20) -> dict:
        reports = legacy.list_reports()
        page = _page(reports, offset, limit)
        page["items"] = [
            {**{key: value for key, value in report.items() if key not in ("errors", "warnings", "assets")},
             "error_count": len(report["errors"]), "warning_count": len(report["warnings"]),
             "asset_count": len(report["assets"])}
            for report in page["items"]
        ]
        return page

    @router.get("/imports/{report_id}")
    def import_report(report_id: str) -> dict:
        return legacy.get_report(report_id)

    @router.get("/packages")
    def list_packages(offset: Offset = 0, limit: Limit = 50) -> dict:
        page = _page(packages.list_packages(), offset, limit)
        for item in page["items"]:
            item["documents"] = [{k:v for k,v in doc.items() if k != "provenance"} for doc in item["documents"]]
        return page

    @router.get("/packages/{package_id}/manifest")
    def package_manifest(package_id: str) -> dict:
        return packages.get_package(package_id)

    @router.get("/packages/{package_id}/provenance")
    def package_provenance(package_id: str) -> StreamingResponse:
        manifest = packages.get_package(package_id)
        path = packages.provenance_path(package_id)
        return PackageDownload(path, {"format": "zip", "filename": package_id + ".provenance.zip", "size": manifest["provenance_size"]})

    @router.get("/packages/{package_id}/download")
    def download_package(package_id: str) -> StreamingResponse:
        manifest = packages.get_package(package_id)
        return PackageDownload(packages.package_path(package_id), manifest)

    @router.get("/uploads")
    def uploads(offset: Offset = 0, limit: Limit = 50) -> dict:
        return _page(list_uploads(settings.data_dir), offset, limit)

    app.include_router(router)
    app.mount("/assets", StaticFiles(directory=_WEB), name="studio-assets")
    return app
