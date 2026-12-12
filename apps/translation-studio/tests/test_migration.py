import hashlib
import json
from pathlib import Path

import pytest


def _digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def _write(store: Path, kind: str, records: list[dict]) -> Path:
    suffix = ".json" if kind in {"refs", "refs-annotate"} else ".jsonl"
    path = store / kind / "pixiv" / "10" / f"20{suffix}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
    return path


def _revision(body: list[str], *, include_metadata_segments: bool = True) -> dict:
    source = {"provider": "pixiv", "creator_id": "10", "source_id": "20", "url": "https://example.invalid/20"}
    metadata = {"title": "小さな話", "caption": "短い例。"}
    core = {"document_id": "pixiv:10:20", "source": source, "metadata": metadata}
    rev = "rev_" + _digest({
        **core, "body": body, "adapter_version": "source-adapter-v1", "segmentation_version": "nonempty-lines-v1",
    })
    lines = [("metadata.title", "小さな話"), ("metadata.caption", "短い例。")] if include_metadata_segments else []
    lines.extend(("body", line) for line in body)
    segments = []
    for index, (kind, line) in enumerate(lines):
        source_hash = hashlib.sha256(line.encode("utf-8")).hexdigest()
        segments.append({"segment_id": f"{rev}:{index:06d}:{source_hash[:8]}", "kind": kind, "ordinal": index,
                         "source_text": line, "source_hash": source_hash})
    return {**core, "schema_version": 1, "revision_id": rev, "segments": segments}


def _version(revision: dict, translations: list[str], created_at: str, parent: str | None) -> tuple[dict, list[dict]]:
    candidates = []
    for segment, text in zip(revision["segments"], translations, strict=True):
        fields = {key: segment[key] for key in ("segment_id", "source_hash")}
        fields.update(revision_id=revision["revision_id"], normalization_version=1)
        candidate_id = "cand_" + _digest({
            **fields, "identity_version": "candidate-identity-v3", "normalized_text": text,
        })
        candidates.append({**fields, "schema_version": 3, "candidate_id": candidate_id,
                           "document_id": "pixiv:10:20", "text": text})
    selections = {candidate["segment_id"]: candidate["candidate_id"] for candidate in candidates}
    version = {
        "schema_version": 2, "document_id": "pixiv:10:20", "revision_id": revision["revision_id"],
        "parent_version_id": parent, "knowledge_snapshot_id": None, "status": "draft", "created_at": created_at,
        "selections": selections, "decision": {"policy_id": "conservative-select-v1", "created_by": "workflow"},
        "selection_decisions": {
            segment: {"selected_by": "policy", "outcome": "select_challenger", "reason_code": "baseline_selected",
                      "incumbent_candidate_id": None, "evaluation_ids": []} for segment in selections
        },
    }
    return {"version_id": "version_" + _digest(version)[:40], **version}, candidates


def _workspace(root: Path, *, name: str = "pixiv-10", other_current: bool = False,
               missing_candidate: bool = False, bad_source_hash: bool = False, missing_ref: bool = False) -> dict:
    store = root / "workspaces" / name / "store"
    old = _revision(["冬です。", "雪ですよ。"])
    current = _revision(["春です。", "花ですよ。"])
    draft = _revision(["夏です。", "海ですよ。"])
    versions_and_candidates = []
    parent = None
    for day, revision, body in (
        (1, old, ["冬天到了。", "下雪了。"]),
        (2, current, ["春天到了。", "花开了。"]),
        (3, draft, ["夏天到了。", "是大海。"]),
    ):
        version, candidates = _version(revision, ["一个故事", "简短范例。", *body],
                                       f"2026-01-0{day}T00:00:00Z", parent)
        versions_and_candidates.append((version, candidates))
        parent = version["version_id"]
    versions = [version for version, _ in versions_and_candidates]
    candidates = [candidate for _, chunk in versions_and_candidates for candidate in chunk]
    if missing_candidate:
        candidates = [candidate for candidate in candidates if candidate["text"] != "春天到了。"]
    if bad_source_hash:
        current["segments"][2]["source_hash"] = "0" * 64
    _write(store, "document-revision", [old, current, draft])
    _write(store, "candidate", candidates)
    _write(store, "document-version", versions)
    current_version = versions[0 if other_current else 1]
    if not missing_ref:
        _write(store, "refs", [{
            "document_id": "pixiv:10:20", "version_id": current_version["version_id"],
            "parent_version_id": current_version["parent_version_id"], "decided_by": "workflow",
            "published_at": "2026-02-01T00:00:00Z",
        }])
    return current_version


def _file_hashes(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


def test_workspace_preview_is_read_only_and_import_reconstructs_explicit_current(tmp_path, library):
    from studio.migration import LegacyImporter

    root = tmp_path / "legacy"
    selected = _workspace(root)
    _workspace(root, name="copy")
    before = _file_hashes(root)
    importer = LegacyImporter(library, [root])
    preview = importer.preview("0")
    assert preview["files"] == 8
    assert preview["documents"] == 1
    assert preview["versions"] == 3
    assert not preview["errors"]
    assert not library.data_dir.exists()
    report = importer.run("0")
    assert report["id"]
    assert importer.list_reports() == [report]
    assert report["documents"] == 1
    assert report["versions"] == 3
    doc, = library.list_documents()
    detail = library.get_document(doc["id"])
    assert [s["source"] for s in detail["segments"]] == ["春です。", "花ですよ。"]
    assert [s["text"] for s in detail["segments"]] == ["春天到了。", "花开了。"]
    version = library.get_version(doc["id"], doc["current_version_id"])
    assert version["legacy"]["version_id"] == selected["version_id"]
    assert version["legacy"]["metadata_translations"]["metadata.title"] == "一个故事"
    assert version["parent_version_id"]
    assert len(detail["versions"]) == 3
    assert all(not Path(asset["path"]).is_absolute() for asset in report["assets"])
    assert {asset["path"]: asset["sha256"] for asset in report["assets"]} == before
    importer.run("0")
    assert library.list_documents() == [doc]
    assert library.get_document(doc["id"]) == detail
    assert _file_hashes(root) == before


@pytest.mark.parametrize("broken", ["missing_candidate", "bad_source_hash"])
def test_incomplete_or_corrupt_referenced_version_cannot_publish(tmp_path, library, broken):
    from studio.migration import LegacyImporter

    root = tmp_path / "legacy"
    _workspace(root, **{broken: True})
    report = LegacyImporter(library, [root]).run("0")
    assert report["errors"]
    doc, = library.list_documents()
    assert doc["current_version_id"] is None
    assert len(library.get_document(doc["id"])["versions"]) == 1


def test_conflicting_workspace_refs_do_not_publish(tmp_path, library):
    from studio.migration import LegacyImporter

    root = tmp_path / "legacy"
    _workspace(root)
    _workspace(root, name="conflict", other_current=True)
    report = LegacyImporter(library, [root]).run("0")
    assert any("冲突" in issue["message"] for issue in report["errors"])
    doc, = library.list_documents()
    assert doc["current_version_id"] is None
    assert len(library.get_document(doc["id"])["versions"]) == 3


def test_workspace_without_a_ref_does_not_guess_current(tmp_path, library):
    from studio.migration import LegacyImporter

    root = tmp_path / "legacy"
    _workspace(root, missing_ref=True)
    report = LegacyImporter(library, [root]).run("0")
    assert report["warnings"]
    doc, = library.list_documents()
    assert doc["current_version_id"] is None
    assert len(library.get_document(doc["id"])["versions"]) == 3


def test_txt_series_filename_uses_yaml_external_identity(tmp_path, library):
    from studio.migration import LegacyImporter

    root = tmp_path / "legacy"
    folder = root / "pixiv" / "10"
    folder.mkdir(parents=True)
    novel = folder / "100_002_20.txt"
    novel.write_text("---\nnovel_id: 20\nauthor:\n  id: 10\ntitle: 章の話\ncreate_date: 2026-12-10\n"
                     "---\n一行目です。\n\n二行目です。\n", encoding="utf-8")
    fanbox = root / "fanbox.txt"
    fanbox.write_text("---\nid: 21\ncreatorId: paper\ntitle: 公園\n---\n公園に行く。\n", encoding="utf-8")
    importer = LegacyImporter(library, [root])
    assert importer.preview("0", "pixiv/10/100_002_20.txt")["documents"] == 1
    assert not library.data_dir.exists()
    assert importer.run("0")["documents"] == 2
    pixiv = next(doc for doc in library.list_documents() if doc["provider"] == "pixiv")
    assert (pixiv["source_id"], pixiv["creator_id"]) == ("20", "10")
    detail = library.get_document(pixiv["id"])
    assert detail["metadata"]["create_date"] == "2026-12-10"
    assert detail["text"] == "一行目です。\n\n二行目です。\n"
    fanbox_document = next(doc for doc in library.list_documents() if doc["provider"] == "fanbox")
    assert (fanbox_document["source_id"], fanbox_document["creator_id"]) == ("21", "paper")


def test_txt_local_provenance_and_no_execution_or_derived_import(tmp_path, library):
    from studio.migration import LegacyImporter

    root = tmp_path / "legacy"
    root.mkdir()
    (root / "example.txt").write_text("平和な朝。\n", encoding="utf-8")
    (root / "example_bilingual.txt").write_text("未確認。\n未核对。\n", encoding="utf-8")
    (root / "broken.txt").write_text(
        "---\nvalue: !!python/name:os.getcwd ''\n---\n朝。\n", encoding="utf-8",
    )
    (root / "credentials.txt").write_text("fake-secret-content\n", encoding="utf-8")
    (root / "demo.zh.tsv").write_text("0\t测试。\n", encoding="utf-8")
    before = _file_hashes(root)
    importer = LegacyImporter(library, [root])
    preview = importer.preview("0")
    assert preview["documents"] == 1
    assert [issue["path"] for issue in preview["errors"]] == ["broken.txt"]
    assert {issue["path"] for issue in preview["warnings"]} == {"example_bilingual.txt", "demo.zh.tsv"}
    assert "credentials.txt" not in {item["path"] for item in preview["assets"]}
    assert importer.run("0")["documents"] == 1
    document, = library.list_documents()
    assert document["provider"] == "local"
    assert importer.run("0", "example.txt")["documents"] == 1
    assert library.list_documents() == [document]
    assert _file_hashes(root) == before


def test_import_sandbox_rejects_symlinks_and_path_traversal(tmp_path, library):
    from studio.errors import ValidationError
    from studio.migration import LegacyImporter

    root = tmp_path / "legacy"
    root.mkdir()
    external = tmp_path / "outside"
    external.mkdir()
    (external / "source.txt").write_text("外部。\n", encoding="utf-8")
    (root / "link.txt").symlink_to(external / "source.txt")
    (root / "dir").symlink_to(external, target_is_directory=True)
    root_link = tmp_path / "root-link"
    root_link.symlink_to(root, target_is_directory=True)
    importer = LegacyImporter(library, [root, root_link])
    for path in ("../outside/source.txt", str(external / "source.txt"), "dir/source.txt", "link.txt",
                 "sub/../link.txt", r"..\outside\source.txt"):
        with pytest.raises(ValidationError):
            importer.preview("0", path)
    with pytest.raises(ValidationError):
        importer.preview("1")
    with pytest.raises(ValidationError):
        importer.preview("../0")
    report = importer.preview("0")
    assert {issue["path"] for issue in report["errors"]} == {"dir", "link.txt"}
    assert report["documents"] == 0
    assert not library.data_dir.exists()


def test_reimport_does_not_overwrite_studio_publication(tmp_path, library):
    from studio.migration import LegacyImporter

    root = tmp_path / "legacy"
    _workspace(root)
    importer = LegacyImporter(library, [root])
    importer.run("0")
    document, = library.list_documents()
    edited = library.edit(document["id"], 0, "已审校。", document["current_version_id"])
    importer.run("0")
    assert library.get_document(document["id"])["current_version_id"] == edited["id"]


def test_preview_enforces_file_count_and_size_without_artifacts(tmp_path, library, monkeypatch):
    from studio import legacy_paths
    from studio.errors import ValidationError
    from studio.migration import LegacyImporter

    root = tmp_path / "legacy"
    root.mkdir()
    (root / "long.txt").write_text("長い物語です。", encoding="utf-8")
    (root / "short.txt").write_text("朝。", encoding="utf-8")
    importer = LegacyImporter(library, [root])
    monkeypatch.setattr(legacy_paths, "MAX_FILES", 1)
    with pytest.raises(ValidationError):
        importer.preview("0")
    monkeypatch.setattr(legacy_paths, "MAX_FILE_BYTES", 8)
    report = importer.preview("0", "long.txt")
    assert [issue["path"] for issue in report["errors"]] == ["long.txt"]
    assert not report["assets"]
    assert not library.data_dir.exists()


def test_import_cancellation_halts_between_documents(tmp_path, library):
    from studio.migration import LegacyImporter

    root = tmp_path / "legacy"
    root.mkdir()
    (root / "a.txt").write_text("一番目です。", encoding="utf-8")
    (root / "b.txt").write_text("二番目です。", encoding="utf-8")
    visited = []

    def progress(completed, total, message):
        visited.append((completed, total, message))

    report = LegacyImporter(library, [root]).run("0", progress=progress, cancelled=lambda: bool(visited))
    assert report["cancelled"]
    assert report["documents"] == 1
    assert [doc["title"] for doc in library.list_documents()] == ["a"]
    assert [item[:2] for item in visited] == [(1, 2)]


def test_legacy_candidate_evaluation_references_are_validated(tmp_path, library):
    from studio.migration import LegacyImporter

    root = tmp_path / "legacy"
    current = _workspace(root)
    store = root / "workspaces" / "pixiv-10" / "store"
    revision_shard = store / "document-version" / "pixiv" / "10" / "20.jsonl"
    versions = [json.loads(line) for line in revision_shard.read_text(encoding="utf-8").splitlines()]
    segment, candidate = next(iter(current["selections"].items()))
    evaluation = {
        "schema_version": 1, "candidate_id": candidate,
        "evaluator": {"type": "rule", "name": "fixture", "version": "1"},
        "verdict": "pass", "findings": [], "scores": {}, "created_at": "2026-01-02T00:00:00Z",
    }
    evaluation_id = f"eval_{_digest(evaluation)[:16]}"
    _write(store, "evaluation", [{"evaluation_id": evaluation_id, **evaluation}])
    version = versions[1]
    version["selection_decisions"][segment]["evaluation_ids"] = [evaluation_id]
    del version["version_id"]
    version["version_id"] = f"version_{_digest(version)[:40]}"
    _write(store, "document-version", versions[:2])
    _write(store, "refs", [{
        "document_id": "pixiv:10:20", "version_id": version["version_id"], "parent_version_id": versions[0]["version_id"],
        "decided_by": "workflow", "published_at": "2026-02-01T00:00:00Z",
    }])
    importer = LegacyImporter(library, [root])
    preview = importer.preview("0")
    assert preview["versions"] == 2
    assert not preview["errors"]
    (store / "evaluation" / "pixiv" / "10" / "20.jsonl").unlink()
    broken = importer.run("0")
    assert any("评价缺失" in issue["message"] for issue in broken["errors"])
    assert library.list_documents()[0]["current_version_id"] is None


def test_import_root_can_point_directly_at_a_workspace_store(tmp_path, library):
    from studio.migration import LegacyImporter

    root = tmp_path / "legacy"
    _workspace(root)
    store = root / "workspaces" / "pixiv-10" / "store"
    report = LegacyImporter(library, [store]).run("0")
    assert not report["errors"]
    assert report["versions"] == 3
    assert library.list_documents()[0]["current_version_id"]


def test_conflicting_candidate_id_under_wrong_identity_blocks_publication(tmp_path, library):
    from studio.migration import LegacyImporter

    root = tmp_path / "legacy"
    current = _workspace(root)
    candidate_id = next(iter(current["selections"].values()))
    store = root / "workspaces" / "pixiv-10" / "store"
    path = store / "candidate" / "pixiv" / "10" / "20.jsonl"
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    record = next(record for record in records if record["candidate_id"] == candidate_id)
    _write(store, "candidate", [*records, {**record, "document_id": "pixiv:11:21"}])
    report = LegacyImporter(library, [root]).run("0")
    assert report["errors"]
    assert library.list_documents()[0]["current_version_id"] is None


def _entity(root, level, key, japanese, chinese, *, status="approved", **fields):
    scope = {"level": level, "key": key}
    entity_id = f"entity_{_digest({'scope': scope, 'source': japanese})[:24]}"
    entity = {
        "schema_version": 1, "scope": scope, "entity_id": entity_id, "source": japanese, "target": chinese,
        "type": "person", "authority": "manual", "status": status, "updated_at": "2026-01-02T00:00:00Z", **fields,
    }
    if key is None:
        slug = "_global"
    else:
        prefix = "".join(character if character.isalnum() or character in "-_" else "_" for character in key)[:48]
        slug = f"{prefix}__{hashlib.sha256(key.encode()).hexdigest()[:8]}"
    shard = root / "entities" / level / f"{slug}.jsonl"
    shard.parent.mkdir(parents=True, exist_ok=True)
    with shard.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(entity, ensure_ascii=False) + "\n")
    return entity


def test_approved_and_locked_entity_rules_migrate_read_only_with_provenance(tmp_path, library):
    from studio.migration import LegacyImporter

    root = tmp_path / "legacy"
    _entity(root, "global", None, "黒猫", "黑猫")
    name = _entity(root, "creator", "pixiv:10", "夏子", "小夏", status="locked",
                   aliases=["なっちゃん"], readings=["なつこ"], forbidden=["夏小姐"])
    _entity(root, "creator", "fanbox:10", "夏子", "夏夏")
    _entity(root, "creator", "pixiv:10", "沙織", "沙织", status="candidate")
    _entity(root, "series", "pixiv:10:4", "春子", "春子")
    _entity(root, "provider", "pixiv", "秋子", "秋子")
    _entity(root, "document", "pixiv:10:20", "冬子", "冬子")
    original = _file_hashes(root)

    importer = LegacyImporter(library, [root])
    preview = importer.preview("0")
    assert preview["glossary"]["added"] == 3
    assert preview["glossary"]["skipped"] == 4
    assert not preview["errors"]
    assert len(preview["warnings"]) == 4
    assert not library.data_dir.exists()

    report = importer.run("0")
    assert report["glossary"]["added"] == 3
    pixiv = {r["source"]: r for r in library.resolve_glossary("10", "pixiv")}
    assert set(pixiv) == {"夏子", "黒猫"}
    assert pixiv["夏子"]["target"] == "小夏"
    provenance = pixiv["夏子"]["legacy"]
    assert provenance["entity_id"] == name["entity_id"]
    assert {key: provenance[key] for key in ("aliases", "readings", "forbidden")} == {
        "aliases": ["なっちゃん"], "readings": ["なつこ"], "forbidden": ["夏小姐"],
    }
    assert {r["source"]: r["target"] for r in library.resolve_glossary("10", "fanbox")}["夏子"] == "夏夏"
    assert [r["source"] for r in library.resolve_glossary("10")] == ["黒猫"]
    assert importer.run("0")["glossary"]["unchanged"] == 3
    assert _file_hashes(root) == original


def test_entity_import_conflict_keeps_the_studio_manual_entry(tmp_path, library):
    from studio.migration import LegacyImporter

    root = tmp_path / "legacy"
    _entity(root, "creator", "pixiv:10", "夏子", "旧译名")
    manual = {"source": "夏子", "target": "人工审定", "scope": "creator", "creator_id": "10", "provider": "pixiv"}
    library.set_glossary([manual])
    importer = LegacyImporter(library, [root / "entities"])
    preview = importer.preview("0")
    assert preview["glossary"]["conflicts"] == 1
    report = importer.run("0")
    assert report["glossary"]["conflicts"] == 1
    assert any("冲突" in issue["message"] for issue in report["warnings"])
    assert library.get_glossary() == [manual]


@pytest.mark.parametrize("unmarked_pointer", [False, True])
def test_repaired_ref_selects_its_source_after_a_refless_import(tmp_path, library, unmarked_pointer):
    from studio.migration import LegacyImporter

    root = tmp_path / "legacy"
    expected = _workspace(root, missing_ref=True)
    importer = LegacyImporter(library, [root])
    importer.run("0")
    original, = library.list_documents()
    assert original["current_version_id"] is None
    assert library.get_document(original["id"])["segments"][0]["source"] == "夏です。"
    if unmarked_pointer:
        pointer = library.data_dir / "library" / original["id"] / "document.json"
        previous_format = {key: original[key] for key in (
            "id", "provider", "creator_id", "source_id", "title", "revision_id", "segment_count", "updated_at",
        )}
        pointer.write_text(json.dumps(previous_format, ensure_ascii=False), encoding="utf-8")

    _workspace(root)
    report = importer.run("0")
    assert not report["errors"]
    recovered = library.get_document(original["id"])
    assert recovered["current_version_id"] is not None
    assert not recovered["stale"]
    assert recovered["revision_id"] != original["revision_id"]
    assert [(segment["source"], segment["text"]) for segment in recovered["segments"]] == [
        ("春です。", "春天到了。"), ("花ですよ。", "花开了。"),
    ]
    assert library.get_version(recovered["id"], recovered["current_version_id"])["legacy"]["version_id"] == (
        expected["version_id"]
    )
    assert len(recovered["versions"]) == 3
    importer.run("0")
    assert library.get_document(recovered["id"]) == recovered


def test_repaired_ref_marks_legacy_current_stale_when_txt_was_imported_first(tmp_path, library):
    from studio.migration import LegacyImporter

    root = tmp_path / "legacy"
    root.mkdir()
    path = root / "20.txt"
    path.write_text(
        "---\nnovel_id: 20\nuser_id: 10\ntitle: 新稿\n---\n新しい原稿。\n", encoding="utf-8",
    )
    importer = LegacyImporter(library, [root])
    importer.run("0", "20.txt")
    source, = library.list_documents()
    legacy = _workspace(root)
    report = importer.run("0")
    assert not report["errors"]
    assert any("原文" in warning["message"] for warning in report["warnings"])

    current = library.get_document(source["id"])
    assert current["revision_id"] == source["revision_id"]
    assert current["current_version_id"]
    assert current["stale"]
    assert [(segment["source"], segment["text"]) for segment in current["segments"]] == [("新しい原稿。", None)]
    version = library.get_version(current["id"], current["current_version_id"])
    assert version["legacy"]["version_id"] == legacy["version_id"]
    historical = library.get_document(current["id"], version["id"])
    assert historical["segments"][0]["text"] == "春天到了。"


def test_legacy_entity_provenance_conflicts_avoid_arbitrary_source_order(tmp_path, library):
    from studio.migration import LegacyImporter

    root = tmp_path / "legacy"
    _entity(root / "copy-a", "global", None, "夏子", "小夏", status="locked", aliases=["なっちゃん"])
    _entity(root / "copy-b", "global", None, "夏子", "小夏", status="approved", readings=["なつこ"])
    importer = LegacyImporter(library, [root])
    for report in (importer.preview("0"), importer.run("0")):
        assert report["glossary"]["conflicts"] == 2
        assert report["glossary"]["added"] == 0
        assert len(report["warnings"]) == 2
        assert library.get_glossary() == []
    assert importer.run("0", "copy-a")["glossary"]["added"] == 1
    rule, = library.get_glossary()
    assert rule["legacy"]["status"] == "locked"
    assert importer.run("0", "copy-a")["glossary"]["unchanged"] == 1
    assert importer.run("0", "copy-b")["glossary"]["conflicts"] == 1
    assert library.get_glossary() == [rule]


def test_rendered_txt_is_preserved_as_asset_without_parsing_as_source(tmp_path, library):
    from studio.migration import LegacyImporter

    root = tmp_path / "legacy"
    _workspace(root)
    rendered = root / "workspaces" / "pixiv-10" / "rendered"
    rendered.mkdir()
    for path in (rendered / "other.txt", root / "20.zh.txt", root / "20.bilingual.txt", root / "20.study.txt"):
        path.write_text("---\nThis rendered output intentionally has no complete YAML header.", encoding="utf-8")
    before = _file_hashes(root)
    importer = LegacyImporter(library, [root])
    for report in (importer.preview("0"), importer.run("0")):
        assert report["documents"] == 1
        assert report["versions"] == 3
        assert report["errors"] == []
        assert {asset["path"]: asset["sha256"] for asset in report["assets"]} == before
    assert len(library.list_documents()) == 1
    assert _file_hashes(root) == before


@pytest.mark.parametrize("with_metadata", [False, True])
def test_annotation_channel_is_recorded_without_converting_versions(tmp_path, library, with_metadata):
    from studio.migration import LegacyImporter

    root = tmp_path / "legacy"
    store = root / "workspaces" / "pixiv-10" / "store"
    revision = _revision(["春です。"], include_metadata_segments=with_metadata)
    translation, translation_candidates = _version(
        revision, (["一个故事", "简短范例。"] if with_metadata else []) + ["春天到了。"],
        "2026-01-01T00:00:00Z", None,
    )
    body = {**revision, "segments": [segment for segment in revision["segments"] if segment["kind"] == "body"]}
    annotation_parent, old_candidate = _version(body, ["春（はる）です。"], "2026-01-02T00:00:00Z", None)
    annotation_head, new_candidate = _version(
        body, ["春（はる）ですよ。"], "2026-01-03T00:00:00Z", annotation_parent["version_id"],
    )
    annotation_head.pop("version_id")
    for decision in annotation_head["selection_decisions"].values():
        decision["reason_code"] = "annotate_priority_pass"
    annotation_head["version_id"] = "version_" + _digest(annotation_head)[:40]
    _write(store, "document-revision", [revision])
    _write(store, "candidate", translation_candidates + old_candidate + new_candidate)
    _write(store, "document-version", [translation, annotation_parent, annotation_head])
    _write(store, "refs", [{"document_id": "pixiv:10:20", "version_id": translation["version_id"]}])
    refs = store / "refs-annotate" / "pixiv" / "10"
    refs.mkdir(parents=True)
    (refs / "20.json").write_text(json.dumps({
        "document_id": "pixiv:10:20", "version_id": annotation_head["version_id"],
        "parent_version_id": annotation_parent["version_id"],
    }), encoding="utf-8")
    before = _file_hashes(root)
    importer = LegacyImporter(library, [root])
    for report in (importer.preview("0"), importer.run("0")):
        assert report["errors"] == []
        assert report["documents"] == 1
        assert report["versions"] == 1
        assert any("/refs-annotate/" in issue["path"] for issue in report["warnings"])
        assert {asset["path"]: asset["sha256"] for asset in report["assets"]} == before
    document, = library.list_documents()
    current = library.get_document(document["id"])
    assert [segment["text"] for segment in current["segments"]] == ["春天到了。"]
    assert len(current["versions"]) == 1
    assert _file_hashes(root) == before


@pytest.mark.parametrize("change", ["manual", "targeted"])
def test_derived_body_keeps_only_same_revision_translated_metadata(tmp_path, library, change):
    import httpx
    from studio.config import Settings
    from studio.migration import LegacyImporter
    from studio.packaging import PackageService
    from studio.translation import TranslationService

    root = tmp_path / "legacy"
    _workspace(root)
    LegacyImporter(library, [root]).run("0")
    doc, = library.list_documents()
    did, original = doc["id"], doc["current_version_id"]
    if change == "manual":
        child = library.edit(did, 1, "改译。", original)
    else:
        config = Settings(data_dir=library.data_dir, llm_model="test", llm_api_key="test")
        def respond(_request):
            return httpx.Response(200, json={"choices": [{"message": {"content": "改译。"}}]})
        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            child = TranslationService(config, library, client).translate(
                did, segment_indices=[1], checkpoint_path=library.data_dir / "checkpoint.json",
                progress=lambda *_: None, cancelled=lambda: False,
            )

    def rendered():
        service = PackageService(library, library.data_dir)
        package = service.build([did], "zh", "txt", "合成")
        return service.package_path(package["id"]).read_text()

    content = rendered()
    assert "一个故事" in content and "改译。" in content
    assert child["translated_metadata"]["version_id"] == original
    assert "legacy" not in child and child["parent_version_id"] == original
    if change == "manual":
        assert child["manual_segment_index"] == 1
    else:
        assert child["producer"]["segment_indices"] == [1]
    fresh = library.ingest({"provider": "pixiv", "creator_id": "10", "source_id": "20",
                            "title": "新标题", "text": "新原文。"})
    library.publish(did, fresh["revision_id"], ["另一段。"], expected_version_id=child["id"], producer="agent")
    content = rendered()
    assert "新标题" in content and "一个故事" not in content


def test_from_previous_release_edited_version_uses_its_same_revision_ancestor_title(library, tmp_path):
    from studio.migration import LegacyImporter
    from studio.packaging import PackageService
    from studio.storage import atomic_write_json

    root = tmp_path / "legacy"
    _workspace(root)
    LegacyImporter(library, [root]).run("0")
    doc, = library.list_documents()
    parent = library.get_version(doc["id"], doc["current_version_id"])
    fields = ("schema_version", "document_id", "revision_id", "producer", "glossary_snapshot", "qa")
    core = {key: parent[key] for key in fields} | {
        "parent_version_id": parent["id"], "manual": True, "translations": ["人工旧版。", "花开了。"],
    }
    old = core | {"id": _digest(core), "created_at": "2026-02-02T00:00:00Z"}
    directory = library.data_dir / "library" / doc["id"]
    atomic_write_json(directory / "versions" / (old["id"] + ".json"), old)
    library.restore(doc["id"], old["id"], parent["id"])
    packages = PackageService(library, library.data_dir)
    packaged = packages.build([doc["id"]], "zh", "txt", "合成")
    content = packages.package_path(packaged["id"]).read_text()
    assert "一个故事" in content and "人工旧版。" in content
    assert library.get_version(doc["id"], old["id"]) == old


@pytest.mark.parametrize("bad_id", [None, "0-"])
def test_direct_importer_rejects_invalid_root_ids(tmp_path, library, bad_id):
    from studio.errors import ValidationError
    from studio.migration import LegacyImporter

    root = tmp_path / "legacy"
    root.mkdir()
    with pytest.raises(ValidationError):
        LegacyImporter(library, [root]).preview(bad_id)
