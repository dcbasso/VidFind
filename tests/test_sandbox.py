"""Skill sandbox (step 8): protocol, runner, script import, model loop and routes.

The real isolation (network, fs, uid, memory) is tested in tests/test_sandbox_container.py,
which starts the hardened container and only runs with Docker.
"""

from __future__ import annotations

import importlib
import io
import json
import os
import sys
import threading
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "web"))
sys.path.insert(0, str(REPO_ROOT / "sandbox"))

from shared import sandbox as proto  # noqa: E402
sys.modules["sandbox"] = proto      # in the container, shared/sandbox.py is copied as sandbox.py
import runner  # noqa: E402

RID = "a" * 32


def _req(**kw):
    base = {"id": RID, "script": "scripts/x.py", "args": [], "files": {"scripts/x.py": "print(1)"}, "inputs": {}}
    base.update(kw)
    return base


# ── protocol ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("patch,code", [
    ({"id": "../../etc/passwd"}, "bad_request"),
    ({"script": "scripts/other.py"}, "script_not_allowed"),                       # outside the skill
    ({"script": "scripts/x.js", "files": {"scripts/x.js": "1"}}, "script_not_allowed"),  # unsupported
    ({"files": {"../evil.py": "1"}, "script": "../evil.py"}, "bad_files"),
    ({"files": {"/abs.py": "1"}, "script": "/abs.py"}, "bad_files"),
    ({"files": {"a/../../b.py": "1"}, "script": "a/../../b.py"}, "bad_files"),
    ({"args": ["x"] * 11}, "bad_args"),
    ({"args": ["a\x00b"]}, "bad_args"),
    ({"args": [1]}, "bad_args"),
    ({"inputs": {"scripts/x.py": "sobrepoe"}}, "bad_files"),
    ({"files": {}}, "bad_files"),
])
def test_validate_rejects(patch, code):
    with pytest.raises(proto.SandboxError, match=code):
        proto.validate_request(_req(**patch))


def test_validate_clamps_timeout():
    assert proto.validate_request(_req(timeout=9999))["timeout"] == proto.MAX_TIMEOUT
    assert proto.validate_request(_req(timeout=0))["timeout"] == proto.DEFAULT_TIMEOUT


# ── runner (without dropping uid: runs as the test user) ─────────────────────

def _run(tmp_path, script, name="scripts/x.py", args=(), inputs=None, timeout=5, extra_files=None):
    files = {name: script, **(extra_files or {})}
    req = proto.validate_request(_req(script=name, files=files, args=list(args), inputs=inputs or {}, timeout=timeout))
    return runner.execute(req, work_root=tmp_path, drop=False)


def test_runs_script_with_args_and_inputs(tmp_path):
    r = _run(tmp_path, "import sys;print(sys.argv[1], open('transcript.txt').read().upper())",
             args=["ola"], inputs={"transcript.txt": "abc"})
    assert r["ok"] and r["stdout"].strip() == "ola ABC" and r["exit_code"] == 0
    assert not list(tmp_path.glob("*/")) or not [p for p in tmp_path.iterdir() if p.name != ".io"]   # folder deleted


def test_shell_script_gets_args_as_data_not_code(tmp_path):
    r = _run(tmp_path, 'echo "[$1]"', name="run.sh", args=["$(touch pwned); rm -rf /"])
    assert r["stdout"].strip() == "[$(touch pwned); rm -rf /]" and not (tmp_path / "pwned").exists()


def test_timeout_kills_and_reports(tmp_path):
    t0 = time.time()
    r = _run(tmp_path, "import time\nwhile True: time.sleep(0.1)", timeout=1)
    assert r["timed_out"] and not r["ok"] and time.time() - t0 < 6


def test_failure_and_stderr(tmp_path):
    r = _run(tmp_path, "import sys;sys.stderr.write('boom');sys.exit(3)")
    assert not r["ok"] and r["exit_code"] == 3 and r["stderr"] == "boom"


def test_output_is_capped(tmp_path):
    r = _run(tmp_path, "print('x' * 500000)")
    assert len(r["stdout"]) <= proto.MAX_OUT


def test_environment_is_minimal(tmp_path, monkeypatch):
    monkeypatch.setenv("MEILI_KEY", "segredo-xyz")
    r = _run(tmp_path, "import os,json;print(json.dumps(sorted(os.environ)))")
    keys = json.loads(r["stdout"])
    assert "MEILI_KEY" not in keys and set(keys) <= {"PATH", "HOME", "TMPDIR", "LANG", "PYTHONDONTWRITEBYTECODE"}


def test_created_files_returned_but_inputs_and_scripts_not(tmp_path):
    r = _run(tmp_path, "open('out.md','w').write('# oi')", inputs={"transcript.txt": "t"},
             extra_files={"scripts/lib.py": "x=1"})
    assert r["files"] == {"out.md": "# oi"}


def test_imports_sibling_module(tmp_path):
    r = _run(tmp_path, "import sys\nsys.path.insert(0,'scripts')\nimport lib\nprint(lib.X)",
             extra_files={"scripts/lib.py": "X=42"})
    assert r["stdout"].strip() == "42"


# ── protocol end to end (web ↔ runner) ───────────────────────────────────────

def test_spool_roundtrip(tmp_path):
    spool = tmp_path / "spool"; (spool / "req").mkdir(parents=True); (spool / "res").mkdir()
    assert not proto.available(str(spool))
    (spool / "heartbeat").touch()
    assert proto.available(str(spool))
    stop = threading.Event()

    def serve():
        while not stop.is_set():
            runner.serve_once(spool / "req", spool / "res", work_root=tmp_path / "w", drop=False)
            time.sleep(0.05)
    (tmp_path / "w").mkdir()
    th = threading.Thread(target=serve, daemon=True); th.start()
    try:
        r = proto.run("scripts/x.py", ["a"], {"scripts/x.py": "import sys;print(sys.argv[1])"}, {}, timeout=5, spool=str(spool))
        assert r["ok"] and r["stdout"].strip() == "a"
    finally:
        stop.set(); th.join(2)
    assert not list((spool / "res").glob("*.json")) and not list((spool / "req").glob("*"))


def test_run_without_runner_is_unavailable(tmp_path):
    with pytest.raises(proto.SandboxError, match="unavailable"):
        proto.run("scripts/x.py", [], {"scripts/x.py": "1"}, {}, spool=str(tmp_path))


def test_runner_rejects_hostile_request_file(tmp_path):
    req, res = tmp_path / "req", tmp_path / "res"; req.mkdir(); res.mkdir()
    (req / (RID + ".json")).write_text(json.dumps(_req(script="../../bin/sh", files={"../../bin/sh": "1"})))
    assert runner.serve_once(req, res, work_root=tmp_path, drop=False) == 0
    assert json.loads((res / (RID + ".json")).read_text())["error"] == "bad_files"


# ── zip import ───────────────────────────────────────────────────────────────

def _zip(files: dict) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, c in files.items():
            z.writestr(n, c)
    return b.getvalue()


SKILL_MD = "---\nname: Demo\ndescription: d\n---\n# Demo\nUse scripts/count.py\n"


def test_zip_keeps_runnable_scripts_only():
    from shared import skills
    p = skills.read_zip(_zip({"demo/SKILL.md": SKILL_MD, "demo/scripts/count.py": "print(1)",
                              "demo/scripts/run.sh": "echo 1", "demo/scripts/x.js": "1", "demo/notes.md": "n",
                              "demo/scripts/big.py": "x" * (proto.MAX_FILE_BYTES + 1)}))
    assert p["has_scripts"] and sorted(p["script_files"]) == ["scripts/count.py", "scripts/run.sh"]
    assert "scripts/x.js" in p["files"] and "scripts/big.py" in p["files"]      # listed, not executable


def test_zip_without_scripts_has_none():
    from shared import skills
    p = skills.read_zip(_zip({"SKILL.md": SKILL_MD, "ref.md": "r"}))
    assert not p["has_scripts"] and p["script_files"] == {}


# ── model loop ───────────────────────────────────────────────────────────────

def _call(name, args, cid="c1"):
    return SimpleNamespace(id=cid, function=SimpleNamespace(name=name, arguments=json.dumps(args)))


def _msg(content="", calls=None):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content, tool_calls=calls))])


SKILL = {"body": "# Demo", "script_files": {"scripts/count.py": "print(1)"}, "scripts": ["scripts/count.py"]}


def test_model_runs_script_and_result_is_data():
    from shared import skill_exec
    seen = []
    replies = [_msg(calls=[_call("run_script", {"script": "scripts/count.py", "args": ["a"]})]), _msg("pronto")]

    def run_fn(script, args, files, inputs):
        seen.append((script, args, sorted(inputs)))
        return {"ok": True, "exit_code": 0, "stdout": "42\n", "stderr": "", "files": {}}
    msgs = skill_exec.build_messages(SKILL, "v", "[00:01] oi", "x")
    ev = list(skill_exec.run_skill(lambda m, t: replies.pop(0), SKILL, msgs, "[00:01] oi", "x", run_fn=run_fn))
    assert ev[0][0] == "tool" and ev[-1] == ("final", "pronto")
    assert seen == [("scripts/count.py", ["a"], ["instruction.txt", "transcript.txt"])]
    assert "42" in [m for m in msgs if m["role"] == "tool"][0]["content"]
    assert "ISOLATED" in msgs[0]["content"] and "scripts/count.py" in msgs[0]["content"]


def test_model_that_skips_required_script_is_made_to_run_it():
    from shared import skill_exec
    skill = {**SKILL, "body": "Rode scripts/count.py e use a saída."}
    asked, replies = [], [_msg("1 fala, 147 palavras (inventado)"),
                          _msg(calls=[_call("run_script", {"script": "scripts/count.py"})]), _msg("52 falas")]

    def chat(m, t):
        asked.append(len(m)); return replies.pop(0)
    msgs = skill_exec.build_messages(skill, "v", "t")
    ev = list(skill_exec.run_skill(chat, skill, msgs, "t", "", run_fn=lambda *a, **k: {"ok": True, "exit_code": 0, "stdout": "52", "stderr": "", "files": {}}))
    assert [e[0] for e in ev] == ["tool", "final"] and ev[-1][1] == "52 falas"      # the made-up answer never gets out
    assert "did not run" in [m for m in msgs if m["role"] == "user"][-1]["content"]


def test_nudge_happens_once_then_gives_up_and_optional_scripts_are_not_forced():
    from shared import skill_exec
    skill = {**SKILL, "body": "Rode scripts/count.py"}
    replies = [_msg("a"), _msg("b")]
    ev = list(skill_exec.run_skill(lambda m, t: replies.pop(0), skill, skill_exec.build_messages(skill, "v", "t"), "t", "", run_fn=None))
    assert ev == [("final", "b")]                                                    # insisted once, then delivers
    loose = {**SKILL, "body": "Resuma o vídeo."}                                      # does not mention the script: nothing to force
    replies = [_msg("resumo")]
    assert list(skill_exec.run_skill(lambda m, t: replies.pop(0), loose, skill_exec.build_messages(loose, "v", "t"), "t", "", run_fn=None)) == [("final", "resumo")]


def test_model_cannot_run_unknown_tool_or_foreign_script():
    from shared import skill_exec
    replies = [_msg(calls=[_call("shell", {"cmd": "id"}, "a"), _call("run_script", {"script": "/bin/sh"}, "b")]), _msg("ok")]
    msgs = skill_exec.build_messages(SKILL, "v", "t")
    ev = list(skill_exec.run_skill(lambda m, t: replies.pop(0), SKILL, msgs, "t", "", run_fn=proto.run))
    tool_msgs = [m["content"] for m in msgs if m["role"] == "tool"]
    assert "desconhecida" in tool_msgs[0] and "script_not_allowed" in tool_msgs[1] or "unavailable" in tool_msgs[1]
    assert ev[-1] == ("final", "ok")


# ── routes ───────────────────────────────────────────────────────────────────

@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "vidfind.db"))
    monkeypatch.setenv("VIDEOS_PATH", str(tmp_path))
    monkeypatch.setenv("SRT_PATH", str(tmp_path))
    monkeypatch.setenv("SECRET_KEY", "test-secret-key")
    for k in ("ADMIN_EMAIL", "ADMIN_PASSWORD", "OLLAMA_URL", "OLLAMA_CHAT_MODEL"):
        monkeypatch.delenv(k, raising=False)
    import shared.db as db_mod
    import shared.ai as ai_mod
    import shared.rag as rag_mod
    import shared.skills as sk_mod
    import ai_routes, ask_routes, skill_routes, recipe_routes, edit_routes
    import app as web_app_mod
    for m in (db_mod, ai_mod, rag_mod, sk_mod, ai_routes, ask_routes, skill_routes, recipe_routes, edit_routes, web_app_mod):
        importlib.reload(m)
    web_app_mod.app.config["TESTING"] = True
    db_mod.create_user(email="root@x.com", name="Root", password="secretpassword", role="admin")
    db_mod.create_user(email="ed@x.com", name="Ed", password="secretpassword", role="editor")
    prov = db_mod.create_ai_provider("local", "ollama", "http://x:11434")
    db_mod.add_ai_model(prov["id"], "qwen2.5:7b")
    return web_app_mod, db_mod, skill_routes


def _login(app_, email):
    c = app_.app.test_client()
    assert c.post("/api/auth/login", json={"email": email, "password": "secretpassword"}).status_code == 200
    return c


def _import(c, files):
    r = c.post("/api/skills/import", data={"file": (io.BytesIO(_zip(files)), "s.zip")}, content_type="multipart/form-data")
    assert r.status_code == 201, r.get_json()
    return r.get_json()["skill"]


def test_activation_needs_confirmation_and_running_sandbox(env, monkeypatch):
    app_, db_mod, sr = env
    root = _login(app_, "root@x.com")
    s = _import(root, {"d/SKILL.md": SKILL_MD, "d/scripts/count.py": "print(1)"})
    assert s["scripts"] == ["scripts/count.py"] and "script_files" not in root.get("/api/skills/all").get_json()["skills"][0]
    assert root.get(f"/api/skills/{s['id']}").get_json()["skill"]["script_files"]["scripts/count.py"] == "print(1)"  # admin reviews the code
    assert root.patch(f"/api/skills/{s['id']}", json={"status": "active"}).get_json()["error"] == "confirm_scripts"
    monkeypatch.setattr(sr.sandbox, "available", lambda *a, **k: False)
    assert root.patch(f"/api/skills/{s['id']}", json={"status": "active", "confirm_scripts": True}).get_json()["error"] == "sandbox_unavailable"
    monkeypatch.setattr(sr.sandbox, "available", lambda *a, **k: True)
    assert root.patch(f"/api/skills/{s['id']}", json={"status": "active", "confirm_scripts": True}).status_code == 200
    assert root.get("/api/sandbox/status").get_json() == {"available": True}
    assert _login(app_, "ed@x.com").get("/api/sandbox/status").status_code == 403


def test_run_in_script_mode(env, monkeypatch):
    app_, db_mod, sr = env
    root = _login(app_, "root@x.com")
    s = _import(root, {"d/SKILL.md": SKILL_MD, "d/scripts/count.py": "print(1)"})
    monkeypatch.setattr(sr.sandbox, "available", lambda *a, **k: True)
    root.patch(f"/api/skills/{s['id']}", json={"status": "active", "confirm_scripts": True})
    monkeypatch.setattr(sr.rag, "fetch_transcript", lambda *a, **k: [{"start": 1, "text": "oi", "video_name": "v"}])
    replies = [_msg(calls=[_call("run_script", {"script": "scripts/count.py"})]), _msg("Resultado final")]
    monkeypatch.setattr(sr.ai, "chat", lambda *a, **k: replies.pop(0))
    monkeypatch.setattr(sr.skill_exec.sandbox, "run", lambda *a, **k: {"ok": True, "exit_code": 0, "stdout": "1", "stderr": "", "files": {}})
    ed = _login(app_, "ed@x.com")
    body = ed.post(f"/api/skills/{s['id']}/run", json={"video_path": "/v/a.mp4"}).get_data(as_text=True)
    assert "event: tool" in body and "run_script" in body and "Resultado final" in body and "event: done" in body
    # sandbox went down after activation: nothing is executed
    monkeypatch.setattr(sr.sandbox, "available", lambda *a, **k: False)
    assert ed.post(f"/api/skills/{s['id']}/run", json={"video_path": "/v/a.mp4"}).status_code == 503


def test_skill_without_runnable_scripts_still_runs_as_instructions(env, monkeypatch):
    app_, db_mod, sr = env
    root = _login(app_, "root@x.com")
    s = _import(root, {"d/SKILL.md": SKILL_MD, "d/scripts/tool.js": "1"})     # only .js: not executable
    assert s["has_scripts"] and s["scripts"] == []
    assert root.patch(f"/api/skills/{s['id']}", json={"status": "active", "confirm_scripts": True}).status_code == 200
