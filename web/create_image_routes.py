# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Imagens da aba Criar: opções do elemento, ajustes, aprovação, folha de referência e quadros das cenas.

A geração é assíncrona: aqui só se enfileira; o worker do indexer chama o serviço `imagegen`.
Ver a imagem exige ver o item; gerar, aprovar e apagar exigem poder editá-lo.
"""

import json
import os
import random
import re
import shutil
import time

from flask import Blueprint, jsonify, request, send_file

from shared import creation, ebook, imagegen, video
from shared.db import (
    add_create_image,
    approve_create_image,
    approved_reference,
    count_pending_images,
    count_running_jobs,
    delete_create_image,
    finish_create_image,
    get_create_elements_by_ids,
    get_create_image,
    get_create_item,
    get_video_by_id,
    get_video_by_path,
    list_create_images,
    update_create_item,
    utc_now,
)
from auth import load_current_user
from create_routes import BASE, TYPES, creator_required

bp = Blueprint("create_images", __name__)

MAX_PENDING = 24        # por usuário: ninguém enche a fila da placa sozinho
_cache: tuple[float, str, list] = (0.0, "", [])


def _engines() -> list[dict]:
    """O estado consulta o ComfyUI: guarda por alguns segundos."""
    global _cache
    at, url, value = _cache
    if url != imagegen.url() or time.monotonic() - at > 10 or not value:
        value = imagegen.engines_state()
        _cache = (time.monotonic(), imagegen.url(), value)
    return value


def _err(code: str, status: int = 400):
    return jsonify({"error": code}), status


def _view(img: dict) -> dict:
    keys = ("id", "item_id", "target", "scene_id", "view", "engine", "instruction", "seed", "status", "error",
            "approved", "seconds", "width", "height", "created_at", "refs", "started_at", "finished_at",
            "prompt_tokens", "completion_tokens")
    out = {k: img[k] for k in keys}
    out["source"] = _origin(img)
    out["sources"] = []
    if img["target"] == "video" and img["prompt"].startswith("{"):
        out["sources"] = [_origin(s) for s in json.loads(img["prompt"]).get("sources", [])]
    return out


def _origin(img: dict) -> dict | None:
    """De que vídeo do acervo isto saiu. O nome fica mesmo que o vídeo seja apagado (`path` vira None)."""
    if not img.get("source_name"):
        return None
    video_row = get_video_by_id(img["source_video_id"]) if img.get("source_video_id") else None
    return {"name": img["source_name"], "start": img["source_start"], "end": img["source_end"],
            "path": video_row["play_path"] if video_row else None}


SOURCE_KEYS = ("source_video_id", "source_name", "source_start", "source_end")


def _inherited(ref_ids: list[int]) -> dict:
    """O que é gerado a partir de um quadro do acervo leva a mesma origem."""
    for rid in ref_ids:
        ref = get_create_image(rid)
        if ref and ref["source_name"]:
            return {k: ref[k] for k in SOURCE_KEYS}
    return {}


@bp.get("/api/create/images/engines")
@creator_required("read")
def engines():
    return jsonify({"engines": _engines(), "indexing": count_running_jobs() > 0})


@bp.get(BASE + "/<int:iid>/images")
@creator_required("read")
def images_list(group: str, iid: int):
    item = get_create_item(iid, load_current_user()["id"], TYPES[group])
    if not item:
        return _err("not_found", 404)
    return jsonify({"images": [_view(i) for i in list_create_images(iid)], "indexing": count_running_jobs() > 0})


def _editable(group: str, iid: int):
    item = get_create_item(iid, load_current_user()["id"], TYPES[group])
    if not item:
        return None, _err("not_found", 404)
    if item["access"] not in ("owner", "edit"):
        return None, _err("forbidden", 403)
    return item, None


def _source(item: dict, source_id) -> dict | None:
    """Imagem do próprio item usada como base de um ajuste."""
    img = get_create_image(source_id) if isinstance(source_id, int) else None
    return img if img and img["item_id"] == item["id"] and img["status"] == "done" else None


def _adjust_prompt(instruction: str) -> str:
    return (f"Change only this in the reference image: {instruction}. "
            "Keep everything else identical: same subject, same framing, same colors.")


def _plan(item: dict, b: dict) -> list[dict]:
    """Monta o que entra na fila (sem engine nem seed). Levanta ImageError."""
    target = b.get("target")
    instruction = str(b.get("instruction") or "").strip()[:creation.MAX_FIELD]
    source = None
    if b.get("source_id") is not None:
        source = _source(item, b["source_id"])
        if not source:
            raise imagegen.ImageError("source_not_found")
        if not instruction:
            raise imagegen.ImageError("instruction_required")
    try:
        count = min(imagegen.MAX_BATCH, max(1, int(b.get("count") or 1)))
    except (TypeError, ValueError):
        raise imagegen.ImageError("count_invalid")

    if target == "candidate":
        if item["type"] != "element":
            raise imagegen.ImageError("target_invalid")
        width, height = imagegen.SIZES["1:1"]
        if source:
            prompt, refs = _adjust_prompt(instruction), [source["id"]]
            width, height = source["width"], source["height"]
        else:
            prompt, refs = imagegen.element_prompt(item, creation.KINDS), []
            if instruction:
                prompt += f" {instruction}."
        return [{"target": target, "prompt": prompt, "refs": refs, "instruction": instruction,
                 "width": width, "height": height}] * count

    if target == "sheet":
        if item["type"] != "element":
            raise imagegen.ImageError("target_invalid")
        main = approved_reference(item["id"])
        if not main:
            raise imagegen.ImageError("reference_not_approved")
        views = imagegen.VIEWS[item["kind"]]
        wanted = [b["view"]] if b.get("view") else list(views)
        if any(v not in views for v in wanted):
            raise imagegen.ImageError("view_invalid")
        width, height = imagegen.SIZES["1:1"]
        return [{"target": target, "view": v, "instruction": instruction, "refs": [main["id"]],
                 "prompt": imagegen.view_prompt(item, v) + (f" {instruction}." if instruction else ""),
                 "width": width, "height": height} for v in wanted]

    if target == "scene":
        if item["type"] != "project":
            raise imagegen.ImageError("target_invalid")
        key = b.get("scene_id")
        chapters = (item["data"].get("book") or {}).get("chapters", [])
        chapter = next((c for c in chapters if c["id"] == key), None)
        scene = next((s for s in item["data"]["scenes"] if s["id"] == key), None)
        if not scene and (chapter or key == "cover"):      # ilustração do ebook
            who = chapter["elements"] if chapter else item["data"]["element_ids"]
            scene = {"id": key, "elements": who, "book": True}
        if not scene or (source and source["scene_id"] != scene["id"]):
            raise imagegen.ImageError("scene_not_found")
        width, height = imagegen.SIZES[item["data"]["format"]]
        if source:
            prompt, refs = _adjust_prompt(instruction), [source["id"]]
        else:
            elements = get_create_elements_by_ids(scene["elements"])
            used, refs = [], []
            for element in elements:
                if scene.get("refs") and element["id"] not in scene["refs"]:
                    continue
                ref = approved_reference(element["id"])
                if ref and len(refs) < imagegen.MAX_REFERENCES:
                    used.append(element)
                    refs.append(ref["id"])
            others = [e for e in elements if e not in used]
            if scene.get("book"):
                prompt = ebook.illustration_prompt(item, chapter, used, others)
                if key == "cover":
                    width, height = imagegen.SIZES["9:16"]
            else:
                prompt = imagegen.scene_prompt(item, scene, used, others, creation.KINDS)
            if instruction:
                prompt += f" {instruction}."
        return [{"target": target, "scene_id": scene["id"], "prompt": prompt, "refs": refs,
                 "instruction": instruction, "width": width, "height": height}] * count
    if target == "clip":
        if item["type"] != "project":
            raise imagegen.ImageError("target_invalid")
        scene = next((s for s in item["data"]["scenes"] if s["id"] == b.get("scene_id")), None)
        if not scene:
            raise imagegen.ImageError("scene_not_found")
        frame = _approved(item["id"], "scene", scene["id"])
        if not frame:
            raise imagegen.ImageError("frame_not_approved")
        width, height = imagegen.CLIP_SIZES[item["data"]["format"]]
        camera = ", ".join(v for v in (scene["shot"], scene["angle"], scene["movement"]) if v)
        prompt = f"{scene['action'] or scene['title']}." + (f" Camera: {camera}." if camera else "")
        if instruction:
            prompt += f" {instruction}."
        return [{"target": target, "scene_id": scene["id"], "prompt": prompt, "refs": [frame["id"]],
                 "instruction": instruction, "width": width, "height": height}]
    raise imagegen.ImageError("target_invalid")


def _approved(item_id: int, target: str, scene_id: str) -> dict | None:
    return next((i for i in list_create_images(item_id)
                 if i["target"] == target and i["scene_id"] == scene_id and i["approved"] and i["status"] == "done"),
                None)


@bp.get("/api/create/video/options")
@creator_required("read")
def video_options():
    return jsonify({"voices": video.VOICES, "narration": video.tts_ready()})


@bp.post("/api/create/projects/<int:iid>/video")
@creator_required("write")
def video_build(iid: int):
    """Enfileira a montagem: trecho animado aprovado ou, na falta, o quadro aprovado de cada cena."""
    me = load_current_user()
    item, err = _editable("projects", iid)
    if err:
        return err
    b = request.get_json(silent=True) or {}
    data = item["data"]
    language = data["language"]
    voice = b.get("voice") or video.VOICES[language][0]
    if voice not in video.VOICES[language]:
        return _err("voice_invalid")
    narration = b.get("narration") is not False
    if narration and any(s["dialogue"] for s in data["scenes"]) and not video.tts_ready():
        return _err("tts_not_installed", 409)
    scenes, missing, sources = [], [], []
    for number, scene in enumerate(data["scenes"], 1):
        clip, frame = _approved(iid, "clip", scene["id"]), _approved(iid, "scene", scene["id"])
        if not clip and not frame:
            missing.append(number)
            continue
        used = clip or frame
        if used["source_name"]:
            sources.append({k: used[k] for k in SOURCE_KEYS})
        scenes.append({"clip": clip["id"] if clip else None, "image": frame["id"] if frame else None,
                       "keep_audio": bool(clip) and clip["engine"] == "archive",
                       "seconds": scene["seconds"],
                       "trim": [scene.get("trim_start", 0), scene.get("trim_end", 0)], "lines": [ln["text"] for ln in scene["dialogue"]]})
    if not data["scenes"]:
        return _err("no_scenes")
    if missing:
        return jsonify({"error": "missing_frames", "scenes": ", ".join(map(str, missing))}), 400
    if count_pending_images(me["id"]) >= MAX_PENDING:
        return _err("too_many_pending", 429)
    transition = b.get("transition") or "none"
    if transition not in video.TRANSITIONS:
        return _err("transition_invalid")
    music = b.get("music") is True
    if music and not video.music_file(imagegen.folder(iid)):
        return _err("music_missing")
    spec = {"format": data["format"], "language": language, "voice": voice, "narration": narration,
            "subtitles": b.get("subtitles") is True, "transition": transition, "music": music, "scenes": scenes,
            "sources": sources}
    width, height = video.SIZES[data["format"]]
    made = add_create_image(iid, me["id"], "video", engine="assemble", prompt=json.dumps(spec, ensure_ascii=False),
                            width=width, height=height)
    return jsonify({"images": [_view(made)]}), 202


@bp.get("/api/create/projects/<int:iid>/music")
@creator_required("read")
def music_get(iid: int):
    """Trilha do projeto: `?file=1` toca o arquivo; sem isso, só diz se existe."""
    if not get_create_item(iid, load_current_user()["id"], "project"):
        return _err("not_found", 404)
    path = video.music_file(imagegen.folder(iid))
    if request.args.get("file") != "1":
        return jsonify({"music": path.suffix[1:] if path else None})
    if not path:
        return _err("not_found", 404)
    return send_file(path, conditional=True, max_age=0)


@bp.post("/api/create/projects/<int:iid>/music")
@creator_required("write")
def music_upload(iid: int):
    item, err = _editable("projects", iid)
    if err:
        return err
    f = request.files.get("file")
    data = f.read(video.MAX_MUSIC + 1) if f else b""
    if not data:
        return _err("file_required")
    if len(data) > video.MAX_MUSIC:
        return _err("file_too_large", 413)
    ext = video.music_kind(data[:16])
    if not ext:
        return _err("file_invalid")
    folder = imagegen.folder(iid)
    folder.mkdir(parents=True, exist_ok=True)
    _drop_music(folder)
    (folder / f"music.{ext}").write_bytes(data)
    return jsonify({"music": ext}), 201


@bp.delete("/api/create/projects/<int:iid>/music")
@creator_required("write")
def music_delete(iid: int):
    item, err = _editable("projects", iid)
    if err:
        return err
    _drop_music(imagegen.folder(iid))
    return jsonify({"music": None})


def _drop_music(folder) -> None:
    for ext in video.MUSIC_FORMATS:
        (folder / f"music.{ext}").unlink(missing_ok=True)


@bp.post(BASE + "/<int:iid>/images")
@creator_required("write")
def images_generate(group: str, iid: int):
    me = load_current_user()
    item, err = _editable(group, iid)
    if err:
        return err
    b = request.get_json(silent=True) or {}
    engine = imagegen.CLIP_ENGINE if b.get("target") == "clip" else b.get("engine") or "flux2_klein_4b"
    state = next((e for e in _engines() if e["id"] == engine), None)
    if not state or (b.get("target") != "clip" and state.get("video")):
        return _err("engine_invalid")
    if state["state"] != "ready":
        return _err(state["state"], 409)
    try:
        jobs = _plan(item, b)
        if state["needs_reference"] and any(not j["refs"] for j in jobs):
            raise imagegen.ImageError("reference_required")
    except imagegen.ImageError as e:
        return _err(str(e))
    if count_pending_images(me["id"]) + len(jobs) > MAX_PENDING:
        return _err("too_many_pending", 429)
    made = [add_create_image(iid, me["id"], **{**j, **_inherited(j["refs"]), "engine": engine,
                                               "seed": random.randrange(2**31)}) for j in jobs]
    return jsonify({"images": [_view(i) for i in made]}), 202


@bp.post(BASE + "/<int:iid>/images/upload")
@creator_required("write")
def images_upload(group: str, iid: int):
    """Foto ou desenho próprio como ponto de partida."""
    me = load_current_user()
    item, err = _editable(group, iid)
    if err:
        return err
    if item["type"] != "element":
        return _err("target_invalid")
    f = request.files.get("file")
    data = f.read(imagegen.MAX_UPLOAD + 1) if f else b""
    if not data:
        return _err("file_required")
    if len(data) > imagegen.MAX_UPLOAD:
        return _err("file_too_large", 413)
    ext = imagegen.image_kind(data[:16])
    if not ext:
        return _err("file_invalid")
    img = add_create_image(iid, me["id"], "candidate", engine="upload", status="running")
    out = imagegen.folder(iid)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{img['id']}.{ext}").write_bytes(data)
    finish_create_image(img["id"], file=f"{img['id']}.{ext}")
    return jsonify({"images": [_view(get_create_image(img["id"]))]}), 201


@bp.post(BASE + "/<int:iid>/images/from-video")
@creator_required("write")
def images_from_video(group: str, iid: int):
    """Quadro (`time`) ou trecho (`start`, `end`) de um vídeo do acervo, escolhido pela pessoa.
    O quadro sai na hora; o trecho entra na fila."""
    me = load_current_user()
    item, err = _editable(group, iid)
    if err:
        return err
    b = request.get_json(silent=True) or {}
    target, scene_id = b.get("target"), ""
    if item["type"] == "element":
        if target != "candidate":
            return _err("target_invalid")
    else:
        if target not in ("scene", "clip"):
            return _err("target_invalid")
        scene_id = str(b.get("scene_id") or "")
        chapters = (item["data"].get("book") or {}).get("chapters", []) if target == "scene" else []
        known = {s["id"] for s in item["data"]["scenes"]} | {c["id"] for c in chapters}
        if scene_id not in known and not (target == "scene" and scene_id == "cover"):
            return _err("scene_not_found")
    source = get_video_by_path(str(b.get("video_path") or ""))
    if not source:
        return _err("video_not_found", 404)
    src = next((p for p in (source.get("raw_path"), source.get("play_path")) if p and os.path.isfile(p)), None)
    if not src:
        return _err("video_not_found", 404)
    duration = float(source.get("duration") or 0)
    try:
        start = float(b.get("start" if target == "clip" else "time"))
        end = float(b.get("end")) if target == "clip" else None
    except (TypeError, ValueError):
        return _err("time_invalid")
    if not 0 <= start <= duration + 1 or (end is not None and not 0.5 <= end - start <= video.MAX_CLIP):
        return _err("time_invalid")
    origin = {"source_video_id": source["id"], "source_name": source["name"],
              "source_start": round(start, 3), "source_end": round(end, 3) if end is not None else None}
    if target == "clip":
        if count_pending_images(me["id"]) >= MAX_PENDING:
            return _err("too_many_pending", 429)
        width, height = video.SIZES[item["data"]["format"]]
        made = add_create_image(iid, me["id"], "clip", engine="archive", scene_id=scene_id, width=width,
                                height=height, **origin)
        return jsonify({"images": [_view(made)]}), 202
    img = add_create_image(iid, me["id"], target, engine="archive", scene_id=scene_id, status="running",
                           started_at=utc_now(), **origin)
    name = f"{img['id']}.png"
    try:
        video.grab_frame(src, start, imagegen.folder(iid) / name)
    except (video.VideoError, OSError):
        finish_create_image(img["id"], error="frame_failed")
        return _err("frame_failed", 422)
    finish_create_image(img["id"], file=name)
    return jsonify({"images": [_view(get_create_image(img["id"]))]}), 201


def _image(image_id: int, write: bool):
    """(imagem, None) se a pessoa pode ver (ou editar) o item dela."""
    img = get_create_image(image_id)
    item = img and get_create_item(img["item_id"], load_current_user()["id"], img["item_type"])
    if item:
        if write and item["access"] not in ("owner", "edit"):
            return None, _err("forbidden", 403)
        return img, None
    return None, _err("not_found", 404)


@bp.get("/api/create/images/<int:image_id>/file")
@creator_required("read")
def images_file(image_id: int):
    img, err = _image(image_id, False)
    if err:
        return err
    path = imagegen.folder(img["item_id"]) / img["file"]
    if img["status"] != "done" or not path.is_file():
        return _err("not_found", 404)
    # conditional: o player pede trechos (byte-range)
    download, name = request.args.get("download") == "1", path.name
    if download:        # quem baixa recebe o nome do projeto, não o número interno
        item = get_create_item(img["item_id"], load_current_user()["id"], img["item_type"])
        title = re.sub(r"[^\w -]+", "", item["name"]).strip()
        name = (title or f"vidfind-{image_id}") + path.suffix
    return send_file(path, max_age=3600, conditional=True, mimetype="audio/mp4" if path.suffix == ".m4b" else None,
                     as_attachment=download, download_name=name)


@bp.post("/api/create/images/<int:image_id>/approve")
@creator_required("write")
def images_approve(image_id: int):
    img, err = _image(image_id, True)
    if err:
        return err
    if img["status"] != "done":
        return _err("not_ready", 409)
    approve_create_image(image_id, (request.get_json(silent=True) or {}).get("approved") is not False)
    return jsonify({"image": _view(get_create_image(image_id))})


@bp.post("/api/create/images/<int:image_id>/continue")
@creator_required("write")
def images_continue(image_id: int):
    """Cena seguinte a uma animação: o último quadro dela vira o quadro aprovado da nova cena."""
    me = load_current_user()
    img, err = _image(image_id, True)
    if err:
        return err
    if img["target"] != "clip" or img["status"] != "done":
        return _err("not_ready", 409)
    item = get_create_item(img["item_id"], me["id"], "project")
    scenes = item["data"]["scenes"]
    at = next((i for i, s in enumerate(scenes) if s["id"] == img["scene_id"]), None)
    if at is None:
        return _err("scene_not_found")
    if len(scenes) >= creation.MAX_SCENES:
        return _err("too_many_scenes")
    previous = scenes[at]
    src = imagegen.folder(item["id"]) / img["file"]
    frame = imagegen.folder(item["id"]) / f"continue-{image_id}-{random.randrange(2**31)}.png"
    try:
        video.last_frame(str(src), frame, previous.get("trim_end", 0))
        length = video._duration(src)
    except (video.VideoError, OSError):
        return _err("frame_failed", 422)
    # mesma câmera e elementos; o que acontece a seguir quem escreve é a pessoa
    new = {**previous, "id": None, "action": "", "dialogue": [], "seconds": 5, "approved": False,
           "trim_start": 0, "trim_end": 0}
    # sem isto a cena anterior congelaria no último quadro até completar os segundos dela
    previous["seconds"] = min(previous["seconds"], max(1, int(length)))
    try:
        data = creation.clean_project_data({**item["data"], "scenes": [*scenes[:at + 1], new, *scenes[at + 1:]]},
                                           item["data"])
    except creation.CreationError as e:
        frame.unlink(missing_ok=True)
        return _err(str(e))
    item = update_create_item(item["id"], me["id"], "project", data=data)
    scene_id = item["data"]["scenes"][at + 1]["id"]
    approve_create_image(image_id, True)        # quem continua daqui escolheu esta animação
    made = add_create_image(item["id"], me["id"], "scene", engine="upload", scene_id=scene_id, status="running",
                            **{k: img[k] for k in SOURCE_KEYS if img.get(k) is not None})
    name = f"{made['id']}.png"
    frame.replace(frame.with_name(name))
    finish_create_image(made["id"], file=name)
    approve_create_image(made["id"], True)
    return jsonify({"item": item, "scene_id": scene_id}), 201


@bp.delete("/api/create/images/<int:image_id>")
@creator_required("write")
def images_delete(image_id: int):
    img, err = _image(image_id, True)
    if err:
        return err
    if not delete_create_image(image_id):
        return _err("running", 409)
    if img["file"]:
        (imagegen.folder(img["item_id"]) / img["file"]).unlink(missing_ok=True)
    return jsonify({"ok": True})


def drop_files(item_id: int) -> None:
    shutil.rmtree(imagegen.folder(item_id), ignore_errors=True)
