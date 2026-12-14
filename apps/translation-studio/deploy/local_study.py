"""本机的选区精读。命令、模型、任务类型与指令固定，不接受外部地址。"""
import json
import hashlib
import sys
import os
import subprocess
import time
import select
from pathlib import Path

REMOTE="cd ~/paperbridge && docker compose exec -T translation python -m studio.reading_session"


def respond(folder,task,key,generate):
    selection=task.get("selection")
    if (not isinstance(selection,dict) or set(selection)!={"选区","前文","后文"} or
            not all(isinstance(s,str) for s in selection.values()) or
            not 1<=len(selection["选区"])<=1200 or max(len(selection["前文"]),len(selection["后文"]))>120):
        return {"error":"invalid"}
    meter=folder/"recent.json"
    now=time.time()
    recent=[t for t in json.loads(meter.read_text()) if t>now-86400] if meter.is_file() else []
    if len(recent)>=80:
        return {"error":"quota"}
    temp=folder/"recent.tmp"
    temp.write_text(json.dumps(recent+[now]))
    os.replace(temp,meter)
    try:
        return {"answer":generate(key,selection)}
    except Exception as error:
        if "额度" in str(error):
            return {"error":"quota"}
        if "权限" in str(error):
            return {"error":"auth"}
        return {"error":"generation"}


def run(folder):
    sys.path.insert(0,str(folder))
    from studio.reading_model import generate,MODEL,PROMPT
    version=hashlib.sha256(json.dumps([MODEL,PROMPT],ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
    credential=folder/"openai"
    if credential.is_symlink() or credential.stat().st_mode & 0o077:
        return 1
    key=credential.read_text(encoding="ascii").strip()
    if not key.startswith("sk-proj-"):
        return 1
    ssh=subprocess.Popen([str(folder/"vps_ssh.sh"),REMOTE],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    try:
        ssh.stdin.write((version+"\n").encode())
        ssh.stdin.flush()
        while select.select([ssh.stdout],[],[],1900)[0]:
            raw=ssh.stdout.readline(30000)
            if not raw:
                break
            task=json.loads(raw)
            result=respond(folder,task,key,generate)
            result["ticket"]=task["ticket"]
            ssh.stdin.write((json.dumps(result,ensure_ascii=False)+"\n").encode())
            ssh.stdin.flush()
        return ssh.wait(timeout=5)
    finally:
        if ssh.poll() is None:
            ssh.terminate()


if __name__=="__main__":
    os.umask(0o077)
    try:
        sys.exit(run(Path(__file__).resolve().parent))
    except Exception:
        sys.exit(1)
