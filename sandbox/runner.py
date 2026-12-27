# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Sandbox runner: runs scripts of imported skills, one at a time, as confined as possible.

Layers (the container is also hardened in docker-compose: no network, read-only fs,
capabilities only for the supervisor, memory/CPU/pid limits):
  - the archive and the database are NOT mounted here; the script only sees the files of the request;
  - the script runs as uid 65534 (nobody), without groups, in its own folder on a tmpfs;
  - rlimits: CPU, memory, processes, file size, descriptors; wall-clock timeout;
  - minimal environment (no inherited variable); truncated stdout/stderr;
  - at the end, kills everything left of the script's uid (including whoever did setsid).
"""

from __future__ import annotations

import json
import os
import resource
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import sandbox as proto          # copied from shared/sandbox.py

SPOOL = Path(os.environ.get("SANDBOX_SPOOL", "/spool"))
WORK = Path(os.environ.get("SANDBOX_WORK", "/work"))
UID = GID = int(os.environ.get("SANDBOX_UID", "65534"))
MEM_BYTES = int(os.environ.get("SANDBOX_MEM_MB", "384")) * 1024 * 1024
STALE = 600


def _limits(timeout: int):
    def apply():
        os.setsid()
        resource.setrlimit(resource.RLIMIT_CPU, (timeout + 1, timeout + 2))
        resource.setrlimit(resource.RLIMIT_AS, (MEM_BYTES, MEM_BYTES))
        resource.setrlimit(resource.RLIMIT_NPROC, (16, 16))
        resource.setrlimit(resource.RLIMIT_FSIZE, (8 * 1024 * 1024, 8 * 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    return apply


def reap_uid(uid: int = UID) -> int:
    """Kills every process of the script's uid (survivors of setsid/daemonization)."""
    n = 0
    for p in Path("/proc").iterdir():
        if not p.name.isdigit():
            continue
        try:
            if p.stat().st_uid == uid:
                os.kill(int(p.name), signal.SIGKILL)
                n += 1
        except (OSError, ProcessLookupError):
            pass
    return n


def _write_tree(base: Path, files: dict) -> None:
    for name, text in files.items():
        dest = base / name
        dest.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
        dest.write_text(text, encoding="utf-8")
        dest.chmod(0o444)
        for d in dest.relative_to(base).parents:
            if str(d) != ".":
                (base / d).chmod(0o755)          # subfolders: owned by root, the script only reads


def _collect(work: Path, known: set) -> dict:
    out = {}
    for p in sorted(work.rglob("*")):
        rel = str(p.relative_to(work))
        if len(out) >= proto.MAX_RESULT_FILES or not p.is_file() or p.is_symlink() or rel in known:
            continue
        try:
            out[rel] = p.read_bytes()[: proto.MAX_OUT].decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
    return out


def execute(req: dict, work_root: Path = WORK, uid: int = UID, gid: int = GID, drop: bool = True) -> dict:
    """Runs ONE already validated request. `drop=False` only exists for testing without root."""
    t0 = time.monotonic()
    work = work_root / req["id"]
    io_dir = work_root / ".io"
    work.mkdir(mode=0o700, parents=True)
    io_dir.mkdir(mode=0o700, exist_ok=True)
    res = {"id": req["id"], "ok": False, "exit_code": None, "timed_out": False, "error": None,
           "stdout": "", "stderr": "", "files": {}}
    out_p, err_p = io_dir / (req["id"] + ".out"), io_dir / (req["id"] + ".err")
    try:
        _write_tree(work, req["files"])
        _write_tree(work, req["inputs"])
        if drop:
            os.chown(work, uid, gid)
        cmd = proto.RUNNERS[os.path.splitext(req["script"])[1].lower()] + [req["script"], *req["args"]]
        env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(work), "TMPDIR": str(work),
               "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"}
        kw = {"user": uid, "group": gid, "extra_groups": []} if drop else {}
        with open(out_p, "wb") as fo, open(err_p, "wb") as fe:
            proc = subprocess.Popen(cmd, cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=fo, stderr=fe,
                                    preexec_fn=_limits(req["timeout"]), close_fds=True, **kw)
            try:
                res["exit_code"] = proc.wait(timeout=req["timeout"])
            except subprocess.TimeoutExpired:
                res["timed_out"] = True
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except OSError:
                    proc.kill()
                proc.wait()
        res["ok"] = res["exit_code"] == 0 and not res["timed_out"]
        res["stdout"] = out_p.read_bytes()[: proto.MAX_OUT].decode("utf-8", "replace")
        res["stderr"] = err_p.read_bytes()[: proto.MAX_OUT].decode("utf-8", "replace")
        res["files"] = _collect(work, set(req["files"]) | set(req["inputs"]))
    except Exception as e:          # supervisor failure, never the script's
        res["error"] = type(e).__name__
    finally:
        if drop:
            reap_uid(uid)
        shutil.rmtree(work, ignore_errors=True)
        out_p.unlink(missing_ok=True)
        err_p.unlink(missing_ok=True)
    res["duration"] = round(time.monotonic() - t0, 2)
    return res


def _atomic_write(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, path)


def serve_once(req_dir: Path, res_dir: Path, **kw) -> int:
    """Serves the pending requests (one at a time). Returns how many."""
    n = 0
    for f in sorted(req_dir.glob("*.json")):
        try:
            raw = json.loads(f.read_text(encoding="utf-8"))
            req = proto.validate_request(raw)
        except (ValueError, OSError, proto.SandboxError) as e:
            f.unlink(missing_ok=True)
            rid = f.stem if proto._ID.match(f.stem) else None
            if rid:
                _atomic_write(res_dir / (rid + ".json"), {"id": rid, "ok": False, "error": str(e) or "bad_request",
                                                          "stdout": "", "stderr": "", "files": {}})
            continue
        f.unlink(missing_ok=True)
        _atomic_write(res_dir / (req["id"] + ".json"), execute(req, **kw))
        n += 1
    return n


def sweep(d: Path) -> None:
    now = time.time()
    for f in d.glob("*"):
        try:
            if now - f.stat().st_mtime > STALE:
                f.unlink()
        except OSError:
            pass


def main() -> None:
    req_dir, res_dir = SPOOL / "req", SPOOL / "res"
    for d in (req_dir, res_dir):
        d.mkdir(parents=True, exist_ok=True)
    SPOOL.chmod(0o700)              # the script's uid does not get in here
    WORK.chmod(0o711)
    print("skill-runner ready", flush=True)
    last_sweep = 0.0
    while True:
        (SPOOL / "heartbeat").touch()
        try:
            serve_once(req_dir, res_dir)
            if time.time() - last_sweep > 60:
                sweep(req_dir); sweep(res_dir); last_sweep = time.time()
        except Exception as e:      # the loop never dies because of one request
            print("error in the loop:", type(e).__name__, file=sys.stderr, flush=True)
        time.sleep(0.4)


if __name__ == "__main__":
    main()
