"""Version the public Studio shell independently of private API data."""

import base64
import hashlib
import json
from pathlib import Path

from fastapi import FastAPI, Response


def register_shell(app: FastAPI, web_root: Path) -> None:
    """Bind the worker to one snapshot of the packaged shell."""
    script = (web_root / "sw.js").read_text(encoding="utf-8")
    assets = {}
    for path in sorted(web_root.iterdir()):
        if path.name == "index.html":
            url = "./"
        elif path.name in {"reader.webmanifest", "book.svg"} or (path.suffix in {".css", ".js"} and path.name != "sw.js"):
            url = f"assets/{path.name}"
        else:
            continue
        digest = hashlib.sha256(path.read_bytes()).digest()
        assets[url] = "sha256-" + base64.b64encode(digest).decode("ascii")
    version = hashlib.sha256((json.dumps(assets) + script).encode()).hexdigest()
    manifest = json.dumps({"version": version, "assets": assets})
    source = f"const SHELL = {manifest};\n{script}"

    @app.get("/sw.js", include_in_schema=False)
    def service_worker() -> Response:
        return Response(source, media_type="text/javascript", headers={"Cache-Control": "no-store"})
