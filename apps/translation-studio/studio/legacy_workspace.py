"""Decode the legacy workspace artifact format without importing its runtime."""

import hashlib
import json
import re
import unicodedata
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import PurePosixPath

from .errors import ValidationError
from .qa import check_translation
from .storage import digest_json

_SHARD_NAME = re.compile(r"[A-Za-z0-9_-]+")
_ANNOTATION_REASONS = {"annotate_priority_pass", "no_passing_annotation"}
_KINDS = {
    "document-revision": "revision_id",
    "candidate": "candidate_id",
    "document-version": "version_id",
    "evaluation": "evaluation_id",
}


def identify_shard(path: PurePosixPath) -> tuple[tuple[str, str, str], PurePosixPath, str] | None:
    if len(path.parts) < 4:
        return None
    store = path.parents[3]
    kind, provider, creator, _ = path.parts[-4:]
    if (store.parts and store.name != "store") or provider not in ("pixiv", "fanbox"):
        return None
    if not _SHARD_NAME.fullmatch(creator) or not _SHARD_NAME.fullmatch(path.stem):
        return None
    if (kind in _KINDS and path.suffix == ".jsonl") or (kind in {"refs", "refs-annotate"} and path.suffix == ".json"):
        return (provider, creator, path.stem), store, kind
    return None


def _require(condition: object, message: str) -> None:
    if not condition:
        raise ValidationError(message)


def _unique_fields(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    _require(len(result) == len(pairs), "JSON 含有重复字段。")
    return result


def _decode(line: str) -> dict:
    value = json.loads(line, object_pairs_hook=_unique_fields)
    _require(isinstance(value, dict), "旧工件必须为 JSON 对象。")
    return value


def _revision_source(record: dict, identity: tuple[str, str, str]) -> dict:
    _require(record["schema_version"] == 1, "不支持的旧原文版本格式。")
    source = record["source"]
    _require(tuple(source[key] for key in ("provider", "creator_id", "source_id")) == identity,
             "原文身份与文件路径不一致。")
    _require(isinstance(source["url"], str) and source["url"], "缺少旧原文来源。")
    metadata = record["metadata"]
    _require(isinstance(metadata, dict), "旧原文元数据格式无效。")
    body = []
    kinds = set()
    revision_id = record["revision_id"]
    for index, segment in enumerate(record["segments"]):
        text = segment["source_text"]
        _require(isinstance(text, str) and text.strip(), "原文段落为空。")
        source_hash = hashlib.sha256(text.strip().encode("utf-8")).hexdigest()
        _require(
            segment["source_hash"] == source_hash
            and segment["segment_id"] == f"{revision_id}:{index:06d}:{source_hash[:8]}"
            and type(segment["ordinal"]) is int and segment["ordinal"] == index,
            "原文段序或哈希校验失败。",
        )
        kind = segment["kind"]
        if kind == "body":
            _require(len(text.splitlines()) == 1, "旧原文正文段落包含多行。")
            body.append(text)
        else:
            _require(kind.startswith("metadata.") and kind not in kinds and metadata.get(kind[9:]) == text,
                     "原文元数据段落与原文不符。")
            kinds.add(kind)
    _require(body, "旧原文缺少正文。")
    digest = digest_json({
        "adapter_version": "source-adapter-v1", "segmentation_version": "nonempty-lines-v1",
        "document_id": record["document_id"], "source": source, "metadata": metadata, "body": body,
    })
    _require(revision_id == f"rev_{digest}", "原文 ID 与内容不符。")
    title = metadata.get("title")
    return {
        "provider": identity[0], "creator_id": identity[1], "source_id": identity[2],
        "title": title if isinstance(title, str) and title.strip() else identity[2], "text": "\n".join(body),
        "metadata": {**metadata, "source_url": source["url"], "legacy_revision_id": revision_id},
    }


def _candidate(record: dict, revision_segments: dict[str, dict]) -> dict:
    _require(record["schema_version"] == 3 and record["normalization_version"] == 1, "不支持的旧候选格式。")
    text = record["text"]
    _require(isinstance(text, str) and text == unicodedata.normalize("NFC", text).rstrip(),
             "旧候选译文格式无效。")
    segment = revision_segments[record["revision_id"]][record["segment_id"]]
    _require(record["source_hash"] == segment["source_hash"], "候选译文原文哈希不符。")
    digest = digest_json({
        "identity_version": "candidate-identity-v3",
        **{key: record[key] for key in ("revision_id", "segment_id", "source_hash", "normalization_version")},
        "normalized_text": text,
    })
    _require(record["candidate_id"] == f"cand_{digest}", "候选译文 ID 与内容不符。")
    return record


def _selection(candidate_id: str, revision_id: str, segment_id: str, candidates: dict[str, dict]) -> dict:
    candidate = candidates.get(candidate_id)
    _require(candidate and candidate["revision_id"] == revision_id and candidate["segment_id"] == segment_id,
             "版本引用的候选译文缺失或原文段落不符。")
    return candidate


def _timestamp(value: str) -> str:
    moment = datetime.fromisoformat(value)
    _require(moment.tzinfo is not None, "旧版本缺少时区。")
    return moment.astimezone(timezone.utc).isoformat()


def _version(record: dict, revisions: dict[str, dict], candidates: dict[str, dict], evaluations: dict[str, dict]) -> dict:
    revision_id = record["revision_id"]
    version_id = record["version_id"]
    content = {key: value for key, value in record.items() if key != "version_id"}
    _require(record["schema_version"] == 2 and version_id == f"version_{digest_json(content)[:40]}",
             "旧译文版本格式或 ID 无效。")
    _require(record["status"] in ("draft", "reviewed", "published"), "旧译文版本状态无效。")
    parent = record["parent_version_id"]
    _require(parent is None or (isinstance(parent, str) and re.fullmatch(r"version_[0-9a-f]{40}", parent)),
             "旧译文父版本 ID 无效。")
    _require(isinstance(record["decision"], dict), "旧版本生成决策无效。")
    segments = revisions[revision_id]
    selections, decisions = record["selections"], record["selection_decisions"]
    _require(isinstance(selections, dict) and isinstance(decisions, dict)
             and set(selections) == decisions.keys() == segments.keys(),
             "旧版本原文段落与候选选择不一致。")
    translations = []
    metadata_translations = {}
    for segment_id, segment in segments.items():
        text = _selection(selections[segment_id], revision_id, segment_id, candidates)["text"]
        decision = decisions[segment_id]
        incumbent = decision["incumbent_candidate_id"]
        if incumbent is not None:
            _selection(incumbent, revision_id, segment_id, candidates)
        evidence = decision["evaluation_ids"]
        _require(isinstance(evidence, list), "候选评价引用格式无效。")
        for evaluation_id in evidence:
            if evaluation_id not in evaluations:
                raise ValidationError("版本引用的候选评价缺失。")
            _selection(evaluations[evaluation_id]["candidate_id"], revision_id, segment_id, candidates)
        _require(text.strip(), "旧版本包含空译文。")
        kind = segment["kind"]
        if kind == "body":
            _require(not any(flag["severity"] == "error" for flag in check_translation(segment["source_text"], text)),
                     "旧版本正文段落结构无效。")
            translations.append(text)
        else:
            metadata_translations[kind] = text
    return {
        "revision_id": revision_id, "parent_version_id": record["parent_version_id"],
        "translations": translations, "created_at": _timestamp(record["created_at"]),
        "legacy": {
            "version_id": version_id, "document_id": record["document_id"], "revision_id": revision_id,
            "parent_version_id": record["parent_version_id"], "status": record["status"],
            "knowledge_snapshot_id": record["knowledge_snapshot_id"], "decision": record["decision"],
            "selections": selections, "selection_decisions": decisions, "metadata_translations": metadata_translations,
        },
    }


def _evaluation(record: dict) -> dict:
    fields = {key: value for key, value in record.items() if key != "evaluation_id"}
    _require(record["evaluation_id"] == f"eval_{digest_json(fields)[:16]}", "旧候选评价 ID 无效。")
    return record


@dataclass
class WorkspaceHistory:
    sources: dict[str, dict]
    versions: dict[str, dict]
    current: str | None
    invalid_ref: bool


def order_versions(versions: dict[str, dict]) -> list[dict]:
    """Keep only versions whose full parent chain exists, in dependency order."""
    children = defaultdict(list)
    for version_id, version in versions.items():
        children[version["parent_version_id"]].append(version_id)
    ready = deque(sorted(children[None]))
    ordered = []
    while ready:
        version_id = ready.popleft()
        ordered.append(versions[version_id])
        ready.extend(sorted(children[version_id]))
    return ordered


def _ancestry(records: dict[str, dict], seeds: list[str | None], blocked: set[str]) -> set[str]:
    seen = set()
    for version_id in seeds:
        while isinstance(version_id, str) and version_id in records and version_id not in seen and version_id not in blocked:
            seen.add(version_id)
            version_id = records[version_id].get("parent_version_id")
    return seen


def _annotation_versions(records: dict[str, dict], annotated: str | None, translated: str | None) -> set[str]:
    explicit = []
    for version_id, version in records.items():
        decisions = version.get("selection_decisions")
        if isinstance(decisions, dict) and any(
            decision.get("reason_code") in _ANNOTATION_REASONS for decision in decisions.values()
            if isinstance(decision, dict) and isinstance(decision.get("reason_code"), str)
        ):
            explicit.append(version_id)
    translation_chain = _ancestry(records, [translated], set())
    return _ancestry(records, [annotated, *explicit], translation_chain) | set(explicit)


def read_workspace(
    identity: tuple[str, str, str],
    paths: dict[str, PurePosixPath],
    read: Callable[[PurePosixPath], str],
    error: Callable[[PurePosixPath, str], None],
    warning: Callable[[PurePosixPath, str], None],
) -> WorkspaceHistory:
    """Validate one workspace's shards and resolve its explicit current reference."""
    doc_id = ":".join(identity)
    schemas = {"document-revision": 1, "candidate": 3, "document-version": 2, "evaluation": 1}
    artifacts: dict[str, dict[str, dict]] = {}
    for kind, id_key in _KINDS.items():
        records: dict[str, dict] = {}
        seen: dict[str, dict] = {}
        rejected: set[str] = set()
        if kind in paths:
            path = paths[kind]
            try:
                content = read(path)
            except ValidationError as exc:
                error(path, str(exc))
                artifacts[kind] = records
                continue
            for line in content.split("\n"):
                if not line.strip():
                    continue
                try:
                    record = _decode(line)
                    obj_id = record[id_key]
                    _require(isinstance(obj_id, str), "旧工件 ID 格式无效。")
                    if obj_id in seen and digest_json(seen[obj_id]) != digest_json(record):
                        rejected.add(obj_id)
                        raise ValidationError("同一旧工件 ID 对应不同内容。")
                    seen[obj_id] = record
                    _require((kind == "evaluation" or record["document_id"] == doc_id)
                             and record["schema_version"] == schemas[kind], "旧工件身份或版本与分片不符。")
                    records[obj_id] = record
                except ValidationError as exc:
                    error(path, str(exc))
                except (KeyError, TypeError, ValueError, RecursionError):
                    error(path, "旧工件 JSON 或字段格式无效。")
        artifacts[kind] = {key: value for key, value in records.items() if key not in rejected}

    sources: dict[str, dict] = {}
    revision_segments: dict[str, dict] = {}
    candidates: dict[str, dict] = {}
    evaluations: dict[str, dict] = {}
    versions: dict[str, dict] = {}

    def add_records(kind: str, destination: dict, convert: Callable[[dict], object]) -> None:
        for obj_id, record in artifacts[kind].items():
            try:
                destination[obj_id] = convert(record)
            except ValidationError as exc:
                error(paths[kind], str(exc))
            except (KeyError, TypeError, ValueError, AttributeError, RecursionError, OverflowError):
                error(paths[kind], "旧工件字段或引用无效。")

    add_records("document-revision", sources, lambda record: _revision_source(record, identity))
    for key in sources:
        revision_segments[key] = {s["segment_id"]: s for s in artifacts["document-revision"][key]["segments"]}
    add_records("candidate", candidates, lambda record: _candidate(record, revision_segments))
    add_records("evaluation", evaluations, _evaluation)

    def read_reference(kind: str) -> dict:
        path = paths[kind]
        try:
            reference = _decode(read(path))
            _require(reference["document_id"] == doc_id and isinstance(reference["version_id"], str),
                     "旧当前引用与作品身份不符。")
            return reference
        except ValidationError as exc:
            error(path, str(exc))
        except (KeyError, TypeError, ValueError, RecursionError):
            error(path, "旧当前引用格式无效。")
        return {}

    reference = read_reference("refs") if "refs" in paths else {}
    annotated = {}
    if "refs-annotate" in paths:
        annotated = read_reference("refs-annotate")
        warning(paths["refs-annotate"], "旧陪读引用已记录，未导入为译文版本。")

    records = artifacts["document-version"]
    skipped = _annotation_versions(records, annotated.get("version_id"), reference.get("version_id"))
    if skipped:
        warning(paths["document-version"], f"已保留 {len(skipped)} 个旧陪读版本，未导入为译文。")
        artifacts["document-version"] = {key: value for key, value in records.items() if key not in skipped}
    add_records("document-version", versions, lambda record: _version(record, revision_segments, candidates, evaluations))

    ordered = order_versions(versions)
    if len(ordered) != len(versions):
        error(paths["document-version"], "旧版本的父版本缺失或循环引用。")
    versions = {version["legacy"]["version_id"]: version for version in ordered}

    current = None
    invalid_ref = "refs" in paths and not reference
    if reference:
        selected = reference["version_id"]
        parent = reference.get("parent_version_id")
        if selected not in versions:
            error(paths["refs"], "当前引用所选版本缺失或不完整。")
            invalid_ref = True
        elif parent is not None and (not isinstance(parent, str) or parent not in versions):
            error(paths["refs"], "当前引用的前一版本缺失。")
            invalid_ref = True
        else:
            current = selected
    return WorkspaceHistory(sources, versions, current, invalid_ref)

_ENTITY_LEVELS = {"global", "provider", "creator", "series", "document"}
_CREATOR_SCOPE = re.compile(r"(?:(pixiv|fanbox|local):)?([A-Za-z0-9_-]+)")


def is_entity_shard(path: PurePosixPath) -> bool:
    return (
        len(path.parts) >= 2
        and path.suffix == ".jsonl"
        and path.parts[-2] in _ENTITY_LEVELS
        and (len(path.parts) == 2 or path.parts[-3] == "entities")
    )


def _entity_entry(record: dict, path: PurePosixPath) -> tuple[dict | None, str | None]:
    scope = record["scope"]
    level, key = scope["level"], scope["key"]
    source, target = record["source"], record["target"]
    _require(record["schema_version"] == 1 and set(scope) == {"level", "key"} and level == path.parts[-2],
             "旧术语作用域或格式与分片不符。")
    _require((level == "global" and key is None) or (level != "global" and isinstance(key, str) and key.strip()),
             "旧术语作用域键无效。")
    if key is None:
        shard_name = "_global"
    else:
        prefix = "".join(character if character.isalnum() or character in "-_" else "_" for character in key)[:48]
        key_hash = hashlib.sha256(key.encode("utf-8")).hexdigest()[:8]
        shard_name = f"{prefix}__{key_hash}"
    _require(path.stem == shard_name, "旧术语作用域键与分片不符。")
    _require(
        isinstance(source, str) and source.strip() and isinstance(target, str) and target.strip()
        and record["status"] in ("locked", "approved", "candidate")
        and record["authority"] in ("manual", "approved", "automatic")
        and record["type"] in ("person", "org", "place", "term"),
        "旧术语字段格式无效。",
    )
    entity_id = digest_json({"scope": scope, "source": source})[:24]
    _require(record["entity_id"] == f"entity_{entity_id}", "旧术语 ID 与原文和作用域不符。")
    provenance = {name: record[name] for name in ("entity_id", "scope", "status", "authority", "type", "updated_at")}
    _timestamp(provenance["updated_at"])
    for field in ("aliases", "readings", "forbidden"):
        values = record.get(field, [])
        _require(isinstance(values, list) and all(isinstance(value, str) and value.strip() for value in values),
                 "旧术语来源字段格式无效。")
        provenance[field] = values
    if record["status"] == "candidate":
        return None, "候选术语未批准，保留在原分片中。"
    if level not in {"creator", "global"}:
        return None, f"旧术语作用域 {level} 未自动导入。"
    entry = {"source": source, "target": target, "scope": level, "legacy": provenance}
    if level == "creator":
        match = _CREATOR_SCOPE.fullmatch(key)
        if not match:
            return None, "旧作者术语的身份无法匹配工作台来源。"
        provider, creator = match.groups()
        entry["creator_id"] = creator
        if provider:
            entry["provider"] = provider
    return entry, None


def read_entities(
    path: PurePosixPath,
    content: str,
    error: Callable[[PurePosixPath, str], None],
    warning: Callable[[PurePosixPath, str], None],
) -> tuple[list[dict], int]:
    """Convert approved or locked entity records while reporting excluded records."""
    entries, skipped = [], 0
    for line in content.split("\n"):
        if not line.strip():
            continue
        try:
            entry, reason = _entity_entry(_decode(line), path)
            if reason:
                warning(path, reason)
            if entry:
                entries.append(entry)
                continue
        except ValidationError as exc:
            error(path, str(exc))
        except (KeyError, TypeError, ValueError, RecursionError, OverflowError):
            error(path, "旧术语 JSON 或字段格式无效。")
        skipped += 1
    return entries, skipped
