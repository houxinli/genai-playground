import json

import httpx
import pytest

from studio.config import Settings
from studio.errors import ConflictError, StudioError
from studio.library import Library
from studio.translation import TranslationService, export_bundle, import_result

SOURCE = {"provider": "pixiv", "creator_id": "10", "source_id": "20", "title": "合成", "text": "甲\n乙\n丙"}


def setup(tmp_path, handler):
    library = Library(tmp_path)
    doc = library.ingest(SOURCE)
    config = Settings(data_dir=tmp_path, llm_api_key="private-key", llm_model="test-model")
    service = TranslationService(config, library, httpx.Client(transport=httpx.MockTransport(handler)))
    args = {
        "checkpoint_path": tmp_path / "runs" / ("f" * 64) / "checkpoint.json",
        "progress": lambda *args: None,
        "cancelled": lambda: False,
    }
    return library, doc["id"], service, args


def response(text):
    return httpx.Response(
        200, json={"choices": [{"message": {"content": text}}], "usage": {"total_tokens": 7}}
    )


def test_checkpoint_freezes_glossary_and_retries_only_remaining(tmp_path):
    prompts = []

    def handler(req):
        prompts.append(json.loads(req.content))
        return httpx.Response(400, text="private-key") if len(prompts) == 2 else response("译句")

    lib, did, svc, args = setup(tmp_path, handler)
    lib.set_glossary([{"scope": "global", "source": "甲", "target": "初次"}])
    with pytest.raises(StudioError) as failure:
        svc.translate(did, **args)
    assert "private-key" not in str(failure.value)
    assert lib.get_document(did)["current_version_id"] is None
    lib.set_glossary([])
    result = svc.translate(did, **args)
    assert len(prompts) == 4 and "初次" in str(prompts[-1])
    assert result["translations"] == ["译句"] * 3
    assert result["glossary_snapshot"][0]["target"] == "初次"
    assert "private-key" not in args["checkpoint_path"].read_text()


def test_targeted_and_bundle(tmp_path):
    calls = []
    lib, did, svc, args = setup(tmp_path, lambda r: (calls.append(r), response("改"))[1])
    bundle = export_bundle(lib, did)
    version = import_result(
        lib,
        {
            k: bundle[k]
            for k in ("bundle_id", "schema_version", "document_id", "revision_id", "base_version_id")
        }
        | {"producer": "Agent", "translations": ["  一", "二", "三"]},
    )
    new = svc.translate(did, base_version_id=version["id"], segment_indices=[1], **args)
    assert len(calls) == 1 and new["translations"] == ["  一", "改", "三"]
    with pytest.raises(ConflictError):
        svc.translate(did, base_version_id=version["id"], segment_indices=[0], **args)


@pytest.mark.parametrize("bad", ["", "两\n段", "<think>内容</think>", '{"translation":"译文"}'])
def test_bad_output_bounded(tmp_path, bad):
    calls = []
    lib, did, svc, args = setup(tmp_path, lambda r: (calls.append(r), response(bad))[1])
    with pytest.raises(StudioError):
        svc.translate(did, **args)
    assert 1 <= len(calls) <= 3 and lib.get_document(did)["current_version_id"] is None


def test_revision_changes_during_call(tmp_path):
    def handler(r):
        lib.ingest(dict(SOURCE, text="变"))
        return response("译")

    lib, did, svc, args = setup(tmp_path, handler)
    with pytest.raises(ConflictError):
        svc.translate(did, **args)
    assert lib.get_document(did)["current_version_id"] is None


def test_manual_edit_after_published_checkpoint_conflicts(tmp_path):
    lib, did, svc, args = setup(tmp_path, lambda r: response("译"))
    published = svc.translate(did, **args)
    assert svc.translate(did, **args)["id"] == published["id"]
    manual = lib.edit(did, 0, "人工修订", published["id"])
    with pytest.raises(ConflictError):
        svc.translate(did, **args)
    assert lib.get_document(did)["current_version_id"] == manual["id"]


def test_model_api_inline_brackets_are_valid_prose(tmp_path):
    _lib, did, svc, args = setup(tmp_path, lambda r: response("[注] 一行正文"))
    assert svc.translate(did, **args)["translations"][0] == "[注] 一行正文"


@pytest.mark.parametrize("indices", [[], [3], [-1], [1, 1], [True]])
def test_invalid_targeted_indices_make_no_call(tmp_path, indices):
    _lib, did, svc, args = setup(tmp_path, lambda _: pytest.fail("unexpected API call"))
    with pytest.raises(StudioError):
        svc.translate(did, segment_indices=indices, **args)


def test_explicit_null_base_and_invalid_agent_result(tmp_path):
    lib, did, svc, args = setup(tmp_path, lambda _: pytest.fail("unexpected API call"))
    bundle = export_bundle(lib, did)
    result = {
        k: bundle[k] for k in ("bundle_id", "schema_version", "document_id", "revision_id", "base_version_id")
    }
    result.update(producer="Agent", translations=["甲", "乙", "丙"])
    for bad in (dict(result, translations=["不全"]), dict(result, producer={"run_id": "forged"})):
        with pytest.raises(StudioError):
            import_result(lib, bad)
    version = import_result(lib, result)
    with pytest.raises(ConflictError):
        svc.translate(did, base_version_id=None, **args)
    assert lib.get_document(did)["current_version_id"] == version["id"]


def test_agent_result_uses_specific_issued_glossary(tmp_path):
    lib, did, svc, args = setup(tmp_path, lambda _: pytest.fail("unexpected HTTP"))

    def glossary(value):
        return lib.set_glossary([{"scope": "global", "source": "甲", "target": value}])

    frozen = glossary("一")
    first = export_bundle(lib, did)
    glossary("二")
    second = export_bundle(lib, did)
    assert first["bundle_id"] != second["bundle_id"] and first["revision_id"] == second["revision_id"]
    result = {
        k: first[k] for k in ("bundle_id", "schema_version", "document_id", "revision_id", "base_version_id")
    }
    result.update(producer="Agent", translations=["甲", "乙", "丙"])
    for bad in (
        {k: v for k, v in result.items() if k != "bundle_id"},
        dict(result, bundle_id="a" * 64),
        dict(result, revision_id="a" * 64),
    ):
        with pytest.raises(StudioError):
            import_result(lib, bad)
    assert import_result(lib, result)["glossary_snapshot"] == frozen
