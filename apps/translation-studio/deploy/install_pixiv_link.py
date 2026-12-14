"""为仅当前用户安装 Pixiv 同步器。用户未提交任务时不访问 Pixiv。"""

import argparse
import os
import plistlib
import subprocess
import sys
import tempfile
from pathlib import Path

LABEL = "dev.paperbridge.translation-pixiv"


def save(path, data, mode):
    if path.is_symlink():
        raise ValueError("拒绝覆盖符号链接。")
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as temp:
        os.fchmod(temp.fileno(),mode)
        temp.write(data)
    os.replace(temp.name,path)


def stage(home, python, ssh):
    root=home/"Library/Application Support/PaperbridgeTranslation/Pixiv"
    if root.parent.is_symlink() or root.is_symlink() or ssh.is_symlink() or ssh.name!="vps_ssh.sh":
        raise ValueError("无效安装目录或连接脚本。")
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    root.chmod(0o700)
    worker=root/"pixiv_link.py"
    save(worker,Path(__file__).with_name(worker.name).read_bytes(),0o600)
    save(root/"vps_ssh.sh",ssh.read_bytes(),0o700)
    plist=home/"Library/LaunchAgents"/(LABEL+".plist")
    plist.parent.mkdir(parents=True,exist_ok=True)
    spec={"Label":LABEL,"RunAtLoad":True,"StartInterval":120,"ProcessType":"Background",
          "ProgramArguments":[str(python),"-I",str(worker)],"WorkingDirectory":str(root),
          "EnvironmentVariables":{"PATH":"/usr/bin:/bin:/usr/sbin:/sbin"},"Umask":0o077}
    save(plist,plistlib.dumps(spec),0o600)
    return plist


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--ssh",type=Path)
    parser.add_argument("--python",type=Path)
    parser.add_argument("--copy-existing",action="store_true",help="下次接单时在 Mac 内复制一份已有的本机配置")
    parser.add_argument("--remove",action="store_true")
    args=parser.parse_args()
    if sys.platform!="darwin":
        parser.error("仅支持 Mac。")
    domain="gui/"+str(os.getuid())
    name=domain+"/"+LABEL
    plist=Path.home()/"Library/LaunchAgents"/(LABEL+".plist")
    loaded=subprocess.run(["launchctl","print",name],capture_output=True).returncode==0
    if args.remove:
        if loaded:
            subprocess.run(["launchctl","bootout",name],check=True)
        plist.unlink(missing_ok=True)
        return
    if not args.python or not args.python.is_absolute() or not args.ssh:
        parser.error("请指定 --python 和 --ssh。")
    subprocess.run([str(args.python),"-I","-c","import pixivpy3"],check=True,timeout=20)
    plist=stage(Path.home(),args.python,args.ssh)
    if args.copy_existing:
        folder=Path.home()/"Library/Application Support/PaperbridgeTranslation/Pixiv"
        if not (folder/"pixiv-config.json").exists():
            save(folder/"copy-once",b"requested\n",0o600)
    if not loaded:
        subprocess.run(["launchctl","bootstrap",domain,str(plist)],check=True)
    print("已加载本机 Pixiv 接单器。")


if __name__=="__main__":
    main()
