"""为当前 Mac 登录用户安装个人精读器。项目凭据只保存在本机。"""
import argparse
import os
import plistlib
import subprocess
import sys
import tempfile
from pathlib import Path

LABEL="dev.paperbridge.translation-study"


def put(path,data,mode=0o600):
    if path.is_symlink():
        raise ValueError("无效文件路径。")
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        os.fchmod(f.fileno(),mode)
        f.write(data)
    os.replace(f.name,path)


def stage(home,python,ssh):
    root=home/"Library/Application Support/PaperbridgeTranslation/Study"
    plist=home/"Library/LaunchAgents"/(LABEL+".plist")
    if (any(p.is_symlink() for p in (root,root.parent,root/"studio",root/"openai",ssh,plist.parent))
            or ssh.name!="vps_ssh.sh" or not python.is_absolute()):
        raise ValueError("无效安装位置。")
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    root.chmod(0o700)
    key=os.environ.get("OPENAI_API_KEY","").strip()
    if not key.startswith("sk-proj-") or not 40<=len(key)<1024 or not key.isascii() or not key.isprintable():
        raise ValueError("当前环境缺少有效的 OpenAI 项目密钥。")
    target=root/"openai"
    if target.exists() and target.read_text().strip()!=key:
        raise ValueError("本机精读器已绑定另一个项目。")
    source=Path(__file__).resolve().parent
    (root/"studio").mkdir(mode=0o700,exist_ok=True)
    put(root/"studio/__init__.py",b"")
    for name in ("errors.py","reading_model.py"):
        put(root/"studio"/name,(source.parent/"studio"/name).read_bytes())
    put(root/"local_study.py",(source/"local_study.py").read_bytes())
    put(root/"vps_ssh.sh",ssh.read_bytes(),0o700)
    put(target,key.encode("ascii"))
    plist.parent.mkdir(parents=True,exist_ok=True)
    spec={"Label":LABEL,"RunAtLoad":True,"StartInterval":30,"ProcessType":"Background",
          "ProgramArguments":[str(python),"-I",str(root/"local_study.py")],
          "WorkingDirectory":str(root),"EnvironmentVariables":{"PATH":"/usr/bin:/bin:/usr/sbin:/sbin","TZ":"UTC"},
          "Umask":0o077}
    put(plist,plistlib.dumps(spec))
    return root,plist


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--ssh",type=Path)
    parser.add_argument("--python",type=Path)
    parser.add_argument("--remove",action="store_true")
    args=parser.parse_args()
    if sys.platform!="darwin":
        parser.error("仅支持 Mac。")
    domain="gui/"+str(os.getuid())
    name=domain+"/"+LABEL
    loaded=subprocess.run(["launchctl","print",name],capture_output=True).returncode==0
    if args.remove:
        if loaded:
            subprocess.run(["launchctl","bootout",name],check=True)
        (Path.home()/"Library/LaunchAgents"/(LABEL+".plist")).unlink(missing_ok=True)
        root=Path.home()/"Library/Application Support/PaperbridgeTranslation/Study"
        if not (root.is_symlink() or root.parent.is_symlink()):
            (root/"openai").unlink(missing_ok=True)
        return
    if not args.python or not args.ssh:
        parser.error("请指定 --python 和 --ssh。")
    subprocess.run([str(args.python),"-I","-c","import httpx"],check=True,timeout=15)
    folder,plist=stage(Path.home(),args.python,args.ssh)
    if not loaded:
        subprocess.run(["launchctl","bootstrap",domain,str(plist)],check=True)
    print("已安装本机选区精读器。")


if __name__=="__main__":
    main()
