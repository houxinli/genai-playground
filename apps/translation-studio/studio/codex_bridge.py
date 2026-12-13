"""经本机 SSH 运行的专用领取与发布入口，不开放 HTTP 执行端点。"""
from __future__ import annotations

import json
import secrets
import sys
import time
from pathlib import Path

from .config import Settings
from .errors import ConflictError, StudioError, ValidationError
from .jobs import JobQueue
from .library import Library
from .provenance import derive_provenance
from .qa import check_translation
from .storage import atomic_write_json, digest_json, read_json, require_id, utc_now

LEASE = 180
LEGACY_PROMPT = "26acb61f8de08896f44c27d2f525a20b6fc88babc3be17e37e5be9173773a867"
ERRORS = {
    "login": "请在 Mac 上重新登录 Codex 后重试。",
    "alignment": "段落数量、顺序或内容校验未通过，原译文未改动。",
    "keys": "译文段落标识不完整或不匹配。",
    "json": "Codex 返回的数据格式不完整。",
    "duplicate": "Codex 返回了重复的段落标识。",
    "text": "译文为空或含有非法换行或标记。",
    "metadata": "标题或译名表格式不正确。",
    "timeout": "Mac 等待 Codex 返回译文超过 15 分钟。",
    "quota": "Codex 用量暂不可用，请稍后重试。",
    "model": "Codex 未返回完整译文，请检查 Mac 上的 Codex 后重试。",
    "transport": "与本机 Codex 的连接中断，请重试。",
    "invalid": "任务与原文或当前译文不一致，请从作品重新发起。",
    "cancelled": "翻译已停止。",
}


def _failure_message(request: dict, total: int) -> str:
    message = ERRORS.get(request.get("code"), ERRORS["model"])
    batch, start, end = (request.get(k) for k in ("batch", "start", "end"))
    if not (all(type(n) is int for n in (batch, start, end)) and 1 <= batch <= total and 0 <= start <= end < 10**8):
        return message
    index = request.get("index")
    where = str(index + 1) if type(index) is int and start <= index <= end else f"{start + 1}–{end + 1}"
    return f"第 {batch} 批 · 原文第 {where} 段，{message}已保存的批次可在同一任务重试时复用。"


def pairing_status(root: Path) -> dict:
    try:
        seen = read_json(root / "codex-worker.json")["last_seen"]
        return {"codex_paired": True, "codex_online": 0 <= time.time() - seen < LEASE}
    except (FileNotFoundError, StudioError, KeyError, TypeError):
        return {"codex_paired": False, "codex_online": False}


def _bound(library: Library, payload: dict) -> tuple[dict, dict]:
    identity = require_id(payload["bundle_id"])
    bundle = read_json(library.data_dir / "bundles" / (identity + ".json"))
    if digest_json(bundle) != identity or any(
        payload[key] != bundle[key] for key in ("document_id", "revision_id", "base_version_id")
    ):
        raise ValidationError("任务绑定无效。")
    doc = library.get_summary(bundle["document_id"])
    if doc["revision_id"] != bundle["revision_id"] or doc["current_version_id"] != bundle["base_version_id"]:
        raise ConflictError(ERRORS["invalid"])
    return bundle, doc


def _result(library: Library, payload: dict, count: int) -> dict:
    doc = library.get_summary(payload["document_id"])
    return {"document_id": doc["id"], "revision_id": doc["revision_id"], "version_id": doc["current_version_id"],
            "translated": count, "executor": "codex"}


def _claim(queue: JobQueue, library: Library) -> dict | None:
    token = secrets.token_hex(32)
    owner = digest_json(token)
    job = queue.claim(owner, LEASE, codex=True)
    if not job:
        return None
    payload = job["payload"]
    try:
        # 崩溃若恰好发生在文件落盘后、队列提交前，凭工作台运行标记收尾，无须再次翻译。
        doc = library.get_summary(payload["document_id"])
        current = doc["current_version_id"]
        if current and current != payload["base_version_id"] and doc["revision_id"] == payload["revision_id"]:
            version = library.get_version(doc["id"], current, with_provenance=False)
            producer = version["producer"]
            if (isinstance(producer, dict) and not version.get("manual")
                    and producer.get("run_id") == job["id"] and producer.get("executor") == "codex"
                    and version["parent_version_id"] == payload["base_version_id"]):
                count = len(payload.get("segment_indices") or version["translations"])
                queue.finish(job["id"], owner, _result(library, payload, count))
                return None
        bundle, doc = _bound(library, payload)
        indices = payload.get("segment_indices") or list(range(len(bundle["segments"])))
        queue.progress(job["id"], owner, 0, len(indices), "Mac 已领取，正在用 Codex 翻译。")
        return {"job_id": job["id"], "owner": token, "bundle_id": payload["bundle_id"],
                "title": doc["title"], "indices": indices, "segments": bundle["segments"],
                "glossary": bundle["glossary"]}
    except (StudioError, OSError, ValueError, KeyError):
        queue.fail(job["id"], owner, ERRORS["invalid"])
        return None


def _publish(queue: JobQueue, library: Library, job: dict, owner: str, request: dict) -> dict:
    payload = job["payload"]
    bundle, doc = _bound(library, payload)
    indices = payload.get("segment_indices") or list(range(len(bundle["segments"])))
    rows = request["rows"]
    if (request["bundle_id"] != payload["bundle_id"] or not isinstance(rows, list)
            or len(rows) != len(indices)):
        raise ValidationError(ERRORS["alignment"])
    base = bundle["base_version_id"]
    partial = "segment_indices" in payload
    previous = library.get_version(doc["id"], base) if partial else None
    translations = previous["translations"].copy() if partial else [None] * len(indices)
    for index, row in zip(indices, rows, strict=True):
        segment = bundle["segments"][index]
        if (type(row["index"]) is not int or row["index"] != index or row["source"] != segment["source"]
                or not isinstance(row["text"], str)):
            raise ValidationError(ERRORS["alignment"])
        for flag in check_translation(segment["source"], row["text"]):
            if flag["severity"] == "error" or flag["code"] == "refusal":
                queue.fail(job["id"], owner, f"发布校验未通过，原文第 {index + 1} 段。{flag['message']}")
                return {"ok": False, "error": "quality", "index": index}
        translations[index] = row["text"]
    model = request["model"]
    if model is not None and (not isinstance(model, str) or not model.isprintable() or not 0 < len(model) <= 160):
        raise ValidationError("模型标识无效。")
    title = None if partial else request.get("title_zh") or None
    prompt_hash = require_id(request["prompt_sha256"])
    pipeline = "translate-skill" if request.get("skill_sha256") else "codex-exec"
    version = require_id(request["skill_sha256"]) if pipeline == "translate-skill" else request.get("pipeline_version", "v1")
    legacy_count = request.get("legacy_count", 0)
    if (type(legacy_count) is not int or not 0 <= legacy_count <= len(indices)
            or (legacy_count and version != "v2") or (pipeline == "codex-exec" and version not in {"v1", "v2"})):
        raise ValidationError(ERRORS["invalid"])
    now = utc_now()
    origin = {"kind": "harness", "executor": "codex", "model": model, "execution_id": job["id"],
              "bundle_id": payload["bundle_id"], "source_revision": bundle["revision_id"],
              "prompt_sha256": prompt_hash, "glossary_sha256": digest_json(bundle["glossary"]),
              "completed_at": now, "pipeline_id": pipeline, "pipeline_version": version,
              "result_sha256": digest_json(rows)}
    provenance = previous.get("provenance") if partial else None
    if legacy_count:
        prior = dict(origin, pipeline_version="v1", prompt_sha256=LEGACY_PROMPT,
                     result_sha256=digest_json(rows[:legacy_count]), resumed=True)
        provenance = derive_provenance(provenance, len(translations), indices[:legacy_count], prior)
    if legacy_count < len(indices):
        origin["result_sha256"] = digest_json(rows[legacy_count:])
        provenance = derive_provenance(provenance, len(translations), indices[legacy_count:], origin)
    mixed = 0 < legacy_count < len(indices)
    provenance.update({
        "origin": "codex", "pipeline_id": pipeline, "pipeline_status": "recorded",
        "pipeline_version": "v1+v2" if mixed else "v1" if legacy_count else version,
        "prompt_sha256": None if mixed else LEGACY_PROMPT if legacy_count else prompt_hash,
        "translation_completed_at": now, "quality_status": "unreviewed",
    })
    if title:
        provenance["metadata_origins"]["metadata.title"] = provenance["segment_origins"][0]
    producer = {"executor": "codex", "model": model, "run_id": job["id"], "pipeline": pipeline}
    if partial:
        producer["segment_indices"] = indices
    saved = library.publish(doc["id"], bundle["revision_id"], translations,
                            expected_version_id=base, producer=producer, glossary_snapshot=bundle["glossary"],
                            provenance=provenance, title_zh=title,
                            commit_guard=lambda: queue.publication(job["id"], owner,
                                                                   lambda: _result(library, payload, len(indices))))
    return {"ok": True, "version_id": saved["id"]}


def dispatch(settings: Settings, request: dict) -> dict:
    queue = JobQueue(settings.data_dir)
    library = Library(settings.data_dir)
    action = request.get("action")
    if action in {"claim", "heartbeat", "pair"}:
        atomic_write_json(settings.data_dir / "codex-worker.json", {"last_seen": time.time()})
    if action == "pair":
        return {"ok": True}
    if action == "unpair":
        (settings.data_dir / "codex-worker.json").unlink(missing_ok=True)
        return {"ok": True}
    if action == "claim":
        return {"ok": True, "task": _claim(queue, library)}
    job_id = require_id(request["job_id"])
    owner = digest_json(require_id(request["owner"]))
    job = queue.get(job_id)
    if (job["payload"].get("executor") != "codex" or job["status"] != "running"
            or job["lease_owner"] != owner or job["lease_until"] <= time.time()):
        return {"ok": False, "error": "lost"}
    try:
        if job["cancel_requested"]:
            queue.fail(job_id, owner, ERRORS["cancelled"])
            return {"ok": False, "error": "cancelled"}
        if action == "heartbeat":
            queue.heartbeat(job_id, owner, LEASE)
        elif action == "progress":
            count = request["completed"]
            if type(count) is not int or count < job["completed"]:
                raise ValidationError("段落进度无效。")
            queue.progress(job_id, owner, count, job["total"], f"已校验 {count} / {job['total']} 段，等待全篇发布。")
        elif action == "finish":
            return _publish(queue, library, job, owner, request)
        elif action == "fail":
            queue.fail(job_id, owner, _failure_message(request, job["total"]))
        else:
            raise ValidationError("操作无效。")
        return {"ok": True}
    except (StudioError, KeyError, TypeError, ValueError, OSError, IndexError) as error:
        try:
            queue.fail(job_id, owner, ERRORS["invalid" if isinstance(error, ConflictError) else "alignment"])
        except StudioError:
            pass
        return {"ok": False, "error": "invalid"}


def main() -> None:
    try:
        request = json.loads(sys.stdin.buffer.read(32 * 1024 * 1024 + 1))
        result = dispatch(Settings.from_env(), request)
    except Exception:
        result = {"ok": False, "error": "invalid"}
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
