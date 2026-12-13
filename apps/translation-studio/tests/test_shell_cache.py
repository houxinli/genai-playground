import base64
import hashlib
import json
from pathlib import Path
from shutil import copyfile

from fastapi import FastAPI
from fastapi.testclient import TestClient


def worker(web: Path):
    from studio.shell_cache import register_shell

    app = FastAPI()
    register_shell(app, web)
    with TestClient(app) as client:
        response = client.get("/sw.js")
    assert response.status_code == 200
    assert "javascript" in response.headers["content-type"]
    assert response.headers["cache-control"] == "no-store"
    return json.loads(response.text.splitlines()[0].partition("=")[2].strip().removesuffix(";"))


def test_public_manifest_is_complete_and_versioned(tmp_path):
    web = Path(__file__).parents[1] / "studio/web"
    for filename in ("index.html", "app.js", "styles.css"):
        copyfile(web / filename, tmp_path / filename)
    (tmp_path / "sw.js").write_text("// worker")
    (tmp_path / "private.json").write_text("secret")
    first = worker(tmp_path)
    assert first == worker(tmp_path)
    assert set(first["assets"]) == {"./", "assets/app.js", "assets/styles.css"}

    for filename in ("index.html", "app.js", "styles.css", "new-module.js", "sw.js"):
        with (tmp_path / filename).open("a") as file:
            file.write("\n")
        updated = worker(tmp_path)
        assert updated["version"] != first["version"]
        first = updated
    assert "assets/new-module.js" in first["assets"]
    digest = hashlib.sha256((tmp_path / "app.js").read_bytes()).digest()
    assert first["assets"]["assets/app.js"] == "sha256-" + base64.b64encode(digest).decode()
