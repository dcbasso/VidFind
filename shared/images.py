# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Archive images: validation, technical data, photo metadata (EXIF) and thumbnail.

Only `web` uses this module (it needs Pillow, imported inside the functions). The technical data is written at upload time,
in the same table as the videos, so the worker does not need to open images."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from shared import tech

# extension -> format the content must have. SVG is left out: it may carry script.
_FORMATS = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP", ".gif": "GIF"}
_CODEC = {"JPEG": "mjpeg", "PNG": "png", "WEBP": "webp", "GIF": "gif"}
_ORIENTATION = 0x0112


class ImageError(ValueError):
    """API error code."""


def _open(path: Path):
    from PIL import Image
    try:
        # MPO (phone photo with two images) comes out of the JPEG reader itself: asking for "MPO" here breaks PNG and WebP
        img = Image.open(path, formats=sorted(set(_FORMATS.values())))
    except Exception as e:
        raise ImageError("image_invalid") from e
    if (img.format or "").replace("MPO", "JPEG") != _FORMATS.get(Path(path).suffix.lower()):
        img.close()
        raise ImageError("image_invalid")          # content that does not match the extension
    return img


def _size(img) -> tuple[int, int]:
    """Width and height as the photo appears (phones record sideways and flag the rotation)."""
    w, h = img.size
    return (h, w) if img.getexif().get(_ORIENTATION) in (5, 6, 7, 8) else (w, h)


def probe(path: Path) -> dict:
    """Validates the file and returns the same format as ffprobe, to write the technical data."""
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
    """Dimensions, color mode and what the camera recorded. A missing or unreadable field is left out."""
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
            img.draft("RGB", (width, width))           # large JPEG: decode already reduced
            shot = ImageOps.exif_transpose(img)
            shot.thumbnail((width, width))
            if shot.mode != "RGB":                     # transparency becomes a white background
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


_TIFF_TAGS = (0x010E, 0x010F, 0x0110, 0x0131, 0x0132, 0x013B, 0x8298)    # description, camera, date, author, rights
_SAVE = {"jpg": "JPEG", "png": "PNG", "webp": "WEBP", "tiff": "TIFF", "avif": "AVIF"}
_QUALITY = {"high": 92, "balanced": 82, "economy": 65}
_AVIF_QUALITY = {"high": 80, "balanced": 65, "economy": 50}     # the AVIF scale is different


def output_formats() -> list[str]:
    from PIL import features
    return [f for f in _SAVE if f != "avif" or features.check("avif")]


def source_info(path: Path) -> dict:
    """What the converter needs to know about the original image."""
    data = info(path)
    return {"kind": "image", "ext": Path(path).suffix.lower().lstrip("."), "width": data["width"],
            "height": data["height"], "size": data["size"], "animated": data["animated"],
            "gps": bool(data["gps"]), "duration": 0.0, "tracks": []}


def convert(src: str, dst: str, spec: dict) -> None:
    """Writes `dst` in the format and size of `spec` (already validated). Animation comes out with the first frame only.

    Metadata only goes into the new file when requested: the image is rebuilt from the pixels, so
    XMP and comments (where there may also be location) never get through."""
    from PIL import Image, ImageOps
    with _open(Path(src)) as img:
        shot = ImageOps.exif_transpose(img)
        icc = img.info.get("icc_profile")
        exif = shot.getexif()
        kept = None
        if spec["meta"] != "none" and len(exif) and spec["fmt"] == "tiff":
            # Pillow's TIFF does not write the camera or GPS blocks: only the basic data goes
            flat = Image.Exif()
            flat.update({tag: exif[tag] for tag in _TIFF_TAGS if tag in exif})
            kept = flat.tobytes() if len(flat) else None
        elif spec["meta"] != "none" and len(exif):
            exif.get_ifd(0x8769)                        # loads the camera record before saving again
            if spec["meta"] == "nogps":
                exif.pop(0x8825, None)
            elif 0x8825 in exif:
                exif.get_ifd(0x8825)
            kept = exif.tobytes()

        fmt = spec["fmt"]
        alpha = shot.mode in ("RGBA", "LA", "PA") or "transparency" in shot.info
        if shot.mode == "CMYK":
            icc = None                                   # the CMYK color profile does not suit RGB
        if alpha and fmt != "jpg":
            shot = shot.convert("RGBA")
        elif alpha:
            rgba = shot.convert("RGBA")
            shot = Image.new("RGB", rgba.size, spec["bg"])
            shot.paste(rgba, mask=rgba.getchannel("A"))
        elif shot.mode not in ("RGB", "L"):
            shot = shot.convert("RGB")
        if spec["res"] != "orig":
            side = 0 if spec["res"] == "custom" else int(spec["res"])
            shot.thumbnail((spec["w"], spec["h"]) if not side else (side, side), Image.LANCZOS)
        clean = Image.frombytes(shot.mode, shot.size, shot.tobytes())

    options = {}
    if icc:
        options["icc_profile"] = icc
    if kept:
        options["exif"] = kept
    if fmt == "jpg":
        options.update(quality=_QUALITY[spec["quality"]], optimize=True, progressive=True)
    elif fmt == "webp":
        options.update(quality=_QUALITY[spec["quality"]], method=4)
    elif fmt == "avif":
        options.update(quality=_AVIF_QUALITY[spec["quality"]])
    elif fmt == "png":
        options.update(optimize=True)
    else:
        options.update(compression="tiff_deflate")
    clean.save(dst, _SAVE[fmt], **options)
