"""Upscaling: estado dos motores, escolha automática, plano e comando ffmpeg."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shared import edits, upscaling as up  # noqa: E402

CPU = {"nvidia": False, "name": "", "vram_gb": 0}
RTX = {"nvidia": True, "name": "RTX 3060", "vram_gb": 11.8}


SERVICE = ("realesrgan", "realesrgan_anime", "realcugan")


def _status(hw, disabled=(), service=SERVICE):
    return {e["id"]: e["status"] for e in up.catalog(hw, disabled, service)}


def test_status_follows_hardware():
    cpu, rtx = _status(CPU), _status(RTX)
    assert cpu["lanczos"] == rtx["lanczos"] == "ready"
    assert cpu["seedvr2"] == "needs_gpu" and rtx["flashvsr"] == "coming_soon"      # 12 GB informados como 11,8
    assert cpu["realesrgan"] == "ready"                                           # roda em CPU
    assert _status(RTX, service=())["realesrgan"] == "not_installed"
    assert _status({**RTX, "vram_gb": 8})["seedvr2"] == "low_vram"
    assert _status(RTX, ["realesrgan"])["realesrgan"] == "disabled_admin"


def test_auto_and_explicit_choice():
    assert up.resolve(None, "auto", "real", CPU, [], SERVICE) == "lanczos"      # IA na CPU só se pedir
    assert up.resolve("realesrgan", "auto", "real", CPU, [], SERVICE) == "realesrgan"
    assert up.resolve(None, "auto", "real", RTX, [], SERVICE) == "realesrgan"
    assert up.resolve(None, "auto", "drawing", RTX, [], SERVICE) == "realesrgan_anime"
    assert up.resolve(None, "auto", "real", RTX, []) == "lanczos"               # serviço fora
    assert up.resolve("realesrgan", "auto", "real", RTX, []) is None
    assert up.resolve("flashvsr", "auto", "real", RTX, [], SERVICE) is None      # ainda não executa
    assert up.resolve(None, "realcugan", "drawing", CPU, [], SERVICE) == "realcugan"   # padrão do admin
    assert up.resolve(None, "realcugan", "real", CPU, [], SERVICE) == "lanczos"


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


def test_rtx_vsr_wins_for_real_video_but_not_for_drawings():
    service = [*SERVICE, "rtx_vsr", "seedvr2"]
    assert up.resolve("auto", "auto", "real", RTX, [], service) == "rtx_vsr"
    assert up.resolve("auto", "auto", "drawing", RTX, [], service) == "realesrgan_anime"
    assert up.resolve("seedvr2", "auto", "real", RTX, [], service) == "seedvr2"    # só a pedido


def test_8k_is_a_valid_target():
    op = {"op": "upscale", "engine": "lanczos", "height": 4320}
    plan = edits.validate_plan({"summary": "x", "ops": [op]}, 10.0)
    assert "4320" in " ".join(edits.build_ffmpeg("a.mp4", "b.mp4", [(0.0, 5.0)], True, upscale=plan["ops"][-1]))
