from pathlib import Path

import pytest


@pytest.fixture
def library(tmp_path: Path):
    from studio.library import Library

    return Library(tmp_path / "studio")


@pytest.fixture
def source() -> dict:
    return {
        "provider": "pixiv",
        "creator_id": "10",
        "source_id": "20",
        "title": "小さな物語",
        "text": "最初の行。\r\n\r\n二番目の行。\r\n",
        "metadata": {"collection": "synthetic"},
    }
