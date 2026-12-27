# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Image generation of the Create tab: engines, prompt assembly and ComfyUI client.

ComfyUI runs in the optional `imagegen` service (compose profile), with no published port. The graphs
are built here: nobody sends a workflow from outside. Only engines whose license allows commercial use get in.
"""

from __future__ import annotations

import os
import time
import zlib
from pathlib import Path

import requests

from shared import db

MAX_REFERENCES = 3
MAX_BATCH = 4
MAX_UPLOAD = 12 * 1024 * 1024
TIMEOUT = 900

SIZES = {"1:1": (1024, 1024), "16:9": (1344, 768), "9:16": (768, 1344)}
# image project: aspect ratio and size (area in pixels) chosen by the person
RATIOS = {"1:1": (1, 1), "16:9": (16, 9), "9:16": (9, 16), "4:5": (4, 5), "3:2": (3, 2), "2:3": (2, 3)}
AREAS = {"small": 768 * 768, "medium": 1024 * 1024, "large": 1440 * 1440}
AI_MARK = "Generated with AI (VidFind)"
CLIP_SIZES = {"1:1": (640, 640), "16:9": (832, 480), "9:16": (480, 832)}
CLIP_ENGINE = "wan22_5b"
CLIP_FPS = 24
CLIP_TIMEOUT = 3600

# engine -> files that need to be in the ComfyUI volume: (node that lists them, input, file)
ENGINES = {
    "flux2_klein_4b": {
        "label": "FLUX.2 Klein 4B", "license": "Apache-2.0",
        "files": (("UNETLoader", "unet_name", "flux-2-klein-4b.safetensors"),
                  ("CLIPLoader", "clip_name", "qwen_3_4b_fp4_flux2.safetensors"),
                  ("VAELoader", "vae_name", "flux2-vae.safetensors")),
    },
    "qwen_edit_2511": {
        "label": "Qwen-Image-Edit 2511", "license": "Apache-2.0", "needs_reference": True,
        "files": (("UnetLoaderGGUF", "unet_name", "qwen-image-edit-2511-Q4_K_M.gguf"),
                  ("CLIPLoader", "clip_name", "qwen_2.5_vl_7b_fp8_scaled.safetensors"),
                  ("VAELoader", "vae_name", "qwen_image_vae.safetensors"),
                  ("LoraLoaderModelOnly", "lora_name", "Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors")),
    },
    "wan22_5b": {
        "label": "Wan 2.2 5B", "license": "Apache-2.0", "needs_reference": True, "video": True,
        "files": (("UNETLoader", "unet_name", "wan2.2_ti2v_5B_fp16.safetensors"),
                  ("CLIPLoader", "clip_name", "umt5_xxl_fp8_e4m3fn_scaled.safetensors"),
                  ("VAELoader", "vae_name", "wan2.2_vae.safetensors")),
    },
}

# reference sheet views, by element type (key -> request to the model)
VIEWS = {
    "person": {"front": "front view, head and shoulders, looking at the camera",
               "profile": "side profile view, head and shoulders",
               "three_quarter": "three-quarter view, head and shoulders",
               "full_body": "full body, standing, front view",
               "expressions": "smiling broadly, head and shoulders"},
    "animal": {"front": "front view", "side": "full body side view", "three_quarter": "three-quarter view",
               "sitting": "sitting down, full body", "action": "running, full body"},
    "vehicle": {"front": "front view", "side": "side view", "rear": "rear view",
                "three_quarter": "three-quarter front view", "interior": "interior view from the driver door"},
    "object": {"front": "front view", "side": "side view", "top": "top view", "detail": "close-up detail"},
    "environment": {"wide": "wide establishing view", "reverse": "view from the opposite side",
                    "detail": "closer view of the main area", "night": "the same place at night"},
    "other": {"front": "front view", "side": "side view", "detail": "close-up detail"},
}


class ImageError(RuntimeError):
    """Short code shown on screen."""


def url() -> str:
    return (os.environ.get("IMAGEGEN_URL") or "").rstrip("/")


def dimensions(ratio: str, size: str) -> tuple[int, int]:
    """Width and height (multiples of 16) for the requested aspect ratio and size."""
    if ratio not in RATIOS:
        raise ImageError("ratio_invalid")
    if size not in AREAS:
        raise ImageError("size_invalid")
    rw, rh = RATIOS[ratio]
    return fit_area(rw, rh, AREAS[size])


def fit_area(width: int, height: int, area: int) -> tuple[int, int]:
    scale = (area / (width * height)) ** 0.5
    return max(16, round(width * scale / 16) * 16), max(16, round(height * scale / 16) * 16)


def mark_ai(data: bytes) -> bytes:
    """Records in the metadata that the image was made with AI (PNG: tEXt; JPEG: COM). Other formats do not change."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        body = b"tEXt" + b"Comment\x00" + AI_MARK.encode()
        chunk = (len(body) - 4).to_bytes(4, "big") + body + zlib.crc32(body).to_bytes(4, "big")
        return data[:33] + chunk + data[33:]          # right after the IHDR
    if data.startswith(b"\xff\xd8"):
        text = AI_MARK.encode()
        return data[:2] + b"\xff\xfe" + (len(text) + 2).to_bytes(2, "big") + text + data[2:]
    return data


def folder(item_id: int) -> Path:
    base = os.environ.get("CREATE_PATH") or Path(os.environ.get("DB_PATH") or db.DB_PATH_DEFAULT).parent / "create"
    return Path(base) / str(int(item_id))


def image_kind(head: bytes) -> str | None:
    """Extension from the first bytes; nothing besides PNG, JPEG and WebP."""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return None


def engines_state() -> list[dict]:
    """State of each engine on this server: ready, not_installed (service down) or missing_models."""
    out = []
    base = url()
    for key, spec in ENGINES.items():
        state = "not_installed"
        if base:
            try:
                state = "ready" if all(_has_file(base, *f) for f in spec["files"]) else "missing_models"
            except requests.RequestException:
                state = "not_installed"
        out.append({"id": key, "label": spec["label"], "license": spec["license"], "state": state,
                    "needs_reference": spec.get("needs_reference", False), "video": spec.get("video", False)})
    return out


def _has_file(base: str, node: str, field: str, name: str) -> bool:
    r = requests.get(f"{base}/object_info/{node}", timeout=5)
    r.raise_for_status()
    spec = r.json().get(node, {}).get("input", {}).get("required", {}).get(field) or [[]]
    # ComfyUI formats: [[options], {...}] (old) or ["COMBO", {"options": [...]}]
    options = spec[0] if isinstance(spec[0], list) else (spec[1] if len(spec) > 1 else {}).get("options", [])
    return name in options


# ── Prompts ──────────────────────────────────────────────────────────────────

def traits(element: dict, kinds: dict) -> str:
    """Only what can be seen: voice and personality are left out."""
    data = element.get("data") or {}
    return "; ".join(f"{k.replace('_', ' ')}: {data[k]}" for k in kinds[element["kind"]]
                     if data.get(k) and k not in ("voice", "personality"))


def element_prompt(element: dict, kinds: dict) -> str:
    kind = "place" if element["kind"] == "environment" else element["kind"]
    return (f"Realistic photograph of a {kind if kind != 'other' else 'subject'} called {element['name']}. "
            f"{traits(element, kinds)}. Single subject, sharp focus, natural light, no text, no watermark.")


def view_prompt(element: dict, view: str) -> str:
    return (f"The same {element['kind']} as in the reference image, identical features and colors. "
            f"{VIEWS[element['kind']][view]}. Realistic photograph, plain background unless it is a place, no text.")


def gallery_prompt(instruction: str, references: list[dict], others: list[dict], kinds: dict) -> str:
    """Standalone image with elements: `references` in the order of the images sent; `others` only by their record."""
    parts = [f"Image {i} is {e['name']} ({e['kind']}; {traits(e, kinds)}); keep it identical."
             for i, e in enumerate(references, 1)]
    parts += [f"Also in the image: {e['name']} ({e['kind']}; {traits(e, kinds)})." for e in others]
    return " ".join(parts + [instruction])


def scene_prompt(project: dict, scene: dict, references: list[dict], others: list[dict], kinds: dict) -> str:
    """`references` have an approved image (in the order of the images sent); `others` go in only by their record."""
    d = project["data"]
    # repeating the traits holds on to details that the image alone loses (clothing print, accessories)
    parts = [f"Image {i} is {e['name']} ({e['kind']}; {traits(e, kinds)}); keep it identical."
             for i, e in enumerate(references, 1)]
    parts += [f"Also in the scene: {e['name']} ({e['kind']}; {traits(e, kinds)})." for e in others]
    camera = ", ".join(v for v in (scene["shot"], scene["angle"], scene["movement"]) if v)
    parts.append(f"Realistic cinematic still. {scene['action'] or scene['title']}.")
    if camera:
        parts.append(f"Camera: {camera}.")
    if d.get("style"):
        parts.append(f"Style: {d['style']}.")
    parts.append("No text, no watermark.")
    return " ".join(parts)


last_usage = (0, 0)      # tokens (input, output) of the last translation; the worker stores them in the request


def translate(prompt: str) -> str:
    """Image models understand English much better ("Fusca" turns into another car). If it fails, uses the original."""
    base = (os.environ.get("OLLAMA_URL") or "http://ollama:11434").rstrip("/")
    model = os.environ.get("OLLAMA_TRANSLATE_MODEL") or "qwen2.5:7b"
    global last_usage
    system = ("You translate prompts for an image generator into English. Keep every detail and the sentence order. "
              "Keep people's and pets' names. Replace local nicknames of products by their international model names "
              "(for example, the Brazilian car 'Fusca' is the Volkswagen Beetle). "
              "Text that is already English stays unchanged. Answer with the translated prompt only.")
    try:
        r = requests.post(f"{base}/api/generate", timeout=180, json={
            "model": model, "system": system, "prompt": prompt, "stream": False, "options": {"temperature": 0}})
        r.raise_for_status()
        body = r.json()
        last_usage = (int(body.get("prompt_eval_count") or 0), int(body.get("eval_count") or 0))
        out = body.get("response", "").strip()
    except (requests.RequestException, ValueError):
        return prompt
    return out if 0 < len(out) < 3 * len(prompt) + 200 else prompt


# ── ComfyUI graphs ───────────────────────────────────────────────────────────

def _n(node: str, **inputs) -> dict:
    return {"class_type": node, "inputs": inputs}


def _klein(prompt: str, refs: list[str], width: int, height: int, seed: int) -> dict:
    g = {
        "unet": _n("UNETLoader", unet_name="flux-2-klein-4b.safetensors", weight_dtype="default"),
        "clip": _n("CLIPLoader", clip_name="qwen_3_4b_fp4_flux2.safetensors", type="flux2"),
        "vae": _n("VAELoader", vae_name="flux2-vae.safetensors"),
        "pos": _n("CLIPTextEncode", clip=["clip", 0], text=prompt),
        "neg": _n("ConditioningZeroOut", conditioning=["pos", 0]),
    }
    pos, neg = ["pos", 0], ["neg", 0]
    for i, name in enumerate(refs):
        g[f"img{i}"] = _n("LoadImage", image=name)
        g[f"scale{i}"] = _n("ImageScaleToTotalPixels", image=[f"img{i}", 0], upscale_method="lanczos",
                            megapixels=1.0, resolution_steps=16)
        g[f"lat{i}"] = _n("VAEEncode", pixels=[f"scale{i}", 0], vae=["vae", 0])
        g[f"rp{i}"] = _n("ReferenceLatent", conditioning=pos, latent=[f"lat{i}", 0])
        g[f"rn{i}"] = _n("ReferenceLatent", conditioning=neg, latent=[f"lat{i}", 0])
        pos, neg = [f"rp{i}", 0], [f"rn{i}", 0]
    g.update({
        "latent": _n("EmptyFlux2LatentImage", width=width, height=height, batch_size=1),
        "sigmas": _n("Flux2Scheduler", steps=4, width=width, height=height),
        "sampler": _n("KSamplerSelect", sampler_name="euler"),
        "noise": _n("RandomNoise", noise_seed=seed),
        "guider": _n("CFGGuider", model=["unet", 0], positive=pos, negative=neg, cfg=1.0),
        "sample": _n("SamplerCustomAdvanced", noise=["noise", 0], guider=["guider", 0], sampler=["sampler", 0],
                     sigmas=["sigmas", 0], latent_image=["latent", 0]),
        "decode": _n("VAEDecode", samples=["sample", 0], vae=["vae", 0]),
        "save": _n("SaveImage", images=["decode", 0], filename_prefix="vidfind"),
    })
    return g


def _qwen_edit(prompt: str, refs: list[str], width: int, height: int, seed: int) -> dict:
    g = {
        "unet": _n("UnetLoaderGGUF", unet_name="qwen-image-edit-2511-Q4_K_M.gguf"),
        "lora": _n("LoraLoaderModelOnly", model=["unet", 0],
                   lora_name="Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors", strength_model=1.0),
        "shift": _n("ModelSamplingAuraFlow", model=["lora", 0], shift=3.1),
        "cfgnorm": _n("CFGNorm", model=["shift", 0], strength=1.0),
        "clip": _n("CLIPLoader", clip_name="qwen_2.5_vl_7b_fp8_scaled.safetensors", type="qwen_image"),
        "vae": _n("VAELoader", vae_name="qwen_image_vae.safetensors"),
    }
    images = {}
    for i, name in enumerate(refs, 1):
        g[f"img{i}"] = _n("LoadImage", image=name)
        images[f"image{i}"] = [f"img{i}", 0]
    for key, text in (("pos", prompt), ("neg", "")):
        g[key] = _n("TextEncodeQwenImageEditPlus", clip=["clip", 0], vae=["vae", 0], prompt=text, **images)
        g[f"{key}m"] = _n("FluxKontextMultiReferenceLatentMethod", conditioning=[key, 0],
                          reference_latents_method="index_timestep_zero")
    g.update({
        "latent": _n("EmptySD3LatentImage", width=width, height=height, batch_size=1),
        "sample": _n("KSampler", model=["cfgnorm", 0], positive=["posm", 0], negative=["negm", 0],
                     latent_image=["latent", 0], seed=seed, steps=4, cfg=1.0, sampler_name="euler",
                     scheduler="simple", denoise=1.0),
        "decode": _n("VAEDecode", samples=["sample", 0], vae=["vae", 0]),
        "save": _n("SaveImage", images=["decode", 0], filename_prefix="vidfind"),
    })
    return g


def clip_frames(seconds: int) -> int:
    """Wan asks for 4n+1 frames; the excerpt goes up to 5 s (a longer scene freezes the last frame in the assembly)."""
    return min(5, max(2, int(seconds))) * CLIP_FPS + 1


def _wan(prompt: str, refs: list[str], width: int, height: int, seed: int, frames: int) -> dict:
    return {
        "unet": _n("UNETLoader", unet_name="wan2.2_ti2v_5B_fp16.safetensors", weight_dtype="default"),
        "shift": _n("ModelSamplingSD3", model=["unet", 0], shift=8.0),
        "clip": _n("CLIPLoader", clip_name="umt5_xxl_fp8_e4m3fn_scaled.safetensors", type="wan"),
        "vae": _n("VAELoader", vae_name="wan2.2_vae.safetensors"),
        "pos": _n("CLIPTextEncode", clip=["clip", 0], text=prompt),
        "neg": _n("CLIPTextEncode", clip=["clip", 0],
                  text="static, frozen, blurry, distorted, deformed, extra limbs, text, watermark, low quality"),
        "img": _n("LoadImage", image=refs[0]),
        "latent": _n("Wan22ImageToVideoLatent", vae=["vae", 0], width=width, height=height, length=frames,
                     batch_size=1, start_image=["img", 0]),
        "sample": _n("KSampler", model=["shift", 0], positive=["pos", 0], negative=["neg", 0],
                     latent_image=["latent", 0], seed=seed, steps=20, cfg=5.0, sampler_name="uni_pc",
                     scheduler="simple", denoise=1.0),
        "decode": _n("VAEDecodeTiled", samples=["sample", 0], vae=["vae", 0], tile_size=256, overlap=64,
                     temporal_size=64, temporal_overlap=8),
        "video": _n("CreateVideo", images=["decode", 0], fps=float(CLIP_FPS)),
        "save": _n("SaveVideo", video=["video", 0], filename_prefix="vidfind", format="mp4", codec="h264"),
    }


def workflow(engine: str, prompt: str, refs: list[str], width: int, height: int, seed: int,
             frames: int = 0) -> dict:
    if engine not in ENGINES:
        raise ImageError("engine_invalid")
    if ENGINES[engine].get("needs_reference") and not refs:
        raise ImageError("reference_required")
    if engine == CLIP_ENGINE:
        return _wan(prompt, refs, width, height, seed, frames or clip_frames(5))
    build = _klein if engine == "flux2_klein_4b" else _qwen_edit
    return build(prompt, refs[:MAX_REFERENCES], width, height, seed)


# ── Client ───────────────────────────────────────────────────────────────────

def generate(engine: str, prompt: str, references: list[Path], size: tuple[int, int], seed: int,
             heartbeat=lambda: None, frames: int = 0) -> bytes:
    """Sends the references, runs the graph and returns the PNG (or MP4, in the video engine). Raises ImageError."""
    base = url()
    if not base:
        raise ImageError("not_installed")
    try:
        names = []
        for path in references[:MAX_REFERENCES]:
            with open(path, "rb") as f:
                r = requests.post(f"{base}/upload/image", files={"image": (f"vf_{path.parent.name}_{path.name}", f)},
                                  data={"overwrite": "true"}, timeout=60)
            r.raise_for_status()
            names.append(r.json()["name"])
        r = requests.post(f"{base}/prompt", json={"prompt": workflow(engine, prompt, names, *size, seed, frames)}, timeout=30)
        if r.status_code >= 400:
            raise ImageError(f"workflow_rejected: {r.text[:300]}")
        pid = r.json()["prompt_id"]
        deadline = time.monotonic() + (CLIP_TIMEOUT if engine == CLIP_ENGINE else TIMEOUT)
        while time.monotonic() < deadline:
            heartbeat()
            entry = requests.get(f"{base}/history/{pid}", timeout=30).json().get(pid)
            if entry:
                images = [i for o in entry.get("outputs", {}).values() for i in o.get("images", [])]
                if not images:
                    raise ImageError(_error_of(entry))
                r = requests.get(f"{base}/view", params={k: images[0][k] for k in ("filename", "subfolder", "type")},
                                 timeout=60)
                r.raise_for_status()
                return r.content
            time.sleep(1)
        requests.post(f"{base}/interrupt", timeout=10)
        raise ImageError("timeout")
    except requests.RequestException as e:
        raise ImageError(f"service_unreachable: {e.__class__.__name__}") from e


def _error_of(entry: dict) -> str:
    for kind, data in entry.get("status", {}).get("messages", []):
        if kind == "execution_error":
            return f"model_failed: {str(data.get('exception_message', ''))[:300]}"
    return "model_failed"


def free_memory() -> None:
    """Gives the VRAM back to the rest of the system (Whisper, Ollama)."""
    if url():
        try:
            requests.post(f"{url()}/free", json={"unload_models": True, "free_memory": True}, timeout=10)
        except requests.RequestException:
            pass


def unload_ollama() -> None:
    """Takes the Ollama models out of VRAM before generating (with 12 GB the two do not fit together)."""
    base = (os.environ.get("OLLAMA_URL") or "http://ollama:11434").rstrip("/")
    try:
        for m in requests.get(f"{base}/api/ps", timeout=5).json().get("models", []):
            requests.post(f"{base}/api/generate", json={"model": m["name"], "keep_alive": 0}, timeout=60)
    except (requests.RequestException, ValueError, KeyError):
        pass
