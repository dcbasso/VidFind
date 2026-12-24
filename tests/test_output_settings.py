"""Saída escolhida pela pessoa: codec, qualidade e áudio nos cortes; ajuste avulso nas conversões."""
import pytest

from shared import conversion, edits
from shared.db import resolve_conversions

CUT = [(0.0, 5.0)]


def graph_and_args(**kw):
    cmd = edits.build_ffmpeg("a.mp4", "b.mp4", CUT, True, **kw)
    return cmd[cmd.index("-filter_complex") + 1], " ".join(cmd)


def plan(output):
    return edits.validate_plan({"ops": [{"op": "output", **output}]}, 10.0)["ops"][0]


def test_output_op_is_validated_against_closed_lists():
    out = plan({"codec": "h265", "quality": "high", "audio_kbps": 320, "evil": "-vf x"})
    assert out["codec"] == "h265" and out["audio_kbps"] == 320 and "evil" not in out
    with pytest.raises(edits.EditError):
        plan({"codec": "h264; rm -rf /"})
    assert "output" not in edits.OPS


def test_chosen_output_drives_the_encoder():
    _, args = graph_and_args(output=plan({"codec": "h265", "crf": 20, "audio_kbps": 320}))
    assert "libx265" in args and "-crf 20" in args and "-b:a 320k" in args
    _, args = graph_and_args(output=plan({"codec": "h264"}), device="nvidia")
    assert "h264_nvenc" in args


def test_fps_is_reduced_but_never_increased():
    out = plan({"fps": 30})
    assert "fps=30" in graph_and_args(output=out, src_fps=59.94)[0]
    assert "fps=30" not in graph_and_args(output=out, src_fps=25.0)[0]


def test_defaults_and_lossless_intermediate_audio():
    assert "-crf 22" in graph_and_args()[1] and "-b:a 128k" in graph_and_args()[1]
    up = {"op": "upscale", "engine": "lanczos", "height": 1080, "sharpen": False}
    assert "-crf 19" in graph_and_args(upscale=up)[1] and "-b:a 256k" in graph_and_args(upscale=up)[1]
    assert "-c:a alac" in graph_and_args(prepare=True)[1]


def test_one_off_conversion_settings(tmp_path):
    db = str(tmp_path / "x.db")
    from shared.db import init_db
    init_db(db)
    item = {"name": "Só hoje", "spec": {"codec": "h265", "height": 1080, "audio_kbps": 320}}
    got = resolve_conversions([item], 1, db_path=db)
    assert got[0]["profile_id"] is None and got[0]["spec"]["audio_kbps"] == 320
    with pytest.raises(conversion.ConversionError):
        resolve_conversions([{"name": "x", "spec": {"codec": "av1"}}], 1, db_path=db)
