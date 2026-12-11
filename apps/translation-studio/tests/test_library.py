from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
from threading import Barrier

import pytest


def test_ingest_has_stable_identity_and_round_trips(library, source):
    from studio.library import Library

    document = library.ingest(source)
    assert library.ingest(source) == document
    assert library.ingest({**source, "text": "最初の行。\n\n二番目の行。\n"}) == document
    assert re.fullmatch(r"[0-9a-f]{64}", document["id"])
    assert re.fullmatch(r"[0-9a-f]{64}", document["revision_id"])
    restarted = Library(library.data_dir)
    assert restarted.list_documents() == [document]
    detail = restarted.get_document(document["id"])
    assert detail["metadata"] == {"collection": "synthetic"}
    assert detail["text"] == "最初の行。\n\n二番目の行。\n"
    assert [(s["index"], s["source"], s["text"]) for s in detail["segments"]] == [
        (0, "最初の行。", None),
        (1, "二番目の行。", None),
    ]


@pytest.mark.parametrize("change", [{"metadata": {"edition": 2}}, {"text": "別の文。"}])
def test_a_changed_source_is_stale_but_historical_version_is_readable(library, source, change):
    from studio.errors import ConflictError

    initial = library.ingest(source)
    version = publish(library, initial)
    updated = library.ingest({**source, **change})
    assert updated["id"] == initial["id"]
    assert updated["revision_id"] != initial["revision_id"]
    assert updated["current_version_id"] == version["id"]
    current = library.get_document(updated["id"])
    assert current["stale"]
    assert all(s["text"] is None for s in current["segments"])
    history = library.get_document(updated["id"], version["id"])
    assert [s["text"] for s in history["segments"]] == ["第一行。", "第二行。"]
    assert history["revision_id"] == initial["revision_id"]
    with pytest.raises(ConflictError):
        library.restore(updated["id"], version["id"], version["id"])
    with pytest.raises(ConflictError):
        library.publish(updated["id"], initial["revision_id"], ["甲", "乙"],
                        expected_version_id=version["id"], producer="api")


def publish(library, document, *, translations=None, expected=None, producer="api"):
    return library.publish(
        document["id"], document["revision_id"], translations if translations is not None else ["第一行。", "第二行。"],
        expected_version_id=expected, producer=producer,
    )


def test_publish_writes_immutable_complete_version_and_noop_reuses_it(library, source):
    from studio.library import Library

    doc = library.ingest(source)
    version = publish(library, doc, translations=["日本語です", "第二行。"])
    assert version["schema_version"] == 1
    assert re.fullmatch(r"[0-9a-f]{64}", version["id"])
    assert publish(library, doc, translations=["日本語です", "第二行。"], expected=version["id"]) == version
    restarted = Library(library.data_dir)
    detail = restarted.get_document(doc["id"])
    assert detail["current_version_id"] == version["id"]
    assert detail["segments"][0]["text"] == "日本語です"
    assert any(flag["severity"] == "warning" for flag in detail["segments"][0]["flags"])
    assert [v["id"] for v in detail["versions"]] == [version["id"]]
    assert restarted.get_version(doc["id"], version["id"]) == version


@pytest.mark.parametrize("translations", [[], ["只有一行"], ["有译文", "   "], ["分成\n两行", "译文"], ["甲", None],
                                          {"1": "乙", "0": "甲"}])
def test_incomplete_or_invalid_translation_cannot_publish(library, source, translations):
    from studio.errors import ValidationError

    doc = library.ingest(source)
    with pytest.raises(ValidationError):
        publish(library, doc, translations=translations)
    current = library.get_document(doc["id"])
    assert current["current_version_id"] is None
    assert current["versions"] == []


def test_stale_base_revision_cannot_publish(library, source):
    from studio.errors import ConflictError

    doc = library.ingest(source)
    second = publish(library, doc)
    with pytest.raises(ConflictError):
        publish(library, doc, translations=["甲。", "乙。"])
    assert library.get_document(doc["id"])["current_version_id"] == second["id"]


def test_competing_compare_and_swap_commits_only_one_version(library, source):
    from studio.errors import ConflictError
    from studio.library import Library

    doc = library.ingest(source)
    start = Barrier(2)

    def commit(first_line: str):
        start.wait(timeout=5)
        try:
            return publish(Library(library.data_dir), doc, translations=[first_line, "乙。"])
        except ConflictError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = list(pool.map(commit, ["甲。", "丙。"]))
    winner, = [version for version in attempts if version]
    current = library.get_document(doc["id"])
    assert current["current_version_id"] == winner["id"]
    assert [v["id"] for v in current["versions"]] == [winner["id"]]


def test_edit_preserves_producer_and_restore_preserves_history(library, source):
    doc = library.ingest(source)
    first = publish(library, doc, producer={"executor": "api", "model": "synthetic"})
    second = library.edit(doc["id"], 0, "修改。", first["id"])
    assert second["parent_version_id"] == first["id"]
    assert second["producer"] == first["producer"]
    assert second["manual"] is True
    assert second["translations"] == ["修改。", "第二行。"]
    assert library.restore(doc["id"], first["id"], second["id"]) == first
    current = library.get_document(doc["id"])
    assert current["current_version_id"] == first["id"]
    assert {v["id"] for v in current["versions"]} == {first["id"], second["id"]}


@pytest.mark.parametrize("bad", ["../other", "/absolute", "a" * 63, "G" * 64, None])
def test_paths_reject_malicious_or_malformed_ids(library, source, bad):
    from studio.errors import ValidationError

    document = library.ingest(source)
    with pytest.raises(ValidationError):
        library.get_document(bad)
    with pytest.raises(ValidationError):
        library.get_version(document["id"], bad)


def test_glossary_scopes_author_override(library):
    from studio.errors import ValidationError

    global_rule = {"source": "猫", "target": "猫", "scope": "global"}
    author_rule = {"source": "猫", "target": "小猫", "scope": "creator", "creator_id": "10"}
    entries = [global_rule, author_rule]
    assert library.set_glossary(entries) == entries
    assert library.get_glossary() == entries
    assert library.resolve_glossary("10") == [author_rule]
    assert library.resolve_glossary("20") == [global_rule]
    with pytest.raises(ValidationError):
        library.set_glossary([global_rule, {**global_rule, "target": "咪"}])
    assert library.get_glossary() == entries


def test_settings_use_environment_without_exposing_secrets(tmp_path: Path, monkeypatch):
    from studio.config import Settings
    from studio.errors import ValidationError

    monkeypatch.setenv("STUDIO_DATA_DIR", str(tmp_path / "studio"))
    monkeypatch.setenv("STUDIO_IMPORT_ROOTS", '["' + str(tmp_path / "legacy") + '"]')
    monkeypatch.setenv("STUDIO_LLM_API_KEY", "fake-llm-secret")
    monkeypatch.setenv("STUDIO_ACCESS_TOKEN", "fake-user-secret")
    monkeypatch.setenv("STUDIO_LLM_MODEL", "synthetic-model")
    settings = Settings.from_env()
    assert settings.import_roots == [tmp_path / "legacy"]
    assert settings.llm_base_url == "https://openrouter.ai/api/v1"
    assert settings.llm_model == "synthetic-model"
    assert settings.llm_api_key == "fake-llm-secret"
    assert settings.access_token == "fake-user-secret"
    assert "fake-" not in repr(settings)
    with pytest.raises(ValidationError):
        Settings(data_dir=tmp_path / "legacy" / "inside", import_roots=[tmp_path / "legacy"])
    with pytest.raises(ValidationError):
        Settings(data_dir=tmp_path, import_roots=[tmp_path / "legacy"])


def test_worktree_location_does_not_make_an_old_data_root_writable(tmp_path: Path):
    from studio.config import Settings
    from studio.errors import ValidationError

    legacy = tmp_path / "other-checkout" / "tasks" / "translation" / "data"
    with pytest.raises(ValidationError):
        Settings(data_dir=legacy / "descendant")


def test_publish_preserves_the_translation_indentation(library, source):
    doc = library.ingest(source)
    version = publish(library, doc, translations=["　第一行。", " 第二行。"])
    assert version["translations"] == ["　第一行。", " 第二行。"]


def test_provider_specific_creator_glossary_never_crosses_providers(library):
    from studio.errors import ValidationError

    base = {"source": "夏子", "scope": "creator", "creator_id": "10"}
    fallback = {**base, "target": "夏子"}
    pixiv = {**base, "provider": "pixiv", "target": "小夏"}
    fanbox = {**base, "provider": "fanbox", "target": "夏夏"}
    library.set_glossary([fallback, pixiv, fanbox])
    assert library.resolve_glossary("10", "pixiv") == [pixiv]
    assert library.resolve_glossary("10", "fanbox") == [fanbox]
    assert library.resolve_glossary("10") == [fallback]
    assert library.resolve_glossary("20", "pixiv") == []
    with pytest.raises(ValidationError):
        library.set_glossary([pixiv, {**pixiv, "target": "不同"}])
    with pytest.raises(ValidationError):
        library.set_glossary([{"source": "夏子", "target": "小夏", "scope": "global", "provider": "pixiv"}])


@pytest.mark.parametrize("boundary", ["\n", "\r\n", "\v", "\u0085", "\u2028"])
@pytest.mark.parametrize("location", ["leading", "trailing"])
def test_segment_line_boundaries_cannot_be_removed_before_publication(library, source, boundary, location):
    from studio.errors import ValidationError

    document = library.ingest(source)
    invalid = boundary + "译文。" if location == "leading" else "译文。" + boundary
    with pytest.raises(ValidationError):
        publish(library, document, translations=[invalid, "译文。"])
    assert library.get_document(document["id"])["current_version_id"] is None


def test_symlinked_storage_directory_cannot_redirect_ingest(tmp_path, library, source):
    from studio.errors import StudioError

    legacy = tmp_path / "legacy"
    legacy.mkdir()
    original = legacy / "untouched.json"
    original.write_bytes(b"legacy content")
    library.data_dir.mkdir()
    (library.data_dir / "library").symlink_to(legacy, target_is_directory=True)
    with pytest.raises(StudioError):
        library.ingest(source)
    assert sorted(legacy.iterdir()) == [original]
    assert original.read_bytes() == b"legacy content"


@pytest.mark.parametrize("kind", ["lock", "atomic", "immutable"])
def test_symlinked_storage_files_are_rejected(tmp_path, library, source, kind):
    import json

    from studio.errors import StudioError
    from studio.storage import atomic_write_json

    doc = library.ingest(source)
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    original = legacy / "original.json"
    directory = library.data_dir / "library" / doc["id"]

    if kind == "lock":
        link = directory / ".lock"
        link.replace(original)
        link.symlink_to(original)
        attempt = lambda: library.ingest({**source, "title": "更新。"})
    elif kind == "atomic":
        link = directory / "current.json"
        original.write_bytes(b'{"legacy":true}\n')
        link.symlink_to(original)
        attempt = lambda: atomic_write_json(link, {"changed": True})
    else:
        link = directory / "source" / f"{doc['revision_id']}.json"
        link.replace(original)
        link.symlink_to(original)
        assert json.loads(original.read_bytes())["id"] == doc["revision_id"]
        attempt = lambda: library.ingest(source)

    before = original.read_bytes()
    with pytest.raises(StudioError):
        attempt()
    assert link.is_symlink()
    assert original.read_bytes() == before
    assert sorted(legacy.iterdir()) == [original]


def test_cancelled_publication_discards_all_staged_files(tmp_path):
    from contextlib import contextmanager
    from studio.errors import ConflictError
    from studio.library import Library

    lib = Library(tmp_path)
    doc = lib.ingest({"provider":"local","creator_id":"me","source_id":"1","title":"合成","text":"甲"})
    root = tmp_path / "library" / doc["id"]

    @contextmanager
    def reject_commit():
        # Both files have been serialized, flushed and hidden before the ownership check.
        assert len(list(root.rglob(".write-*"))) == 2
        assert not (root / "current.json").exists()
        assert not list((root / "versions").glob("*.json"))
        raise ConflictError("lease lost")
        yield

    with pytest.raises(ConflictError):
        lib.publish(doc["id"], doc["revision_id"], ["译"], expected_version_id=None,
                    producer="test", commit_guard=reject_commit)
    assert not list(root.rglob(".write-*"))
    assert not list((root / "versions").glob("*.json"))
    assert lib.get_document(doc["id"])["current_version_id"] is None


@pytest.mark.parametrize("has_previous", [False, True])
def test_version_directory_fsync_failure_preserves_current(library, source, monkeypatch, has_previous):
    import os
    from studio.errors import StudioError

    doc = library.ingest(source)
    def publish(lines, previous):
        return library.publish(doc["id"], doc["revision_id"], lines, expected_version_id=previous, producer="test")

    previous = publish(["旧一", "旧二"], None)["id"] if has_previous else None
    versions = library.data_dir / "library" / doc["id"] / "versions"
    real_fsync = os.fsync
    def fail_version_sync(fd):
        if versions.exists() and os.path.samestat(os.fstat(fd), versions.stat()):
            raise OSError("injected version directory sync failure")
        real_fsync(fd)

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", fail_version_sync)
        # The first attempt may leave the new immutable version on disk. Even a
        # retry that finds that version must sync its directory before selecting it.
        for _ in range(2):
            with pytest.raises(StudioError):
                publish(["新一", "新二"], previous)
            assert library.get_document(doc["id"])["current_version_id"] == previous
    new = publish(["新一", "新二"], previous)
    assert library.get_document(doc["id"])["current_version_id"] == new["id"]
