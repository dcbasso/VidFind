"""Upscaling: estado dos motores, escolha automática, plano e comando ffmpeg."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shared import edits, upscaling as up  # noqa: E402

CPU = {"nvidia": False, "name": "", "vram_gb": 0}
RTX = {"nvidia": True, "name": "RTX 3060", "vram_gb": 11.8}


def _status(hw, disabled=()):
    return {e["id"]: e["status"] for e in up.catalog(hw, disabled)}


def test_status_follows_hardware():
    cpu, rtx = _status(CPU), _status(RTX)
    assert cpu["lanczos"] == rtx["lanczos"] == "ready"
    assert cpu["seedvr2"] == "needs_gpu" and rtx["seedvr2"] == "coming_soon"      # 12 GB informados como 11,8
    assert cpu["realesrgan"] == "coming_soon"                                     # roda em CPU
    assert _status({**RTX, "vram_gb": 8})["seedvr2"] == "low_vram"
    assert _status(RTX, ["realesrgan"])["realesrgan"] == "disabled_admin"


def test_auto_and_explicit_choice():
    for hw in (CPU, RTX):
        assert up.resolve(None, "auto", "real", hw, []) == "lanczos"
    assert up.resolve("seedvr2", "auto", "real", RTX, []) is None      # ainda não executa
    assert up.resolve("lanczos", "auto", "drawing", CPU, []) == "lanczos"


def test_auto_prefers_ai_only_with_gpu(monkeypatch):
    for key in ("realesrgan", "realesrgan_anime", "seedvr2"):
        monkeypatch.setitem(up.ENGINES, key, {**up.ENGINES[key], "implemented": True})
    assert up.resolve(None, "auto", "real", RTX, []) == "realesrgan"           # SeedVR2 só se pedir
    assert up.resolve(None, "auto", "drawing", RTX, []) == "realesrgan_anime"
    assert up.resolve(None, "auto", "real", CPU, []) == "lanczos"              # IA na CPU só se pedir
    assert up.resolve("realesrgan", "auto", "real", CPU, []) == "realesrgan"
    assert up.resolve(None, "seedvr2", "real", RTX, []) == "seedvr2"           # padrão do admin
    assert up.resolve(None, "seedvr2", "drawing", RTX, []) == "realesrgan_anime"
    assert up.resolve(None, "seedvr2", "real", CPU, []) == "lanczos"           # padrão indisponível


def test_plan_and_command():
    op = {"op": "upscale", "engine": "lanczos", "height": 2160, "sharpen": True}
    plan = edits.validate_plan({"ops": [op]}, 10.0)
    assert plan["ops"] == [op]
    for bad in ({**op, "height": 5000}, {**op, "engine": "x; rm -rf /"}):
        with pytest.raises(edits.EditError):
            edits.validate_plan({"ops": [bad]}, 10.0)
    graph = edits.build_ffmpeg("a.mp4", "b.mp4", [(0, 10)], True, None, "s.srt", upscale=op)
    graph = graph[graph.index("-filter_complex") + 1]
    assert "2160" in graph and graph.index("unsharp") < graph.index("subtitles")
    vert = " ".join(edits.build_ffmpeg("a.mp4", "b.mp4", [(0, 10)], True, "crop", upscale=op))
    assert "scale=2160:3840" in vert


def test_source_side():
    assert up.source_side(1920, 1080) == 1080 and up.source_side(1080, 1920) == 1080
    assert up.source_side(1920, 1080, "crop") == 607
