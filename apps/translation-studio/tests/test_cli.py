import os
import subprocess
import sys
from pathlib import Path

from studio.library import Library


def run_studio(tmp_path, *arguments, **config):
    env = {key: value for key, value in os.environ.items() if not key.startswith("STUDIO_")}
    env.update(STUDIO_DATA_DIR=str(tmp_path / "demo"), **config)
    return subprocess.run(
        [sys.executable, "-B", "-m", "studio", *arguments],
        cwd=Path(__file__).resolve().parents[1], env=env, check=False, capture_output=True, text=True,
    )


def test_demo_is_opt_in_and_refuses_to_reuse_a_data_root(tmp_path):
    setup = run_studio(tmp_path, "demo")
    assert setup.returncode == 0, setup.stderr
    library = Library(tmp_path / "demo")
    summaries = library.list_documents()
    assert len(summaries) >= 2
    examples = [library.get_document(document["id"]) for document in summaries]
    assert all(example["metadata"]["synthetic"] for example in examples)
    assert any(example["current_version_id"] and example["segments"][0]["text"] for example in examples)
    second = run_studio(tmp_path, "demo")
    assert second.returncode != 0
    assert library.list_documents() == summaries


def test_worker_once_requires_the_access_secret_and_can_open_an_empty_queue(tmp_path):
    missing_secret = run_studio(tmp_path, "worker", "--once")
    assert missing_secret.returncode != 0
    assert "STUDIO_ACCESS_TOKEN" in missing_secret.stderr
    assert not (tmp_path / "demo").exists()
    empty = run_studio(tmp_path, "worker", "--once", STUDIO_ACCESS_TOKEN="synthetic-cli-key")
    assert empty.returncode == 0, empty.stderr
    assert (tmp_path / "demo" / "runtime.sqlite3").is_file()
