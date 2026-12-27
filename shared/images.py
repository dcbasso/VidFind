# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Imagens do acervo: validação, ficha técnica, metadados da foto (EXIF) e miniatura.

Só o `web` usa este módulo (precisa do Pillow, importado dentro das funções). A ficha é gravada na hora do envio,
na mesma tabela dos vídeos, então o worker não precisa abrir imagens."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from shared import tech

# extensão -> formato que o conteúdo precisa ter. SVG fica de fora: pode levar script.
_FORMATS = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP", ".gif": "GIF"}
_CODEC = {"JPEG": "mjpeg", "PNG": "png", "WEBP": "webp", "GIF": "gif"}
_ORIENTATION = 0x0112


class ImageError(ValueError):
    """Código de erro da API."""


def _open(path: Path):
    from PIL import Image
    try:
        # MPO (foto de celular com duas imagens) sai do próprio leitor de JPEG: pedir "MPO" aqui quebra PNG e WebP
        img = Image.open(path, formats=sorted(set(_FORMATS.values())))
    except Exception as e:
        raise ImageError("image_invalid") from e
    if (img.format or "").replace("MPO", "JPEG") != _FORMATS.get(Path(path).suffix.lower()):
        img.close()
        raise ImageError("image_invalid")          # conteúdo que não bate com a extensão
    return img


def _size(img) -> tuple[int, int]:
    """Largura e altura como a foto aparece (celular grava deitado e marca a rotação)."""
    w, h = img.size
    return (h, w) if img.getexif().get(_ORIENTATION) in (5, 6, 7, 8) else (w, h)


def probe(path: Path) -> dict:
    """Valida o arquivo e devolve o mesmo formato do ffprobe, para gravar a ficha técnica."""
    with _open(path) as img:
        try:
            img.verify()
        except Exception as e:
            raise ImageError("image_invalid") from e
    with _open(path) as img:
        width, height = _size(img)
        fmt = _FORMATS[Path(path).suffix.lower()]
    return {"format": {"format_name": fmt.lower(), "format_long_name": fmt, "size": str(Path(path).stat().st_size)},
            "streams": [{"codec_type": "video", "codec_name": _CODEC[fmt], "width": width, "height": height}]}


def register(video_id: int, path: Path, data: dict, db_path: str | None = None) -> None:
    st = Path(path).stat()
    tech.save(video_id, str(path), st.st_size, st.st_mtime, data, db_path=db_path)


def _number(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _degrees(values, ref) -> float | None:
    try:
        d, m, s = (float(v) for v in values)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    out = d + m / 60 + s / 3600
    return round(-out if ref in ("S", "W") else out, 6)


def _text(value) -> str:
    if isinstance(value, bytes):
        value = value.decode("utf-8", "ignore")
    return str(value or "").replace("\x00", "").strip()[:200]


def info(path: Path) -> dict:
    """Dimensões, modo de cor e o que a câmera gravou. Campo ausente ou ilegível fica de fora."""
    with _open(path) as img:
        width, height = _size(img)
        out = {"format": _FORMATS[Path(path).suffix.lower()], "width": width, "height": height, "mode": img.mode,
               "animated": bool(getattr(img, "is_animated", False) and img.format != "MPO"),
               "size": Path(path).stat().st_size, "exif": {}, "gps": None}
        try:
            exif = img.getexif()
            sub, gps = exif.get_ifd(0x8769), exif.get_ifd(0x8825)
        except Exception:
            return out
    shot = {"taken": _text(sub.get(0x9003) or exif.get(0x0132)), "make": _text(exif.get(0x010F)),
            "model": _text(exif.get(0x0110)), "lens": _text(sub.get(0xA434)), "software": _text(exif.get(0x0131)),
            "artist": _text(exif.get(0x013B)), "copyright": _text(exif.get(0x8298)),
            "description": _text(exif.get(0x010E))}
    exposure, aperture = _number(sub.get(0x829A)), _number(sub.get(0x829D))
    focal, iso = _number(sub.get(0x920A)), sub.get(0x8827)
    if exposure:
        shot["exposure"] = f"1/{round(1 / exposure)} s" if exposure < 1 else f"{exposure:g} s"
    if aperture:
        shot["aperture"] = f"f/{aperture:g}"
    if focal:
        shot["focal"] = f"{focal:g} mm"
    if iso:
        shot["iso"] = _text(iso[0] if isinstance(iso, tuple) else iso)
    out["exif"] = {k: v for k, v in shot.items() if v}
    lat, lon = _degrees(gps.get(2), gps.get(1)), _degrees(gps.get(4), gps.get(3))
    if lat is not None and lon is not None and (lat or lon):
        out["gps"] = {"lat": lat, "lon": lon}
    return out


def thumbnail(src: str, dst: Path, width: int) -> bool:
    from PIL import Image, ImageOps
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(suffix=".jpg", dir=dst.parent)
    os.close(fd)
    try:
        with _open(Path(src)) as img:
            img.draft("RGB", (width, width))           # JPEG grande: decodifica já reduzido
            shot = ImageOps.exif_transpose(img)
            shot.thumbnail((width, width))
            if shot.mode != "RGB":                     # transparência vira fundo branco
                flat = Image.new("RGB", shot.size, "white")
                rgba = shot.convert("RGBA")
                flat.paste(rgba, mask=rgba.getchannel("A"))
                shot = flat
            shot.save(tmp, "JPEG", quality=85)
        os.replace(tmp, dst)
        return True
    except Exception:
        return False
    finally:
        Path(tmp).unlink(missing_ok=True)
