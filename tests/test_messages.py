"""Server messages (shared/messages.py) and their translation on the screen (web/static/i18n.js)."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from shared.messages import MESSAGES, message

ROOT = Path(__file__).resolve().parents[1]
I18N = ROOT / "web" / "static" / "i18n.js"
node = pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")


def _run(script: str):
    prelude = (
        "global.window = global;"
        "global.localStorage = { v: {}, getItem(k) { return this.v[k] || null }, setItem(k, v) { this.v[k] = v } };"
        "global.document = { documentElement: { setAttribute() {} }, querySelectorAll: () => [] };"
        f"require({json.dumps(str(I18N))});"
    )
    out = subprocess.run(["node", "-e", prelude + script], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def _fields(template: str) -> list[str]:
    return sorted(re.findall(r"\{(\w+)\}", template))


@node
def test_every_message_is_in_the_three_languages():
    keys = [f"srv.{code}" for code in MESSAGES]
    got = _run(
        "const out = {};"
        "for (const l of ['pt','en','es']) { VFI18N.setLang(l);"
        f" out[l] = {json.dumps(keys)}.map(k => VFI18N.t(k)); }}"
        "console.log(JSON.stringify(out));"
    )
    assert got["en"] == list(MESSAGES.values())
    for lang in ("pt", "es"):
        for key, en, text in zip(keys, got["en"], got[lang]):
            assert text != key, f"{key} is missing in {lang}"
            assert _fields(text) == _fields(en), f"{key}: placeholders differ in {lang}"


@node
def test_screen_translates_server_messages():
    texts = [
        message("nothing_left"),
        message("nothing_to_upscale", side=1080, height=720),
        message("upscale_failed", error=message("up_read_image")),
        message("ffmpeg_convert", label="Converting (Mobile)", rc=1, tail="x $& y\nsecond line"),
        message("nothing_left") + " | " + message("conversion_empty"),
        "some tool output: nothing matches this",
        "nada sobrou depois de remover os silêncios",       # stored before the messages were in English
    ]
    pt, en = _run(
        f"const texts = {json.dumps(texts)};"
        "const out = ['pt','en'].map(l => { VFI18N.setLang(l); return texts.map(x => VFI18N.serverText(x)); });"
        "console.log(JSON.stringify(out));"
    )
    assert en == texts
    assert pt[0] == "nada sobrou depois de remover os silêncios"
    assert pt[1] == "o vídeo já tem 1080p: não há o que ampliar para 720p"
    assert pt[2] == "a ampliação por IA falhou: ffmpeg não leu a imagem"
    assert pt[3].startswith("ffmpeg falhou na conversão Convertendo (Mobile) (rc=1): x $& y\nsecond line")
    assert pt[4] == pt[0] + " | a conversão saiu vazia: o original pode estar corrompido"
    assert pt[5:] == texts[5:]


def test_upscaler_repeats_the_catalog_text():
    """The upscaler image does not ship `shared`, so its messages are literals."""
    source = (ROOT / "upscaler" / "upscaler.py").read_text(encoding="utf-8")
    for code, template in MESSAGES.items():
        if code.startswith("up_"):
            for piece in re.split(r"\{\w+\}", template):
                assert piece.strip(" ()") in source, f"{code}: {piece!r} not found in upscaler.py"
