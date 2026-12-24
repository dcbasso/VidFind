# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Protocolo do sandbox de scripts de skills (só stdlib: o runner copia este arquivo sozinho).

Quem fala: o `web` grava um pedido em `<spool>/req/<id>.json`; o container `skill-runner`
(sem rede, sem o acervo, sem o banco) executa e grava `<spool>/res/<id>.json`.
O runner NÃO monta o acervo nem o SQLite: o script só enxerga os arquivos do pedido.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import time

SPOOL = os.environ.get("SANDBOX_SPOOL", "/spool")

# extensão -> comando. Só o que a imagem do runner tem; o resto fica "sem suporte".
RUNNERS = {".py": ["python3", "-I", "-B"], ".sh": ["sh"]}

MAX_ARGS = 10
MAX_ARG_LEN = 200
DEFAULT_TIMEOUT = 20
MAX_TIMEOUT = 60
MAX_OUT = 20_000            # bytes de stdout/stderr devolvidos
MAX_RESULT_FILES = 5
MAX_FILE_BYTES = 64_000     # por script importado
MAX_TOTAL_BYTES = 256_000   # todos os scripts de uma skill
MAX_SCRIPTS = 20
MAX_INPUT_BYTES = 300_000
HEARTBEAT_MAX_AGE = 15

_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.\-/]*$")
_ID = re.compile(r"^[0-9a-f]{32}$")


class SandboxError(Exception):
    """Falha de uso do sandbox; `str(e)` é um código estável."""


def runnable(name: str) -> bool:
    return os.path.splitext(name)[1].lower() in RUNNERS


def safe_name(name) -> bool:
    return (isinstance(name, str) and len(name) <= 120 and bool(_NAME.match(name))
            and ".." not in name.split("/") and not name.endswith("/"))


def validate_request(req) -> dict:
    """Confere um pedido (usado pelos DOIS lados). Devolve o pedido normalizado ou levanta SandboxError."""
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
        raise SandboxError("script_not_allowed")       # só scripts DA skill, e de tipo suportado
    if not isinstance(args, list) or len(args) > MAX_ARGS or any(
            not isinstance(a, str) or len(a) > MAX_ARG_LEN or "\x00" in a for a in args):
        raise SandboxError("bad_args")
    try:
        timeout = int(req.get("timeout") or DEFAULT_TIMEOUT)
    except (TypeError, ValueError):
        raise SandboxError("bad_timeout")
    return {"id": req["id"], "script": script, "args": args, "files": files, "inputs": inputs,
            "timeout": max(1, min(timeout, MAX_TIMEOUT))}


# ── lado web ─────────────────────────────────────────────────────────────────

def available(spool: str | None = None) -> bool:
    """O runner está vivo? (heartbeat recente). Sem runner, nenhuma skill com script roda."""
    try:
        return time.time() - os.stat(os.path.join(spool or SPOOL, "heartbeat")).st_mtime < HEARTBEAT_MAX_AGE
    except OSError:
        return False


def run(script: str, args: list, files: dict, inputs: dict, timeout: int = DEFAULT_TIMEOUT,
        spool: str | None = None, poll: float = 0.2) -> dict:
    """Envia um pedido e espera o resultado. Levanta SandboxError('unavailable'|'timeout'|...)."""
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
        os.unlink(final)                  # ninguém pegou: não deixa o pedido ficar para depois
    except OSError:
        pass
    raise SandboxError("timeout")
