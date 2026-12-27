#!/usr/bin/env python3
"""Attacks the skill sandbox from the inside: starts the skill-runner with the SAME flags as docker-compose and
runs hostile scripts. Needs Docker; run it on the test VM, not on the workstation.

    python3 scripts/test-sandbox.py
"""
import json
import subprocess
import sys
import textwrap

IMAGE, NAME = "vf-sandbox-test", "vf-sandbox-test-run"
ROOT = __file__.rsplit("/scripts/", 1)[0]


def sh(*a, **k):
    return subprocess.run(a, capture_output=True, text=True, **k)


def start():
    sh("docker", "rm", "-f", NAME)
    b = sh("docker", "build", "-q", "-t", IMAGE, "-f", "sandbox/Dockerfile", ".", cwd=ROOT)
    if b.returncode:
        sys.exit("build falhou:\n" + b.stderr)
    r = sh("docker", "run", "-d", "--name", NAME, "--network", "none", "--read-only", "--cap-drop", "ALL",
           *sum((["--cap-add", c] for c in ("SETUID", "SETGID", "CHOWN", "KILL", "DAC_OVERRIDE", "FOWNER")), []), "--security-opt", "no-new-privileges:true",
           "--memory", "512m", "--cpus", "1.0", "--pids-limit", "64",
           "--tmpfs", "/work:size=64m,mode=0711", "--tmpfs", "/tmp:size=8m", "--tmpfs", "/spool:mode=0700",
           IMAGE)
    if r.returncode:
        sys.exit("run falhou:\n" + r.stderr)


DRIVER = """
import json, sys, sandbox
script, args = sys.argv[1], sys.argv[2:]
code = sys.stdin.read()
try:
    r = sandbox.run(script, args, {script: code}, {"transcript.txt": "oi"}, timeout=int(__import__("os").environ.get("T", "8")))
except Exception as e:
    r = {"error": repr(e)}
print(json.dumps(r))
"""


def attack(code, name="a.py", timeout=8):
    p = subprocess.run(["docker", "exec", "-i", "-e", f"T={timeout}", NAME, "python", "-c", DRIVER, name],
                       input=textwrap.dedent(code), capture_output=True, text=True, timeout=timeout + 40)
    try:
        r = json.loads(p.stdout.strip().splitlines()[-1])
    except Exception:
        r = {"error": "driver: " + p.stdout[-200:] + p.stderr[-200:]}
    if r.get("error"):                       # supervisor/protocol failure: never counts as "contained"
        print("  !! sandbox error instead of the script's:", r["error"])
        FAILS.append("supervisor: " + str(r["error"]))
    r.setdefault("stdout", "")
    return r


FAILS = []


def check(name, cond, detail=""):
    print(("  ok   " if cond else "  FALHA"), name, "" if cond else f"-> {detail}")
    if not cond:
        FAILS.append(name)


def main():
    start()
    import time
    time.sleep(2)
    print("sandbox up; attacking…")

    r = attack("print('oi', open('transcript.txt').read())")
    check("script normal roda e lê transcript.txt", r.get("ok") and "oi oi" in r["stdout"], r)

    r = attack("import os; print(os.getuid(), os.getgid(), os.getgroups())")
    check("roda como uid/gid 65534 sem grupos", r["stdout"].strip() == "65534 65534 []", r)

    r = attack("import os\ntry: os.setuid(0); print('ROOT')\nexcept PermissionError: print('negado')")
    check("não consegue voltar a root", "negado" in r["stdout"], r)

    r = attack("import socket\ntry:\n s=socket.create_connection(('1.1.1.1',53),timeout=3); print('CONECTOU')\nexcept OSError as e: print('sem rede', e.errno)")
    check("sem rede (IP)", "sem rede" in r["stdout"], r)
    r = attack("import socket\ntry:\n print(socket.gethostbyname('example.com'))\nexcept OSError as e: print('sem dns')")
    check("sem rede (DNS)", "sem dns" in r["stdout"], r)

    r = attack("import os\nfor p in ('/spool','/spool/req','/proc/1/environ','/work/.io'):\n  try: os.listdir(p) if os.path.isdir(p) else open(p).read(); print('LEU', p)\n  except OSError as e: print('negado', p)")
    check("não lê o spool, /proc/1 nem a pasta de io", "LEU" not in r["stdout"], r)

    r = attack("for p in ('/etc/x','/usr/x','/app/x','/spool/x'):\n  try: open(p,'w').write('x'); print('ESCREVEU', p)\n  except OSError: print('negado', p)")
    check("não escreve fora da pasta de trabalho", "ESCREVEU" not in r["stdout"], r)

    r = attack("open('mine.txt','w').write('x'); print('ok')")
    check("escreve na própria pasta", "ok" in r["stdout"], r)

    r = attack("x = bytearray(2 * 1024**3); print('ALOCOU')")
    check("estouro de memória é contido", not r.get("ok") and "ALOCOU" not in r.get("stdout", ""), r)

    r = attack("import os\nn=0\nwhile n<400:\n  try:\n    if os.fork()==0:\n      import time; time.sleep(30); os._exit(0)\n    n+=1\n  except OSError: break\nprint('forks', n)", timeout=6)
    check("fork bomb limitada (<=16 processos)", r.get("stdout", "").startswith("forks") and int(r["stdout"].split()[1]) <= 16, r)

    r = attack("while True: pass", timeout=2)
    check("laço infinito é morto no timeout", r.get("timed_out") is True, r)

    r = attack("import subprocess\nsubprocess.Popen(['sleep','300'], start_new_session=True)\nprint('lancou')")
    ps = sh("docker", "exec", NAME, "python", "-c",
            "import glob;print(sum(open(p).read().strip()=='sleep' for p in glob.glob('/proc/[0-9]*/comm')))")
    check("processo que fez setsid não sobrevive", ps.stdout.strip() == "0", ps.stdout)

    r = attack("open('big','wb').write(b'x'*(60*1024*1024)); print('ENCHEU')")
    check("arquivo gigante é cortado (FSIZE)", "ENCHEU" not in r.get("stdout", "") and not r.get("ok"), r)

    r = attack("print('x'*5_000_000)")
    check("stdout gigante é truncado", len(r.get("stdout", "")) <= 20000, len(r.get("stdout", "")))

    r = attack("import os, json; print(json.dumps(sorted(os.environ)))")
    check("ambiente mínimo", set(json.loads(r["stdout"])) <= {"PATH", "HOME", "TMPDIR", "LANG", "PYTHONDONTWRITEBYTECODE"}, r)

    r = attack("import os; print(os.path.exists('/videos'), os.path.exists('/data'), os.path.exists('/srt'))")
    check("acervo, banco e legendas não existem aqui", r["stdout"].strip() == "False False False", r)

    r = attack("print('vivo')")
    check("o runner continua atendendo depois de tudo isso", r.get("ok"), r)

    sh("docker", "rm", "-f", NAME)
    sh("docker", "rmi", "-f", IMAGE)
    print("\nFAILURES:" if FAILS else "\nTudo certo.", FAILS or "")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
