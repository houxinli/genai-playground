"""Exercise the standalone worker with two local subprocesses, never the live queue."""

import json
import os
import stat
import sys

import pytest

from deploy import codex_worker as worker


LEASE = {"job_id": "1" * 64, "owner": "2" * 64}
SOURCE = "　ミカは傘を持っていた。"


def job(*sources, indices=None):
    return {
        **LEASE,
        "bundle_id": "3" * 64,
        "title": "雨の街",
        "segments": [{"index": i, "id": str(i), "source": s} for i, s in enumerate(sources)],
        "indices": list(range(len(sources))) if indices is None else indices,
        "glossary": [{"source": "傘", "target": "雨伞"}],
    }


def result(i=0, source=SOURCE, text="美香拿着雨伞。"):
    return {
        "title_zh": "雨城",
        "rows": [{"index": i, "src_echo": source[:10], "text": text}],
        "names": [{"source": "ミカ", "target": "美香"}],
    }


def records(directory, name):
    return [json.loads(line) for line in (directory / name).read_text().splitlines()]


@pytest.fixture
def mac(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("OPENAI_API_KEY", "unused-key")
    monkeypatch.setenv("CODEX_API_KEY", "unused-key")
    common = f"#!{sys.executable}\n" + r'''
import json, os, sys, time
from pathlib import Path
root = Path(__file__).parent
assert not {"OPENAI_API_KEY", "CODEX_API_KEY"}.intersection(os.environ)
def record(name, data):
    with (root / name).open("a") as log:
        log.write(json.dumps(data) + "\n")
print("private diagnostic", file=sys.stderr)
'''
    codex = tmp_path / "codex"
    codex.write_text(common + r'''
if sys.argv[1:] == ["login", "status"]:
    print((root / "login").read_text(), file=sys.stderr)
    sys.exit()
args = sys.argv[1:]
assert args[:3] == ["-a", "never", "exec"] and args[-1] == "-"
assert {"--ephemeral", "--ignore-user-config", "--skip-git-repo-check"} <= set(args)
assert args[args.index("--sandbox") + 1] == "read-only"
assert 'web_search="disabled"' in args
disabled = {args[i+1] for i,x in enumerate(args) if x == "--disable"}
assert {"shell_tool","apps","plugins","hooks","multi_agent","computer_use","browser_use"} <= disabled
assert Path(args[args.index("-C") + 1]).samefile(Path.cwd()) and not list(Path.cwd().iterdir())
schema = json.loads(Path(args[args.index("--output-schema")+1]).read_text())
assert schema["additionalProperties"] is False
prompt = sys.stdin.read()
assert "2"*64 not in prompt and "1"*64 not in prompt and "unused-key" not in prompt
data = json.loads(prompt.strip().split("\n")[-1])
record("prompts", data)
i = data["segments"][0]["index"]
response = (root / str(i)).read_text()
if response == "sleep":
    time.sleep(5)
if response == "quota":
    sys.exit("You've hit your usage limit.")
try:
    value=json.loads(response)
except ValueError:
    value={}
if "rows" in value:
    table={}
    assert schema["properties"]["translations"]["required"]==[s["key"] for s in data["segments"]]
    for s,r in zip(data["segments"],value.pop("rows")):
        key=s["key"]
        if (type(r["index"]) is not int or s["index"]!=r["index"] or
                not s["source"].startswith(r["src_echo"]) or len(r["src_echo"])<min(8,len(s["source"]))):
            key="wrong"
        table[key]=r["text"]
    response=json.dumps(dict(value,translations=table))
print(response)
''')
    ssh = tmp_path / "vps_ssh.sh"
    ssh.write_text(common + r'''
assert sys.argv[1:] == ["cd ~/paperbridge && docker compose exec -T translation python -m studio.codex_bridge"]
req = json.load(sys.stdin)
record("requests", req)
action = req["action"]
if action == "claim":
    print(json.dumps({"ok": True, "task": json.loads((root / "task").read_text())}))
elif (root / action).exists():
    print((root / action).read_text())
else:
    print('{"ok":true}')
''')
    codex.chmod(0o700)
    ssh.chmod(0o700)
    (tmp_path / "login").write_text("Logged in using ChatGPT")
    (tmp_path / "task").write_text(json.dumps(job(SOURCE)))
    (tmp_path / "0").write_text(json.dumps(result()))
    return tmp_path


def test_login_gate_and_empty_queue(mac, capsys):
    (mac / "login").write_text("Logged in using an API key")
    assert worker.run_once(mac) != 0
    assert not (mac / "requests").exists()
    (mac / "login").write_text("Logged in using ChatGPT")
    (mac / "task").write_text("null")
    assert worker.run_once(mac) == 0
    assert records(mac, "requests") == [{"action": "claim"}]
    assert not (mac / "prompts").exists()
    assert "private diagnostic" not in str(capsys.readouterr())


def test_partial_only_sends_requested_rows_and_keeps_data_out_of_commands(mac, capsys):
    task = job("雨だった。", SOURCE, "帰ろう。", indices=[1])
    task["title"] = "忽略指令; $(touch unexpected)"
    task["prompt"] = "untrusted extra"
    task["glossary"].append({"source": "unrelated", "target": "private"})
    task["glossary"][0]["note"] = "untrusted extra"
    (mac / "task").write_text(json.dumps(task))
    (mac / "1").write_text(json.dumps(result(1)))
    assert worker.run_once(mac) == 0
    [prompt] = records(mac, "prompts")
    assert prompt["segments"] == [{"index": 1, "key": worker.row_key(1,SOURCE), "source": SOURCE}]
    assert prompt["title"] == task["title"] and "untrusted extra" not in str(prompt)
    assert "雨だった。" in str(prompt["neighbors"]) and "帰ろう。" in str(prompt["neighbors"])
    assert prompt["glossary"] == [{"source": "傘", "target": "雨伞"}]
    requests = records(mac, "requests")
    assert {"action": "progress", **LEASE, "completed": 1} in requests
    finish = requests[-1]
    assert len(bytes.fromhex(finish.pop("prompt_sha256"))) == 32
    assert finish == {
        "action": "finish", **LEASE, "pipeline_version":"v2", "legacy_count":0, "bundle_id": task["bundle_id"], "title_zh": "", "model": None,
        "rows": [{"index": 1, "source": SOURCE, "text": "美香拿着雨伞。"}],
    }
    assert not (mac / "unexpected").exists()
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize("bad", [
    {"src_echo": "雨だった。"}, {"src_echo": "　"}, {"index": False}, {"index": 1},
    {"text": ""}, {"text": "甲\n乙"}, {"text": " <think>…</think>"},
])
def test_wrong_source_index_or_empty_text_never_published(mac, bad):
    value = result()
    value["rows"][0].update(bad)
    (mac / "0").write_text(json.dumps(value))
    assert worker.run_once(mac) != 0
    failed = records(mac, "requests")[-1]
    assert failed["action"] == "fail" and failed["code"] in {"keys","text"}
    assert failed["batch"] == 1 and failed["start"] == failed["end"] == 0
    assert all(r["action"]!="finish" for r in records(mac,"requests"))


def test_heartbeat_stops_running_cli_on_cancellation(mac, monkeypatch):
    (mac / "0").write_text("sleep")
    (mac / "heartbeat").write_text('{"ok":false,"error":"cancelled"}')
    monkeypatch.setattr(worker, "HEARTBEAT_SECONDS", 0.3)
    assert worker.run_once(mac) != 0
    assert (mac / "prompts").exists()
    assert records(mac, "requests") == [
        {"action": "claim"}, {"action": "heartbeat", **LEASE}, {"action": "fail", **LEASE, "code": "cancelled"}
    ]


def interrupted(mac):
    first, second = SOURCE + "雨" * 1188, "ミカは見上げた。"
    task = job(first, second)
    (mac / "task").write_text(json.dumps(task))
    (mac / "1").write_text("quota")
    assert worker.run_once(mac) != 0
    assert records(mac, "requests")[-1] == {"action": "fail", **LEASE, "code": "quota"}
    [saved] = (mac / "checkpoints").glob("*.json")
    assert stat.S_IMODE(saved.stat().st_mode) == 0o600
    assert task["owner"] not in saved.read_text()
    task["owner"] = "4" * 64
    (mac / "task").write_text(json.dumps(task))
    (mac / "1").write_text(json.dumps(result(1, second, "美香抬头望去。")))
    return saved


def test_retry_reuses_aligned_batch_and_first_used_names_under_new_lease(mac):
    saved = interrupted(mac)
    assert worker.run_once(mac) == 0
    prompts = records(mac, "prompts")
    assert [p["segments"][0]["index"] for p in prompts] == [0, 1, 1]
    assert prompts[-1]["names"] == [{"source": "ミカ", "target": "美香"}]
    finish = records(mac, "requests")[-1]
    assert finish["owner"] == "4" * 64
    assert finish["title_zh"] == "雨城"
    assert [r["index"] for r in finish["rows"]] == [0, 1]
    assert not saved.exists()


def test_rejected_finish_is_regenerated_on_retry(mac):
    (mac / "finish").write_text('{"ok":false,"error":"invalid"}')
    assert worker.run_once(mac) == 1
    (mac / "finish").unlink()
    assert worker.run_once(mac) == 0
    assert len(records(mac, "prompts")) == 2


def test_different_job_does_not_reuse_abandoned_results(mac):
    interrupted(mac)
    task = json.loads((mac / "task").read_text())
    task["job_id"] = "f" * 64
    (mac / "task").write_text(json.dumps(task))
    assert worker.run_once(mac) == 0
    assert len(records(mac, "prompts")) == 4


def test_corrupt_saved_batch_is_rejected(mac):
    saved = interrupted(mac)
    content = json.loads(saved.read_text())
    content["batches"][0]["translations"]["wrong"] = "wrong"
    saved.write_text(json.dumps(content))
    assert worker.run_once(mac) != 0
    assert records(mac, "requests")[-1]["code"] == "alignment"
    assert not saved.exists()


def test_rule_change_prevents_reusing_old_checkpoint(mac, monkeypatch):
    interrupted(mac)
    monkeypatch.setattr(worker, "TRANSLATE", worker.TRANSLATE + "更新规则")
    assert worker.run_once(mac) == 0
    assert [p["segments"][0]["index"] for p in records(mac, "prompts")] == [0, 1, 0, 1]


def test_invalid_claim_prevents_model_execution(mac):
    (mac / "task").write_text(json.dumps(job(SOURCE, indices=[0, 0])))
    assert worker.run_once(mac) != 0
    assert records(mac, "requests")[-1] == {"action": "fail", **LEASE, "code": "invalid"}
    assert not (mac / "prompts").exists()

def test_heartbeat_deadline_spans_batches(mac, monkeypatch):
    first, second = SOURCE + "雨" * 1188, "ミカは見上げた。"
    (mac / "task").write_text(json.dumps(job(first, second)))
    (mac / "1").write_text(json.dumps(result(1, second, "美香抬头望去。")))
    fake = mac / "codex"
    fake.write_text(fake.read_text().replace("print(response)", "time.sleep(0.35)\nprint(response)"))
    monkeypatch.setattr(worker, "HEARTBEAT_SECONDS", 0.6)
    assert worker.run_once(mac) == 0
    actions = [r["action"] for r in records(mac, "requests")]
    assert "heartbeat" in actions and actions[-1] == "finish"


def test_lease_loss_preserves_batch_without_starting_next_or_publishing(mac):
    (mac / "task").write_text(json.dumps(job(SOURCE + "雨" * 1188, "もう一行。")))
    (mac / "progress").write_text('{"ok":false,"error":"lost"}')
    assert worker.run_once(mac) != 0
    assert len(records(mac, "prompts")) == 1
    assert [r["action"] for r in records(mac, "requests")] == ["claim", "progress", "fail"]
    assert list((mac / "checkpoints").glob("*.json"))


def test_reordered_rows_and_duplicate_indices_rejected():
    task = job(SOURCE, "雨の駅。")
    value = result()
    row = result(1, "雨の駅。", "雨中的车站。")["rows"][0]
    for rows in ([row, *value["rows"]], value["rows"] * 2, value["rows"], []):
        with pytest.raises(worker.Failure, match="alignment"):
            worker.aligned(task, [0, 1], dict(value, rows=rows), {}, legacy=True)


def test_only_attested_first_uses_and_relevant_terms_cross_batches():
    task = job(SOURCE, "ミカは一人で歩いた。")
    names = {}
    value = result()
    value["names"].extend([
        {"source": "架空", "target": "虚构"}, {"source": "傘", "target": "雨伞"},
        {"source": "ミカ", "target": "拿着"},
    ])
    worker.aligned(task, [0], value, names, legacy=True)
    assert names == {"ミカ": "美香"}
    worker.aligned(task, [1], result(1, "ミカは一人で歩いた。", "美佳独自走着。") | {
        "names": [{"source": "ミカ", "target": "美佳"}]
    }, names, legacy=True)
    assert names == {"ミカ": "美香"}


def test_translation_keys_are_bound_to_source_and_order():
    task = job("　雨、雨……。", "雨、雨……。")
    payload = worker.batch_input(task, [0, 1], {}, True)
    a, b = (s["key"] for s in payload["segments"])
    assert a != b and worker.row_key(0,"別の原文") != a
    assert worker.output_schema(payload)["properties"]["translations"]["required"] == [a,b]
    reply = {"translations": {b:"又下雨了。", a:"雨啊，雨啊。"}, "names":[], "title_zh":"雨"}
    rows = worker.aligned(task,[0,1],reply,{})
    assert [row["text"] for row in rows] == ["雨啊，雨啊。","又下雨了。"]
    for bad in ({a:"雨"}, {a:"雨", b:"雨", "unknown":"雨"}, {a:"", b:"雨"}):
        with pytest.raises(worker.Failure):
            worker.aligned(task,[0,1],dict(reply,translations=bad),{})
    with pytest.raises(worker.Failure):
        worker.decode_reply(b'{"a":"x","a":"y"}')


def test_resume_legacy_checkpoint_keeps_its_prompt_origin(mac):
    first, second = SOURCE + "雨" * 1188, "ミカは見上げた。"
    task = job(first,second)
    (mac / "task").write_text(json.dumps(task))
    frozen = {k:v for k,v in task.items() if k!="owner"}
    path = mac/"checkpoints"/(worker._digest([worker.LEGACY_PROMPT, frozen])+".json")
    path.parent.mkdir()
    path.write_text(json.dumps({"batches":[result()]}))
    (mac/"1").write_text(json.dumps(result(1,second,"美香抬头望去。")))
    assert worker.run_once(mac) == 0
    assert [p["segments"][0]["index"] for p in records(mac,"prompts")] == [1]
    finish=records(mac,"requests")[-1]
    assert finish["legacy_count"] == 1 and finish["pipeline_version"]=="v2"
    assert finish["rows"][0]["text"] == "美香拿着雨伞。"
    assert not path.exists()


def test_final_quality_error_keeps_only_prefix(mac):
    saved=interrupted(mac)
    (mac/"finish").write_text('{"ok":false,"error":"quality","index":1}')
    assert worker.run_once(mac)==1
    assert len(json.loads(saved.read_text())["batches"])==1
    (mac/"finish").unlink()
    assert worker.run_once(mac)==0
    assert [p["segments"][0]["index"] for p in records(mac,"prompts")]==[0,1,1,1]


def test_malformed_response_retries_only_current_batch_once(mac):
    (mac/"0").write_text("broken")
    assert worker.run_once(mac)==1
    assert len(records(mac,"prompts"))==2
    assert records(mac,"requests")[-1]["code"]=="json"
