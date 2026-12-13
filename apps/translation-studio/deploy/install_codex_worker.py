"""安装或移除当前用户的 Paperbridge 翻译接单器，复用本机 Codex 登录和受信 SSH。"""
import argparse
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile

LABEL = "dev.paperbridge.translation-codex"
SLOTS = (LABEL, LABEL + ".second")
EXEC_PATH = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"


def _write(path: Path, data: bytes, mode: int) -> None:
    if path.is_symlink():
        raise ValueError("拒绝覆盖符号链接。")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        os.fchmod(temp.fileno(), mode)
        temp.write(data)
    os.replace(temp.name, path)


def stage(home: Path, worker: Path, ssh: Path):
    folder = home / "Library/Application Support/PaperbridgeTranslation"
    plist = home / "Library/LaunchAgents" / (LABEL + ".plist")
    if folder.is_symlink() or worker.is_symlink() or ssh.is_symlink():
        raise ValueError("安装文件或运行目录不能是符号链接。")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder.chmod(0o700)
    plist.parent.mkdir(parents=True, exist_ok=True)
    _write(folder / "codex_worker.py", worker.read_bytes(), 0o600)
    _write(folder / "vps_ssh.sh", ssh.read_bytes(), 0o700)
    spec = {"Label": LABEL, "RunAtLoad": True, "StartInterval": 60, "ProcessType": "Background",
            "ProgramArguments": ["/usr/bin/python3", "-I", str(folder / "codex_worker.py")],
            "EnvironmentVariables": {"PATH": EXEC_PATH}, "WorkingDirectory": str(folder), "Umask": 0o077}
    for label in SLOTS:
        spec["Label"] = label
        _write(plist.with_name(label + ".plist"), plistlib.dumps(spec), 0o600)
    return folder, plist


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ssh", type=Path, help="paperbridge/scripts/vps_ssh.sh")
    parser.add_argument("--remove", action="store_true")
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("本安装器需在 Mac 上运行。")
    domain = f"gui/{os.getuid()}"
    folder = Path.home() / "Library/Application Support/PaperbridgeTranslation"
    plist = Path.home() / "Library/LaunchAgents" / (LABEL + ".plist")
    if not args.remove:
        if not args.ssh or args.ssh.name != "vps_ssh.sh":
            parser.error("请指定 paperbridge 的 vps_ssh.sh。")
        cli = shutil.which("codex", path=EXEC_PATH)
        if not cli:
            parser.error("请先安装 Codex CLI。")
        login = subprocess.run([cli, "login", "status"], capture_output=True, timeout=15)
        if login.returncode or b"Logged in using ChatGPT" not in (login.stderr + login.stdout).splitlines():
            parser.error("本机 Codex 需要 ChatGPT 登录。")
        folder, plist = stage(Path.home(), Path(__file__).with_name("codex_worker.py"), args.ssh)
    for label in SLOTS:
        service = domain + "/" + label
        descriptor = plist.with_name(label + ".plist")
        loaded = subprocess.run(["launchctl", "print", service], capture_output=True).returncode == 0
        if args.remove:
            if loaded:
                subprocess.run(["launchctl", "bootout", service], check=True)
            descriptor.unlink(missing_ok=True)
        elif not loaded:
            # Existing jobs keep their lease. The next invocation uses the atomically staged script.
            subprocess.run(["launchctl", "bootstrap", domain, str(descriptor)], check=True)
    if args.remove:
        subprocess.run([str(folder / "vps_ssh.sh"),
                        "cd ~/paperbridge && docker compose exec -T translation python -m studio.codex_bridge"],
                       input=b'{"action":"unpair"}', check=True, timeout=45)
        return
    print("Codex 两个翻译接单器已加载。")


if __name__ == "__main__":
    main()
