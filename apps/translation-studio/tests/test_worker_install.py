import importlib.util
import plistlib
from pathlib import Path

import pytest


def load_installer():
    path = Path(__file__).resolve().parents[1] / "deploy/install_codex_worker.py"
    spec = importlib.util.spec_from_file_location("installer", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_agent_installation_only_copies_pinned_files(tmp_path):
    installer = load_installer()
    source = tmp_path / "source"
    source.mkdir()
    worker = source / "codex_worker.py"
    worker.write_text("print('ok')")
    ssh = source / "vps_ssh.sh"
    ssh.write_text("#!/bin/sh")
    (source / "credentials").write_text("not-copied")
    folder, plist = installer.stage(tmp_path, worker, ssh)
    assert {p.name for p in folder.iterdir()} == {"codex_worker.py", "vps_ssh.sh"}
    descriptor = plistlib.loads(plist.read_bytes())
    assert descriptor["ProgramArguments"] == ["/usr/bin/python3", "-I", str(folder / worker.name)]
    second = plistlib.loads(plist.with_name(installer.LABEL + ".second.plist").read_bytes())
    assert second == dict(descriptor, Label=installer.LABEL + ".second")
    assert descriptor["StartInterval"] == 60
    assert set(descriptor["EnvironmentVariables"]) == {"PATH"}
    assert folder.stat().st_mode & 0o777 == 0o700
    assert plist.stat().st_mode & 0o777 == 0o600
    original = tmp_path/"untouched"
    original.write_text("original")
    (folder/worker.name).unlink()
    (folder/worker.name).symlink_to(original)
    with pytest.raises(ValueError):
        installer.stage(tmp_path, worker, ssh)
    assert original.read_text()=="original"
