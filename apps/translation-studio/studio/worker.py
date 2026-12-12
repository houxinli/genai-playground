"""One leased job per invocation, with heartbeat independent of blocking HTTP."""

import secrets
import threading
from contextlib import contextmanager

from .downloads import DownloadClient
from .drive import DriveClient
from .errors import ConflictError, StudioError
from .job_inputs import validate_payload
from .jobs import JobQueue
from .library import Library
from .migration import LegacyImporter
from .packaging import PackageService
from .translation import TranslationService


class Worker:
    lease_seconds = 60

    def __init__(self, settings, library=None, queue=None, client=None):
        self.settings = settings
        self.library = library if library is not None else Library(settings.data_dir)
        self.queue = queue if queue is not None else JobQueue(settings.data_dir)
        self.client = client

    def run_once(self):
        owner = secrets.token_hex(16)
        job = self.queue.claim(owner, self.lease_seconds)
        if not job:
            return False
        job_id = job["id"]
        stop, lost = threading.Event(), threading.Event()

        def renew():
            while not stop.wait(self.lease_seconds / 3):
                try:
                    self.queue.heartbeat(job_id, owner, self.lease_seconds)
                except StudioError:
                    lost.set()
                    return

        def cancelled():
            return lost.is_set() or self.queue.is_cancelled(job_id, owner)

        @contextmanager
        def guard():
            if lost.is_set():
                raise ConflictError("工作者租约已失效。")
            with self.queue.commit_guard(job_id, owner):
                yield

        def progress(done, total, message):
            self.queue.progress(job_id, owner, done, total, message)

        heartbeat = threading.Thread(target=renew, daemon=True, name="studio-heartbeat")
        heartbeat.start()
        try:
            result = self._execute(job, guard, progress, cancelled)
            self.queue.finish(job_id, owner, result)
        except Exception as exc:  # noqa: BLE001 — isolate failures at the worker boundary
            # Only domain errors carry safe messages. HTTP response bodies, URLs,
            # filesystem paths and unexpected exception text stay out of the queue.
            error = str(exc) if isinstance(exc, StudioError) else "任务处理失败，请检查工作台配置或数据。"
            for name in (
                "access_token",
                "llm_api_key",
                "pixiv_refresh_token",
                "fanbox_session_id",
                "google_client_secret",
                "google_access_token",
                "google_refresh_token",
            ):
                secret = getattr(self.settings, name)
                if secret:
                    error = error.replace(secret, "[已隐藏]")
            try:
                self.queue.fail(job_id, owner, error)
            except ConflictError:
                pass  # A successor owns the job and its final state.
        finally:
            stop.set()
            heartbeat.join()
        return True

    def _execute(self, job, guard, progress, cancelled):
        kind, payload = job["kind"], job["payload"]
        root, job_id = self.settings.data_dir, job["id"]
        if kind == "import":
            validate_payload(kind, payload)
            importer = LegacyImporter(self.library, self.settings.import_roots, commit_guard=guard)
            report = importer.run(**payload, progress=progress, cancelled=cancelled)
            result = {k: report[k] for k in ("id", "files", "documents", "versions", "skipped")}
            return result | {"error_count": len(report["errors"])}
        if kind == "translate":
            svc = TranslationService(self.settings, self.library, self.client, commit_guard=guard)
            args = {k: v for k, v in payload.items() if k != "executor"}
            version = svc.translate(
                **args,
                checkpoint_path=root / "runs" / job_id / "checkpoint.json",
                progress=progress,
                cancelled=cancelled,
            )
            producer = version["producer"]
            return {
                "document_id": version["document_id"],
                "revision_id": version["revision_id"],
                "version_id": version["id"],
                "usage": producer["usage"],
                "cost": producer["cost"],
            }
        if kind == "download":
            client = DownloadClient(self.settings, self.client, cancelled=cancelled)
            saved = 0
            for source in client.fetch(**payload):
                self.library.ingest(source, commit_guard=guard)
                saved += 1
                progress(saved + len(client.failures), payload.get("limit", 20), "已保存下载的作品。")
            total = saved + len(client.failures)
            progress(total, total, "作品列表处理完成。")
            if not saved and client.failures:
                first = client.failures[0]
                raise StudioError(f"未下载作品。{first['source_id']}：{first['reason']}")
            return {"documents": saved, "skipped": len(client.failures), "failures": client.failures}
        packages = PackageService(self.library, root, commit_guard=guard)
        if kind == "package":
            return packages.build(**payload, package_id=job_id)
        if kind == "upload":
            package_id = payload["package_id"]
            manifest = packages.get_package(package_id)
            path = packages.package_path(package_id)
            drive = DriveClient(self.settings, self.client, commit_guard=guard, cancelled=cancelled)
            return drive.upload(path, manifest, receipt_path=root / "uploads" / (job_id + ".json"))
        raise StudioError("任务类型无效。")
