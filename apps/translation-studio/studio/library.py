"""Canonical document revisions, translations, and glossary rules."""

import json
import re
from collections import defaultdict
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path

from .config import validate_disjoint_paths
from .errors import ConflictError, NotFoundError, ValidationError
from .qa import check_translation
from .provenance import derive_provenance, provenance_summary, provenance_reference
from .storage import atomic_write_json, canonical_json, digest_json, file_lock, read_json, require_id, utc_now
from .storage import json_batch

_PROVIDERS = {"pixiv", "fanbox", "local"}
_ID = re.compile(r"[0-9a-f]{64}")


def _required_string(value: object, message: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(message)
    return value.strip()


def _glossary_key(entry: dict) -> tuple[str, str | None, str | None, str]:
    return entry["scope"], entry.get("provider"), entry.get("creator_id"), entry["source"]


def _glossary_entry(item: dict) -> dict:
    if not isinstance(item, dict) or item.get("scope") not in ("global", "creator"):
        raise ValidationError("术语作用域无效。")
    scope = item["scope"]
    source = _required_string(item.get("source"), "术语原文不能为空。")
    target = _required_string(item.get("target"), "术语译文不能为空。")
    entry = {"source": source, "target": target, "scope": scope}
    provider = item.get("provider")
    if scope == "global":
        if item.get("creator_id") is not None or provider is not None:
            raise ValidationError("全局术语不能指定作者或来源。")
    else:
        entry["creator_id"] = _required_string(item.get("creator_id"), "作者术语需要作者 ID。")
        if provider is not None:
            if not isinstance(provider, str) or provider not in _PROVIDERS:
                raise ValidationError("作者术语来源无效。")
            entry["provider"] = provider
    if "legacy" in item:
        if not isinstance(item["legacy"], dict):
            raise ValidationError("旧术语来源必须为 JSON 对象。")
        entry["legacy"] = json.loads(canonical_json(item["legacy"]))
    return entry


def _source_revision(source: dict) -> dict:
    if not isinstance(source, dict):
        raise ValidationError("作品资料格式无效。")
    provider = _required_string(source.get("provider"), "缺少作品来源。")
    if provider not in _PROVIDERS:
        raise ValidationError("作品来源无效。")
    identity = {
        "provider": provider,
        "creator_id": _required_string(source.get("creator_id"), "缺少作者 ID。"),
        "source_id": _required_string(source.get("source_id"), "缺少作品 ID。"),
    }
    title = _required_string(source.get("title"), "缺少作品标题。")
    text = source.get("text")
    _required_string(text, "作品原文为空。")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line for line in text.splitlines() if line.strip()]
    metadata = source.get("metadata", {})
    if not isinstance(metadata, dict):
        raise ValidationError("作品元数据必须是 JSON 对象。")
    data = {
        "schema_version": 1,
        "document_id": digest_json(identity),
        **identity,
        "title": title,
        "text": text,
        "metadata": json.loads(canonical_json(metadata)),
    }
    revision_id = digest_json(data)
    segments = [
        {"id": digest_json([revision_id, index, line]), "index": index, "source": line}
        for index, line in enumerate(lines)
    ]
    return {"id": revision_id, **data, "segments": segments}


def _version_core(
    revision: dict,
    translations: list[str],
    producer: str | dict,
    glossary_snapshot: list[dict] | None,
    parent: str | None,
    *,
    manual_segment_index: int | None = None,
    legacy: dict | None = None,
    provenance: dict | None = None,
) -> dict:
    if not isinstance(translations, list) or len(translations) != len(revision["segments"]):
        raise ValidationError("译文段数必须与原文一致。")
    if not (isinstance(producer, str) and producer.strip() or isinstance(producer, dict) and producer):
        raise ValidationError("缺少译文制作来源。")
    if glossary_snapshot is not None and (
        not isinstance(glossary_snapshot, list) or any(not isinstance(rule, dict) for rule in glossary_snapshot)
    ):
        raise ValidationError("术语快照格式无效。")
    if any(not isinstance(text, str) or not text.strip() for text in translations):
        raise ValidationError("译文段落必须为非空文本。")
    qa = [check_translation(segment["source"], text) for segment, text in zip(revision["segments"], translations)]
    if any(flag["severity"] == "error" for flags in qa for flag in flags):
        raise ValidationError("每段译文必须为一行正文。")
    data = {
        "schema_version": 1,
        "document_id": revision["document_id"],
        "revision_id": revision["id"],
        "parent_version_id": parent,
        "translations": [text.rstrip() for text in translations],
        "producer": producer,
        "glossary_snapshot": glossary_snapshot if glossary_snapshot is not None else [],
        "qa": qa,
    }
    if provenance is not None:
        data["provenance"] = provenance_reference(provenance, len(revision["segments"]))
    if manual_segment_index is not None:
        data.update(manual=True, manual_segment_index=manual_segment_index)
    if legacy is not None:
        data["legacy"] = legacy
    return json.loads(canonical_json(data))


class Library:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir).resolve()
        validate_disjoint_paths(self.data_dir, [])
        self._library_dir = self.data_dir / "library"

    def _directory(self, document_id: str, *, existing: bool = False) -> Path:
        directory = self._library_dir / require_id(document_id)
        if existing and not (directory / "document.json").is_file():
            raise NotFoundError("找不到作品。")
        return directory

    @staticmethod
    def _current(directory: Path) -> dict:
        try:
            return read_json(directory / "current.json")
        except FileNotFoundError:
            return {}

    @staticmethod
    def _summary(directory: Path) -> dict:
        try:
            return read_json(directory / "document.json")
        except FileNotFoundError:
            raise NotFoundError("找不到作品。") from None

    @staticmethod
    def _revision(directory: Path, revision_id: str) -> dict:
        try:
            return read_json(directory / "source" / f"{require_id(revision_id)}.json")
        except FileNotFoundError:
            raise NotFoundError("找不到原文版本。") from None

    @staticmethod
    def _select(directory: Path, version: dict, *, write=atomic_write_json) -> None:
        write(directory / "current.json", {
            "version_id": version["id"], "revision_id": version["revision_id"], "updated_at": utc_now(),
        })

    @staticmethod
    def _write_revision(directory: Path, revision: dict, batch) -> None:
        batch.immutable(directory / "source" / f"{revision['id']}.json", revision)

    @staticmethod
    def _set_revision(directory: Path, revision: dict, batch, *, legacy_source_provisional: bool = False) -> dict:
        summary = {key: revision[key] for key in ("provider", "creator_id", "source_id", "title")}
        summary.update(
            id=revision["document_id"], revision_id=revision["id"], segment_count=len(revision["segments"]),
            updated_at=utc_now(), legacy_source_provisional=legacy_source_provisional,
        )
        metadata = revision.get("metadata", {})
        name = metadata.get("creator_name")
        if not name:
            author = metadata.get("author") or metadata.get("creator")
            name = author.get("name") if isinstance(author, dict) else author
        if isinstance(name, str) and name.strip():
            summary["creator_name"] = name
        batch.write(directory / "document.json", summary)
        return summary

    @staticmethod
    def _with_current(summary: dict, current: dict) -> dict:
        version_id = current.get("version_id")
        stale = bool(version_id and current["revision_id"] != summary["revision_id"])
        updated_at = max(summary["updated_at"], current.get("updated_at", ""))
        result = {**summary, "current_version_id": version_id, "stale": stale, "updated_at": updated_at}
        result.pop("legacy_source_provisional", None)
        return result

    def ingest(self, source: dict, *, commit_guard=nullcontext, only_new=False) -> dict:
        """Save the source revision and advance the source pointer under its document lock."""
        revision = _source_revision(source)
        directory = self._directory(revision["document_id"])
        with file_lock(directory / ".lock"), json_batch(commit_guard) as batch:
            try:
                summary = self._summary(directory)
            except NotFoundError:
                summary = None
            if only_new and summary:
                return self._with_current(summary, self._current(directory))
            self._write_revision(directory, revision, batch)
            if not summary or summary["revision_id"] != revision["id"] or summary.get("legacy_source_provisional"):
                summary = self._set_revision(directory, revision, batch)
            return self._with_current(summary, self._current(directory))


    def create_published(self, source: dict, translations: list[str], *, producer: dict,
                         provenance: dict | None = None) -> dict:
        """只创建完整新作品；最后发布目录入口，中断重试不会误跳过半成品。"""
        revision = _source_revision(source)
        core = _version_core(revision, translations, producer, None, None, provenance=provenance)
        values = (provenance or {}).get("legacy", {}).get("metadata_translations")
        core["translated_metadata"] = {"version_id": provenance["legacy"]["version_id"], "values": values} if values else None
        directory = self._directory(revision["document_id"])
        with file_lock(directory / ".lock"), json_batch() as batch:
            try:
                existing = self._summary(directory)
            except NotFoundError:
                pass
            else:
                return {"status": "existing", "document_id": existing["id"]}
            self._write_revision(directory, revision, batch)
            version = self._write_version(directory, core, batch, provenance_blob=provenance)
            self._select(directory, version, write=batch.write)
            self._set_revision(directory, revision, batch)
            return {"status": "created", "document_id": revision["document_id"], "version_id": version["id"]}

    def list_documents(self) -> list[dict]:
        documents = []
        if self._library_dir.is_dir():
            for directory in self._library_dir.iterdir():
                if not _ID.fullmatch(directory.name):
                    continue
                current = self._current(directory)
                try:
                    summary = self._summary(directory)
                except NotFoundError:
                    continue
                documents.append(self._with_current(summary, current))
        return sorted(documents, key=lambda document: (document["updated_at"], document["id"]), reverse=True)

    def get_revision(self, document_id: str, revision_id: str) -> dict:
        source = self._revision(self._directory(document_id, existing=True), revision_id)
        if source["document_id"] != document_id or source["id"] != revision_id:
            raise ValidationError("原文版本身份不符。")
        return source

    def get_summary(self, document_id: str) -> dict:
        directory = self._directory(document_id)
        current = self._current(directory)
        return self._with_current(self._summary(directory), current)

    def get_version(self, document_id: str, version_id: str, *, with_provenance: bool = True) -> dict:
        directory = self._directory(document_id)
        try:
            version = read_json(directory / "versions" / f"{require_id(version_id)}.json")
            reference = version.get("provenance")
            if with_provenance and reference and reference.get("storage") == "sha256-json-v1":
                value = read_json(directory / "provenance" / f"{require_id(reference['sha256'])}.json")
                if digest_json(value) != reference["sha256"]:
                    raise ValidationError("溯源文件内容与版本引用不符。")
                version["provenance"] = value
            return version
        except FileNotFoundError:
            raise NotFoundError("找不到译文版本。") from None

    def translated_metadata(self, version: dict) -> dict | None:
        """Resolve titles and captions from this version or its same-revision history."""
        revision_id = version["revision_id"]
        while version["revision_id"] == revision_id:
            if "translated_metadata" in version:
                return version["translated_metadata"]
            if "legacy" in version:
                values = version["legacy"].get("metadata_translations")
                return {"version_id": version["id"], "values": values} if values else None
            if not version["parent_version_id"]:
                break
            version = self.get_version(version["document_id"], version["parent_version_id"], with_provenance=False)
        return None

    def get_document(self, document_id: str, version_id: str | None = None) -> dict:
        """Return segments from the selected version's own revision or the latest source."""
        directory = self._directory(document_id)
        current = self._current(directory)
        summary = self._with_current(self._summary(directory), current)
        selected = None
        if version_id is not None:
            selected = self.get_version(document_id, version_id, with_provenance=False)
        elif current and not summary["stale"]:
            selected = self.get_version(document_id, current["version_id"], with_provenance=False)
        revision = self._revision(directory, selected["revision_id"] if selected else summary["revision_id"])
        segments = [
            {
                **segment,
                "text": selected["translations"][index] if selected else None,
                "flags": selected["qa"][index] if selected else [],
            }
            for index, segment in enumerate(revision["segments"])
        ]
        versions = [
            {key: version[key] for key in ("id", "created_at", "producer", "revision_id")}
            | ({"manual": True} if version.get("manual") else {})
            | {"provenance_summary": provenance_summary(version.get("provenance"))}
            for path in (directory / "versions").glob("*.json")
            if _ID.fullmatch(path.stem)
            for version in (read_json(path),)
        ]
        return {
            **summary,
            "latest_revision_id": summary["revision_id"],
            "revision_id": revision["id"],
            "title": revision["title"],
            "text": revision["text"],
            "metadata": revision["metadata"],
            "segment_count": len(segments),
            "segments": segments,
            "version_id": selected["id"] if selected else None,
            "versions": sorted(versions, key=lambda version: (version["created_at"], version["id"]), reverse=True),
        }

    def _check_current(self, directory: Path, expected_version_id: str | None) -> None:
        if expected_version_id is not None:
            require_id(expected_version_id)
        if self._current(directory).get("version_id") != expected_version_id:
            raise ConflictError("当前译文版本已改变，请刷新作品。")

    @staticmethod
    def _write_version(directory: Path, core: dict, batch, *, created_at: str | None = None,
                       provenance_blob: dict | None = None) -> dict:
        if provenance_blob is not None:
            reference = core["provenance"]
            if digest_json(provenance_blob) != reference["sha256"]:
                raise ValidationError("溯源摘要与内容不符。")
            batch.immutable(directory / "provenance" / (reference["sha256"] + ".json"), provenance_blob)
        version_id = digest_json(core)
        path = directory / "versions" / f"{version_id}.json"
        try:
            stored = read_json(path)
        except FileNotFoundError:
            stored = None
        version = {"id": version_id, **core, "created_at": created_at or (stored or {}).get("created_at") or utc_now()}
        batch.immutable(path, version)
        return {**version, "provenance": provenance_blob} if provenance_blob is not None else version

    def _publish(
        self, directory: Path, revision: dict, translations: list[str], expected_version_id: str | None,
        producer: str | dict, glossary_snapshot: list[dict] | None, *, manual_segment_index: int | None = None,
        commit_guard=nullcontext, provenance: dict | None = None, title_zh: str | None = None,
    ) -> dict:
        core = _version_core(revision, translations, producer, glossary_snapshot, expected_version_id,
                             manual_segment_index=manual_segment_index, provenance=provenance)
        core["translated_metadata"] = None
        if expected_version_id:
            previous = self.get_version(revision["document_id"], expected_version_id)
            if manual_segment_index is not None:
                provenance = derive_provenance(previous.get("provenance"), len(translations), [manual_segment_index], {
                    "kind": "human", "executor": "manual-edit", "model": None, "completed_at": utc_now(),
                    "parent_version_id": expected_version_id, "segment_index": manual_segment_index,
                    "derived_from": (previous.get("provenance") or {}).get("segment_origins", [[] for _ in translations])[manual_segment_index],
                })
                core["provenance"] = provenance_reference(provenance, len(translations))
            if previous["revision_id"] == revision["id"]:
                core["translated_metadata"] = self.translated_metadata(previous)
            repeated = {**core, "parent_version_id": previous["parent_version_id"]}
            if "translated_metadata" not in previous and repeated["translated_metadata"] is None:
                repeated.pop("translated_metadata")
            if digest_json(repeated) == expected_version_id:
                return previous
        if title_zh is not None:
            if not isinstance(title_zh, str) or not title_zh.strip() or len(title_zh) > 1000 or len(title_zh.splitlines()) != 1:
                raise ValidationError("中文标题格式无效。")
            values = (core["translated_metadata"] or {}).get("values", {})
            core["translated_metadata"] = {"version_id": None, "values": {**values, "metadata.title": title_zh.strip()}}
        with json_batch(commit_guard) as batch:
            version = self._write_version(directory, core, batch, provenance_blob=provenance)
            self._select(directory, version, write=batch.write)
        return version

    def publish(
        self,
        document_id: str,
        revision_id: str,
        translations: list[str],
        *,
        expected_version_id: str | None,
        producer: str | dict,
        glossary_snapshot: list[dict] | None = None,
        commit_guard=nullcontext, provenance: dict | None = None, title_zh: str | None = None,
    ) -> dict:
        """Publish a complete version only if both source and current still match."""
        directory = self._directory(document_id, existing=True)
        require_id(revision_id)
        with file_lock(directory / ".lock"):
            if self._summary(directory)["revision_id"] != revision_id:
                raise ConflictError("原文已改变，请使用最新原文。")
            self._check_current(directory, expected_version_id)
            revision = self._revision(directory, revision_id)
            return self._publish(directory, revision, translations, expected_version_id, producer, glossary_snapshot,
                                 commit_guard=commit_guard, provenance=provenance, title_zh=title_zh)

    def edit(self, document_id: str, index: int, text: str, expected_version_id: str) -> dict:
        """Apply one edit through the same revision, CAS, and QA gates as publish."""
        directory = self._directory(document_id, existing=True)
        require_id(expected_version_id)
        with file_lock(directory / ".lock"):
            summary = self._summary(directory)
            self._check_current(directory, expected_version_id)
            previous = self.get_version(document_id, expected_version_id)
            if previous["revision_id"] != summary["revision_id"]:
                raise ConflictError("原文已改变，请使用最新原文。")
            translations = previous["translations"].copy()
            if type(index) is not int or not 0 <= index < len(translations):
                raise ValidationError("作品段号超出范围。")
            translations[index] = text
            revision = self._revision(directory, summary["revision_id"])
            return self._publish(
                directory, revision, translations, expected_version_id,
                previous["producer"], previous["glossary_snapshot"], manual_segment_index=index,
            )

    def restore(self, document_id: str, version_id: str, expected_version_id: str | None) -> dict:
        """Advance the current pointer to an existing complete version for the latest source."""
        directory = self._directory(document_id, existing=True)
        require_id(version_id)
        with file_lock(directory / ".lock"):
            summary = self._summary(directory)
            self._check_current(directory, expected_version_id)
            selected = self.get_version(document_id, version_id)
            if selected["revision_id"] != summary["revision_id"]:
                raise ConflictError("此译文版本属于旧原文。")
            if version_id != expected_version_id:
                self._select(directory, selected)
            return selected

    def get_glossary(self) -> list[dict]:
        try:
            return read_json(self.data_dir / "glossary.json")
        except FileNotFoundError:
            return []

    def set_glossary(self, entries: list[dict], *, expected_revision_id: str | None = None) -> list[dict]:
        """Replace validated rules after checking the optional revision under the write lock."""
        if not isinstance(entries, list):
            raise ValidationError("术语条目必须是列表。")
        cleaned = [_glossary_entry(entry) for entry in entries]
        if len({_glossary_key(entry) for entry in cleaned}) != len(cleaned):
            raise ValidationError("同一作用域已有此术语。")
        with file_lock(self.data_dir / ".glossary.lock"):
            if expected_revision_id is not None and digest_json(self.get_glossary()) != expected_revision_id:
                raise ConflictError("术语表已更新。请保留当前编辑内容，重新加载并核对最新术语后再保存。")
            atomic_write_json(self.data_dir / "glossary.json", cleaned)
        return cleaned

    def resolve_glossary(self, creator_id: str, provider: str | None = None) -> list[dict]:
        entries = self.get_glossary()
        winners = {entry["source"]: entry for entry in entries if entry["scope"] == "global"}
        creator = [entry for entry in entries if entry.get("creator_id") == creator_id]
        winners.update((entry["source"], entry) for entry in creator if entry.get("provider") is None)
        if provider is not None:
            winners.update((entry["source"], entry) for entry in creator if entry.get("provider") == provider)
        return [winners[source] for source in sorted(winners)]

    def merge_legacy_glossary(
        self,
        entries: list[dict],
        *,
        persist: bool,
        commit_guard: Callable[[], AbstractContextManager[None]] = nullcontext,
    ) -> list[str]:
        """Preview or atomically merge legacy entries, retaining existing rules on conflicts."""
        normalized = [_glossary_entry(entry) for entry in entries]
        incoming = defaultdict(set)
        for entry in normalized:
            incoming[_glossary_key(entry)].add(canonical_json(entry))

        def merge(existing: list[dict]) -> tuple[list[dict], list[str]]:
            rules = {_glossary_key(entry): entry for entry in existing}
            outcomes = []
            for entry in normalized:
                key = _glossary_key(entry)
                previous = rules.get(key)
                if len(incoming[key]) > 1 or (previous and canonical_json(previous) != canonical_json(entry)):
                    outcomes.append("conflicts")
                elif previous:
                    outcomes.append("unchanged")
                else:
                    rules[key] = entry
                    outcomes.append("added")
            return list(rules.values()), outcomes

        if persist:
            with file_lock(self.data_dir / ".glossary.lock"):
                rules, outcomes = merge(self.get_glossary())
                if "added" in outcomes:
                    atomic_write_json(self.data_dir / "glossary.json", rules, commit_guard=commit_guard)
        else:
            _, outcomes = merge(self.get_glossary())
        return outcomes

    def import_legacy_history(
        self,
        sources: dict[str, dict],
        versions: list[dict],
        *,
        latest_revision_id: str,
        current_version_id: str | None,
        commit_guard: Callable[[], AbstractContextManager[None]] = nullcontext,
    ) -> dict:
        """Write a validated legacy document and preserve an already selected Studio version."""
        revisions = {key: _source_revision(source) for key, source in sources.items()}
        latest = revisions[latest_revision_id]
        document_id = latest["document_id"]
        directory = self._directory(document_id)
        imported_ids: dict[str, str] = {}
        prepared = []
        for entry in versions:
            revision = revisions[entry["revision_id"]]
            parent = entry["parent_version_id"]
            core = _version_core(
                revision, entry["translations"], "legacy", None, imported_ids[parent] if parent else None,
                legacy=entry["legacy"],
            )
            imported_ids[entry["legacy"]["version_id"]] = digest_json(core)
            prepared.append((core, entry["created_at"]))
        selected = imported_ids.get(current_version_id) if current_version_id else None
        legacy_revision_ids = {revision["id"] for revision in revisions.values()}

        with file_lock(directory / ".lock"), json_batch(commit_guard) as batch:
            for revision in revisions.values():
                self._write_revision(directory, revision, batch)
            selected_version = None
            for core, created_at in prepared:
                version = self._write_version(directory, core, batch, created_at=created_at)
                if version["id"] == selected:
                    selected_version = version
            current = self._current(directory).get("version_id")
            try:
                summary = self._summary(directory)
            except NotFoundError:
                summary = self._set_revision(directory, latest, batch, legacy_source_provisional=not selected)
            published_stale = False
            if selected_version is not None and not current:
                # Older manifests lack the marker. An exact match identifies a known legacy source revision.
                provisional = summary.get("legacy_source_provisional", summary["revision_id"] in legacy_revision_ids)
                if provisional:
                    summary = self._set_revision(directory, latest, batch)
                self._select(directory, selected_version, write=batch.write)
                published_stale = selected_version["revision_id"] != summary["revision_id"]
            preserved_current = bool(selected and current and current != selected)
            return {
                "preserved_current": preserved_current,
                "published_stale": published_stale,
                "legacy_conflict": bool(
                    preserved_current and self.get_version(document_id, current).get("legacy")
                ),
            }
