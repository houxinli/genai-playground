"""Preview and import legacy assets without changing the configured source roots."""

import hashlib
import os
import re
from collections import defaultdict
from collections.abc import Callable
from contextlib import AbstractContextManager, contextmanager, nullcontext
from datetime import date, datetime
from pathlib import Path, PurePosixPath
from uuid import uuid4

import yaml

from .config import validate_disjoint_paths
from .errors import NotFoundError, ValidationError
from .legacy_paths import inventory, open_root, read_legacy_file, relative_selection
from .legacy_workspace import identify_shard, is_entity_shard, order_versions, read_entities, read_workspace
from .library import Library
from .storage import atomic_write_json, digest_json, read_json, utc_now

Progress = Callable[[int, int, str], None]
Cancelled = Callable[[], bool]
CommitGuard = Callable[[], AbstractContextManager[None]]

_CREDENTIAL = re.compile(
    r"(^|[\s._-])(credentials?|secrets?|tokens?|cookies?|passwords?|oauth|sessions?|apikeys?|api[_-]keys?)([\s._-]|$)",
    re.IGNORECASE,
)
_DERIVED = re.compile(r"(?:^|[._-])(bilingual|fixed|study|annotat(?:e|ion)|zh)(?:$|[._-])", re.IGNORECASE)
_EXTERNAL_ID = re.compile(r"[A-Za-z0-9_-]+")
_LEGACY_DOC = re.compile(r"(pixiv|fanbox|local):([A-Za-z0-9_-]+):([A-Za-z0-9_-]+)")
_REPORT_ID = re.compile(r"[0-9a-f]{32}")


def _metadata_as_json(value: dict) -> dict:
    remaining = 50_000

    def convert(item: object, depth: int) -> object:
        nonlocal remaining
        remaining -= 1
        if depth > 50 or remaining < 0:
            raise ValidationError("YAML 元数据嵌套或展开过大。")
        if isinstance(item, (datetime, date)):
            return item.isoformat()
        if isinstance(item, list):
            return [convert(child, depth + 1) for child in item]
        if isinstance(item, dict) and all(isinstance(key, str) for key in item):
            return {key: convert(child, depth + 1) for key, child in item.items()}
        if item is None or type(item) in (str, float, int, bool):
            return item
        raise ValidationError("YAML 元数据必须可转换为 JSON。")

    metadata = convert(value, 0)
    digest_json(metadata)
    return metadata


class _FrontmatterLoader(yaml.SafeLoader):
    def compose_node(self, parent, index):
        if self.check_event(yaml.events.AliasEvent):
            raise ValidationError("YAML 文件头不支持别名。")
        return super().compose_node(parent, index)


def _parse_txt(content: str) -> tuple[dict, str]:
    content = content.replace("\r\n", "\n").replace("\r", "\n")
    lines = content.splitlines(keepends=True)
    metadata = {}
    if lines and lines[0].strip() == "---":
        end = next((index for index, line in enumerate(lines[1:], 1) if line.strip() == "---"), None)
        if end is None:
            raise ValidationError("YAML 文件头缺少结束标记。")
        try:
            value = yaml.load("".join(lines[1:end]), Loader=_FrontmatterLoader)
        except (yaml.YAMLError, RecursionError, ValueError, OverflowError):
            raise ValidationError("无法安全解析 YAML 文件头。") from None
        if value is not None and not isinstance(value, dict):
            raise ValidationError("YAML 文件头必须是键值对象。")
        metadata = _metadata_as_json(value or {})
        content = "".join(lines[end + 1:])
    if not content.strip():
        raise ValidationError("TXT 原文为空。")
    return metadata, content


def _external(value: object) -> str | None:
    if type(value) in (int, str):
        candidate = str(value).strip()
        if _EXTERNAL_ID.fullmatch(candidate) and candidate.lower() not in {"none", "null", "false", "true"}:
            return candidate
    return None


def _nested_id(metadata: dict, key: str) -> str | None:
    value = metadata.get(key)
    return _external(value.get("id")) if isinstance(value, dict) else None


def parse_txt_source(content: str, filename: str, *, local_id: str = "") -> dict:
    """Decode a downloader TXT or produce editable fields for a plain TXT."""
    metadata, text = _parse_txt(content)
    title = metadata.get("title")
    if not isinstance(title, str) or not title.strip():
        title = PurePosixPath(filename).stem[:500]
    canonical = _LEGACY_DOC.fullmatch(str(metadata.get("document_id", "")))
    novel = _external(metadata.get("novel_id"))
    author = _external(metadata.get("user_id")) or _nested_id(metadata, "author")
    post = _external(metadata.get("post_id")) or _external(metadata.get("id"))
    creator = _external(metadata.get("creatorId")) or _nested_id(metadata, "creator")
    if canonical:
        provider, creator_id, source_id = canonical.groups()
    elif novel and author:
        provider, creator_id, source_id = "pixiv", author, novel
    elif post and creator:
        provider, creator_id, source_id = "fanbox", creator, post
    else:
        provider, creator_id = "local", "local"
        source_id = local_id
    return {
        "provider": provider, "creator_id": creator_id, "source_id": source_id,
        "title": title, "metadata": metadata, "text": text,
    }


def _unconverted_asset(path: PurePosixPath) -> bool:
    stem = path.name.removesuffix(path.suffix)
    return path.suffix.lower() in {".tsv", ".jsonl"} or "rendered" in path.parts[:-1] or any(
        _DERIVED.search(part) for part in (*path.parts[:-1], stem)
    ) or (path.suffix.lower() == ".json" and any(part in {"jobs", "job"} for part in path.parts[:-1]))


class _Report:
    def __init__(self, root_id: str, path: PurePosixPath, files: int):
        self.data = {
            "root_id": root_id, "relative_path": path.as_posix() if path.parts else "",
            "files": files, "documents": 0, "versions": 0, "skipped": 0,
            "errors": [], "warnings": [], "assets": [],
            "glossary": {"added": 0, "unchanged": 0, "conflicts": 0, "skipped": 0},
        }
        self._issues: set[tuple[str, str, str]] = set()
        self._assets: set[PurePosixPath] = set()

    def add(self, kind: str, path: PurePosixPath, message: str) -> None:
        key = kind, path.as_posix(), message
        if key not in self._issues:
            self._issues.add(key)
            self.data[kind].append({"path": key[1], "message": message})

    def error(self, path: PurePosixPath, message: str) -> None:
        self.add("errors", path, message)

    def warning(self, path: PurePosixPath, message: str) -> None:
        self.add("warnings", path, message)

    def asset(self, path: PurePosixPath, content: bytes) -> None:
        if path not in self._assets:
            self._assets.add(path)
            self.data["assets"].append({"path": path.as_posix(), "sha256": hashlib.sha256(content).hexdigest()})


class LegacyImporter:
    def __init__(self, library: Library, roots: list[Path], *, commit_guard: CommitGuard | None = None):
        self.library = library
        self.roots = [Path(root).absolute() for root in roots]
        validate_disjoint_paths(library.data_dir, self.roots)
        self._commit_guard = commit_guard or nullcontext
        self._reports_dir = library.data_dir / "imports"

    @staticmethod
    def _binding(index: str, root: Path, descriptor: int) -> str:
        identity = os.fstat(descriptor)
        digest = digest_json([str(root.resolve()), identity.st_dev, identity.st_ino])
        return f"{index}-{digest}"

    def list_roots(self) -> list[dict]:
        items = []
        for index, root in enumerate(self.roots):
            label = f"导入目录 {index + 1}"
            try:
                with open_root(root) as descriptor:
                    bound = self._binding(str(index), root, descriptor)
            except ValidationError:
                items.append({"id": None, "label": label + "（不可读取）"})
            else:
                items.append({"id": bound, "label": label})
        return items

    @contextmanager
    def _open_selection(self, root_id: str):
        if not isinstance(root_id, str):
            raise ValidationError("导入根目录 ID 格式无效。")
        index, separator, _ = root_id.partition("-")
        if not re.fullmatch(r"[0-9]{1,10}", index) or int(index) >= len(self.roots):
            raise ValidationError("导入根目录不存在。")
        root = self.roots[int(index)]
        validate_disjoint_paths(self.library.data_dir, [root])
        with open_root(root) as descriptor:
            if separator and self._binding(index, root, descriptor) != root_id:
                raise ValidationError("导入目录配置已改变，请重新选择并预检。")
            yield root, descriptor

    def validate_selection(self, root_id: str) -> None:
        with self._open_selection(root_id):
            pass

    def preview(self, root_id: str, relative_path: str = "") -> dict:
        """Examine a selected import scope without changing the Studio library."""
        return self._process(root_id, relative_path, persist=False)

    def run(
        self, root_id: str, relative_path: str = "", *, progress: Progress | None = None,
        cancelled: Cancelled | None = None,
    ) -> dict:
        """Import a document at a time and save its report in the Studio data root."""
        return self._process(root_id, relative_path, persist=True, progress=progress, cancelled=cancelled)

    def get_report(self, report_id: str) -> dict:
        if _REPORT_ID.fullmatch(report_id) is None:
            raise ValidationError("导入报告 ID 格式无效。")
        try:
            return read_json(self._reports_dir / f"{report_id}.json")
        except FileNotFoundError:
            raise NotFoundError("找不到导入报告。") from None

    def list_reports(self) -> list[dict]:
        return sorted(
            (read_json(path) for path in self._reports_dir.glob("*.json") if _REPORT_ID.fullmatch(path.stem)),
            key=lambda report: (report["created_at"], report["id"]),
            reverse=True,
        )

    def _import_workspace_document(
        self, identity: tuple[str, str, str], stores: dict[PurePosixPath, dict[str, PurePosixPath]],
        read: Callable[[PurePosixPath], str], report: _Report, persist: bool, cancelled: Cancelled,
    ) -> bool:
        sources, versions, refs = {}, {}, defaultdict(list)
        invalid_ref = False
        for paths in stores.values():
            if cancelled():
                return False
            history = read_workspace(identity, paths, read, report.error, report.warning)
            sources.update(history.sources)
            versions.update(history.versions)
            if history.current:
                refs[history.current].append(paths["refs"])
            invalid_ref |= history.invalid_ref
        first_path = next(path for paths in stores.values() for path in paths.values())
        if not sources:
            if any(set(paths) != {"refs-annotate"} for paths in stores.values()):
                report.error(first_path, "没有可导入的旧原文版本。")
            return False
        if len(refs) > 1:
            for paths in refs.values():
                for ref in paths:
                    report.error(ref, "重复工作区的当前版本冲突。")
        current = next(iter(refs)) if len(refs) == 1 and not invalid_ref else None
        if current:
            latest = versions[current]["revision_id"]
        elif versions:
            latest = max(versions.values(), key=lambda version: version["created_at"])["revision_id"]
        else:
            latest = min(sources)
        if not refs and not invalid_ref:
            report.warning(first_path, "旧工作区没有当前引用，历史版本未自动选中。")
        if cancelled():
            return False
        if persist:
            outcome = self.library.import_legacy_history(
                sources, order_versions(versions), latest_revision_id=latest, current_version_id=current,
                commit_guard=self._commit_guard,
            )
            if outcome["legacy_conflict"]:
                report.error(first_path, "导入当前版本与工作台中已有的旧当前版本冲突。")
            elif outcome["preserved_current"]:
                report.warning(first_path, "工作台已有版本，保留其当前状态。")
            elif outcome["published_stale"]:
                report.warning(first_path, "旧当前译文已记录，其原文与工作台现有原文不一致。")
        report.data["versions"] += len(versions)
        return True

    def _process(
        self, root_id: str, relative_path: str, *, persist: bool, progress: Progress | None = None,
        cancelled: Cancelled | None = None,
    ) -> dict:
        selected = relative_selection(relative_path)
        has_cancelled = cancelled or (lambda: False)
        with self._open_selection(root_id) as (root, descriptor):
            found = inventory(descriptor, selected)
            report = _Report(root_id, selected, len(found))

            def read_content(path: PurePosixPath) -> bytes:
                data = read_legacy_file(descriptor, path)
                report.asset(path, data)
                return data

            def read_text(path: PurePosixPath) -> str:
                try:
                    return read_content(path).decode("utf-8-sig")
                except UnicodeDecodeError:
                    raise ValidationError("文件不是有效的 UTF-8。") from None

            workspace: dict[tuple[str, str, str], dict[PurePosixPath, dict[str, PurePosixPath]]] = defaultdict(
                lambda: defaultdict(dict)
            )
            texts, legacy_assets, entity_shards = [], [], []
            for path, issue in found:
                if issue:
                    report.error(path, issue)
                    report.data["skipped"] += 1
                    if shard := identify_shard(path):
                        identity, store, kind = shard
                        workspace[identity][store][kind] = path
                elif any(part.startswith(".") or _CREDENTIAL.search(part) for part in path.parts):
                    report.data["skipped"] += 1
                elif shard := identify_shard(path):
                    identity, store, kind = shard
                    workspace[identity][store][kind] = path
                elif is_entity_shard(path):
                    entity_shards.append(path)
                elif _unconverted_asset(path):
                    legacy_assets.append(path)
                elif path.suffix.lower() == ".txt":
                    texts.append(path)
                else:
                    report.data["skipped"] += 1

            total = len(workspace) + len(texts) + len(legacy_assets) + len(entity_shards)
            completed = 0
            documents = set()
            for identity, stores in workspace.items():
                if has_cancelled():
                    break
                if self._import_workspace_document(identity, stores, read_text, report, persist, has_cancelled):
                    documents.add(identity)
                completed += 1
                if progress:
                    progress(completed, total, "已检查旧工作区。")
            for path in texts:
                if has_cancelled():
                    break
                try:
                    local_id = digest_json([str(root.resolve()), path.as_posix()])
                    source = parse_txt_source(read_text(path), path.name, local_id=local_id)
                    identity = tuple(source[key] for key in ("provider", "creator_id", "source_id"))
                    if identity in documents:
                        report.warning(path, "已有同一作品的导入资料，保留已选原文。")
                        report.data["skipped"] += 1
                    elif not has_cancelled():
                        if persist:
                            self.library.ingest(source, commit_guard=self._commit_guard)
                        documents.add(identity)
                except ValidationError as exc:
                    report.error(path, str(exc))
                    report.data["skipped"] += 1
                completed += 1
                if progress:
                    progress(completed, total, "已检查原文文件。")
            for path in legacy_assets:
                if has_cancelled():
                    break
                try:
                    read_content(path)
                    report.warning(path, "已记录旧源资产，未自动选中为译文。")
                except ValidationError as exc:
                    report.error(path, str(exc))
                report.data["skipped"] += 1
                completed += 1
                if progress:
                    progress(completed, total, "已检查旧源资产。")
            entities = []
            for path in entity_shards:
                if has_cancelled():
                    break
                try:
                    entries, skipped = read_entities(path, read_text(path), report.error, report.warning)
                    entities.extend((path, entry) for entry in entries)
                    report.data["glossary"]["skipped"] += skipped
                except ValidationError as exc:
                    report.error(path, str(exc))
                    report.data["skipped"] += 1
                completed += 1
                if progress:
                    progress(completed, total, "已检查旧术语分片。")
            if entities and not has_cancelled():
                outcomes = self.library.merge_legacy_glossary(
                    [entry for _, entry in entities], persist=persist, commit_guard=self._commit_guard,
                )
                for (path, _), outcome in zip(entities, outcomes, strict=True):
                    report.data["glossary"][outcome] += 1
                    if outcome == "conflicts":
                        report.warning(path, "旧术语与工作台已有条目或另一旧分片冲突，保留现有规则。")
            report.data["documents"] = len(documents)
            if has_cancelled():
                report.data["cancelled"] = True

        if persist:
            report_id = uuid4().hex
            report.data.update(id=report_id, created_at=utc_now())
            atomic_write_json(self._reports_dir / f"{report_id}.json", report.data, commit_guard=self._commit_guard)
        return report.data
