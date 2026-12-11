import hashlib
from xml.etree import ElementTree as ET
from zipfile import ZIP_STORED, ZipFile

import pytest

from studio.errors import StudioError
from studio.library import Library
from studio.packaging import PackageService


def document(lib, n):
    s = {"provider": "local", "creator_id": "test", "source_id": str(n), "title": f"章<{n}>", "text": "本文&"}
    d = lib.ingest(s)
    return s, d


def test_epub_order_digest_replay(tmp_path):
    lib = Library(tmp_path)
    svc = PackageService(lib, tmp_path)
    docs = [document(lib, n)[1] for n in (2, 1)]
    for d in docs:
        lib.publish(d["id"], d["revision_id"], ["译&"], expected_version_id=None, producer="test")
    args = ([d["id"] for d in docs], "bilingual", "epub", "书<&")
    m = svc.build(*args, package_id="a" * 64)
    p = svc.package_path(m["id"])
    assert hashlib.sha256(p.read_bytes()).hexdigest() == m["sha256"]
    with ZipFile(p) as z:
        assert z.infolist()[0].filename == "mimetype" and z.infolist()[0].compress_type == ZIP_STORED
        assert z.read("mimetype") == b"application/epub+zip"
        xmls = {
            name: ET.fromstring(z.read(name))
            for name in z.namelist()
            if name.endswith((".opf", ".xml", ".xhtml"))
        }
        opf = next(v for k, v in xmls.items() if k.endswith(".opf"))
        assert len(opf.findall(".//{*}itemref")) == 2
        nav = next(v for k, v in xmls.items() if k.endswith("nav.xhtml"))
        assert [a.text for a in nav.findall(".//{*}a")] == ["章<2>", "章<1>"]
    assert svc.list_packages() == [m] and svc.build(*args, package_id=m["id"]) == m
    with pytest.raises(StudioError):
        svc.build(args[0], "zh", "txt", "其他", package_id=m["id"])


def test_untranslated_stale_or_empty_rejected(tmp_path):
    lib = Library(tmp_path)
    svc = PackageService(lib, tmp_path)
    s, d = document(lib, 1)
    for ids in ([], [d["id"]]):
        with pytest.raises(StudioError):
            svc.build(ids, "zh", "txt", "标题")
    lib.publish(d["id"], d["revision_id"], ["一"], expected_version_id=None, producer="test")
    lib.ingest(dict(s, text="二"))
    with pytest.raises(StudioError):
        svc.build([d["id"]], "zh", "txt", "标题")


def test_package_directories_and_files_refuse_symlinks(tmp_path):
    root = tmp_path / "studio"
    outside = tmp_path / "historical"
    outside.mkdir()
    lib = Library(root)
    _source, doc = document(lib, 1)
    lib.publish(doc["id"], doc["revision_id"], ["甲"], expected_version_id=None, producer="test")
    svc = PackageService(lib, root)
    (root / "packages").symlink_to(outside, target_is_directory=True)
    with pytest.raises(StudioError):
        svc.build([doc["id"]], "zh", "txt", "合成")
    assert list(outside.iterdir()) == []
    (root / "packages").unlink()
    manifest = svc.build([doc["id"]], "zh", "txt", "合成")
    path = svc.package_path(manifest["id"])
    path.unlink()
    path.symlink_to(outside / "absent")
    with pytest.raises(StudioError):
        svc.package_path(manifest["id"])


def test_imported_title_used_in_chapter(tmp_path):
    lib = Library(tmp_path)
    source, doc = document(lib, 1)
    entry = {
        "revision_id": "r",
        "translations": ["译"],
        "parent_version_id": None,
        "created_at": "2025-01-01T00:00:00Z",
        "legacy": {"version_id": "v", "metadata_translations": {"metadata.title": "旧章标题"}},
    }
    lib.import_legacy_history({"r": source}, [entry], latest_revision_id="r", current_version_id="v")
    svc = PackageService(lib, tmp_path)
    manifest = svc.build([doc["id"]], "zh", "txt", "合成书")
    assert "旧章标题" in svc.package_path(manifest["id"]).read_text()
