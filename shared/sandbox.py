# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Protocol of the skill script sandbox (stdlib only: the runner copies this file on its own).

Who talks: `web` writes a request to `<spool>/req/<id>.json`; the `skill-runner` container
(no network, no archive, no database) runs it and writes `<spool>/res/<id>.json`.
The runner does NOT mount the archive or SQLite: the script only sees the files of the request.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import time

SPOOL = os.environ.get("SANDBOX_SPOOL", "/spool")

# extension -> command. Only what the runner image has; the rest is "unsupported".
RUNNERS = {".py": ["python3", "-I", "-B"], ".sh": ["sh"]}

MAX_ARGS = 10
MAX_ARG_LEN = 200
DEFAULT_TIMEOUT = 20
MAX_TIMEOUT = 60
MAX_OUT = 20_000            # bytes of stdout/stderr returned
MAX_RESULT_FILES = 5
MAX_FILE_BYTES = 64_000     # per imported script
MAX_TOTAL_BYTES = 256_000   # all scripts of a skill
MAX_SCRIPTS = 20
MAX_INPUT_BYTES = 300_000
HEARTBEAT_MAX_AGE = 15

_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.\-/]*$")
_ID = re.compile(r"^[0-9a-f]{32}$")


class SandboxError(Exception):
    """Sandbox usage failure; `str(e)` is a stable code."""


def runnable(name: str) -> bool:
    return os.path.splitext(name)[1].lower() in RUNNERS


def safe_name(name) -> bool:
    return (isinstance(name, str) and len(name) <= 120 and bool(_NAME.match(name))
            and ".." not in name.split("/") and not name.endswith("/"))


def validate_request(req) -> dict:
    """Checks a request (used by BOTH sides). Returns the normalized request or raises SandboxError."""
    if not isinstance(req, dict) or not _ID.match(str(req.get("id", ""))):
        raise SandboxError("bad_request")
    files, inputs, args = req.get("files"), req.get("inputs") or {}, req.get("args") or []
    script = req.get("script")
    if not isinstance(files, dict) or not files or len(files) > MAX_SCRIPTS or not isinstance(inputs, dict):
        raise SandboxError("bad_files")
    total = 0
    for name, text in {**files, **inputs}.items():
        if not safe_name(name) or not isinstance(text, str):
            raise SandboxError("bad_files")
        total += len(text.encode("utf-8"))
    if total > MAX_TOTAL_BYTES + MAX_INPUT_BYTES:
        raise SandboxError("too_big")
    if set(files) & set(inputs):
        raise SandboxError("bad_files")
    if script not in files or not runnable(script):
        raise SandboxError("script_not_allowed")       # only scripts OF the skill, and of a supported type
    if not isinstance(args, list) or len(args) > MAX_ARGS or any(
            not isinstance(a, str) or len(a) > MAX_ARG_LEN or "\x00" in a for a in args):
        raise SandboxError("bad_args")
    try:
        timeout = int(req.get("timeout") or DEFAULT_TIMEOUT)
    except (TypeError, ValueError):
        raise SandboxError("bad_timeout")
    return {"id": req["id"], "script": script, "args": args, "files": files, "inputs": inputs,
            "timeout": max(1, min(timeout, MAX_TIMEOUT))}


# ── web side ─────────────────────────────────────────────────────────────────

def available(spool: str | None = None) -> bool:
    """Is the runner alive? (recent heartbeat). Without a runner, no skill with a script runs."""
    try:
        return time.time() - os.stat(os.path.join(spool or SPOOL, "heartbeat")).st_mtime < HEARTBEAT_MAX_AGE
    except OSError:
        return False


def run(script: str, args: list, files: dict, inputs: dict, timeout: int = DEFAULT_TIMEOUT,
        spool: str | None = None, poll: float = 0.2) -> dict:
    """Sends a request and waits for the result. Raises SandboxError('unavailable'|'timeout'|...)."""
    spool = spool or SPOOL
    if not available(spool):
        raise SandboxError("unavailable")
    req = validate_request({"id": secrets.token_hex(16), "script": script, "args": args,
                            "files": files, "inputs": inputs, "timeout": timeout})
    req_dir, res_dir = os.path.join(spool, "req"), os.path.join(spool, "res")
    tmp = os.path.join(req_dir, req["id"] + ".tmp")
    final, result = os.path.join(req_dir, req["id"] + ".json"), os.path.join(res_dir, req["id"] + ".json")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(req, f)
        os.replace(tmp, final)
    except OSError:
        raise SandboxError("unavailable")
    deadline = time.time() + req["timeout"] + 15
    while time.time() < deadline:
        if os.path.exists(result):
            try:
                with open(result, encoding="utf-8") as f:
                    res = json.load(f)
            except ValueError:
                time.sleep(poll)
                continue
            try:
                os.unlink(result)
            except OSError:
                pass
            return res
        time.sleep(poll)
    try:
        os.unlink(final)                  # nobody picked it up: do not leave the request for later
    except OSError:
        pass
    raise SandboxError("timeout")
