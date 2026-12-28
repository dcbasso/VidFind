"""Image project: aspect ratio and size, history, upscaling, download with AI mark and use in an element."""

from __future__ import annotations

import importlib
import importlib.util
import subprocess
import sys

import pytest

from test_create_images import env, REPO_ROOT, PNG, _element, _upload  # noqa: F401  (reused fixture)
from test_create_video import needs_ffmpeg


def _png(tmp_path, width, height):
    path = tmp_path / f"src{width}x{height}.png"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=s={width}x{height}", "-frames:v", "1",
                    str(path)], check=True)
    return path


def _gallery(c, name="Cartazes"):
    r = c.post("/api/create/projects", json={"name": name, "kind": "images", "data": {}})
    assert r.status_code == 201, r.get_json()
    return r.get_json()["item"]


def _worker():
    sys.path.insert(0, str(REPO_ROOT / "indexer"))
    import indexer
    importlib.reload(indexer)
    return indexer


def test_dimensions(env):  # noqa: F811
    _, _, gen_mod, _ = env
    assert gen_mod.dimensions("1:1", "medium") == (1024, 1024)
    for ratio, (rw, rh) in gen_mod.RATIOS.items():
        for size in gen_mod.AREAS:
            w, h = gen_mod.dimensions(ratio, size)
            assert w % 16 == 0 and h % 16 == 0 and abs(w / h - rw / rh) < 0.05
    with pytest.raises(gen_mod.ImageError):
        gen_mod.dimensions("7:3", "medium")


def test_gallery_projects_generate_and_keep_history(env):  # noqa: F811
    client, db_mod, gen_mod, ready = env
    ready()
    ana = client("ana@x.com")
    gallery = _gallery(ana)
    video = ana.post("/api/create/projects", json={"name": "v", "data": {}}).get_json()["item"]
    assert [p["id"] for p in ana.get("/api/create/projects?kind=images").get_json()["projects"]] == [gallery["id"]]
    assert [p["id"] for p in ana.get("/api/create/projects").get_json()["projects"]] == [video["id"]]

    url = f"/api/create/projects/{gallery['id']}/images"
    assert ana.post(url, json={"target": "image"}).status_code == 400                       # no description
    assert ana.post(url, json={"target": "image", "instruction": "x", "ratio": "7:3"}).status_code == 400
    assert ana.post(f"/api/create/projects/{video['id']}/images",
                    json={"target": "image", "instruction": "x"}).status_code == 400
    r = ana.post(url, json={"target": "image", "instruction": "um farol", "ratio": "4:5", "size": "large", "count": 2})
    assert r.status_code == 202, r.get_json()
    made = r.get_json()["images"]
    assert len(made) == 2 and made[0]["width"] < made[0]["height"]
    assert client("root@x.com").get(url).status_code == 404                                 # someone else's


@needs_ffmpeg
def test_upscale_download_and_use_in_element(env, tmp_path):  # noqa: F811
    client, db_mod, gen_mod, ready = env
    ready()
    ana = client("ana@x.com")
    gallery = _gallery(ana)
    base_url = f"/api/create/projects/{gallery['id']}/images"
    with open(_png(tmp_path, 320, 200), "rb") as f:
        r = ana.post(base_url + "/upload", data={"file": (f, "a.png")})
    assert r.status_code == 201, r.get_json()
    photo = r.get_json()["images"][0]
    assert (photo["width"], photo["height"], photo["target"]) == (320, 200, "image")

    url = f"/api/create/images/{photo['id']}/upscale"
    assert ana.post(url, json={"factor": 7}).status_code == 400
    assert ana.post(url, json={"factor": 2, "engine": "realesrgan"}).status_code == 409     # service down
    r = ana.post(url, json={"factor": 2})
    assert r.status_code == 202, r.get_json()
    big = r.get_json()["images"][0]
    assert (big["width"], big["height"], big["engine"], big["refs"]) == (640, 400, "lanczos", [photo["id"]])
    indexer = _worker()
    assert indexer.run_next_image()
    done = db_mod.get_create_image(big["id"])
    assert done["status"] == "done", done["error"]
    assert done["started_at"] and done["finished_at"]
    path = gen_mod.folder(gallery["id"]) / done["file"]
    from shared import video
    assert video.image_size(str(path)) == (640, 400)

    # redoing from the upscaled one starts from the original, it does not accumulate
    again = ana.post(f"/api/create/images/{big['id']}/upscale", json={"factor": 4}).get_json()["images"][0]
    assert (again["width"], again["refs"]) == (1280, [photo["id"]])

    jpg = ana.get(f"/api/create/images/{big['id']}/file?download=1&format=jpg")
    assert jpg.status_code == 200 and jpg.data[:2] == b"\xff\xd8"
    assert gen_mod.AI_MARK.encode() not in jpg.data                                          # photo upscaled without AI
    assert ana.get(f"/api/create/images/{big['id']}/file?download=1&format=bmp").status_code == 400

    r = ana.post(f"/api/create/images/{big['id']}/use", json={"name": "Farol", "kind": "environment"})
    assert r.status_code == 201, r.get_json()
    ref = db_mod.approved_reference(r.get_json()["element"]["id"])
    assert ref and (ref["width"], ref["height"]) == (640, 400)
    other = _element(client("root@x.com"))
    assert ana.post(f"/api/create/images/{big['id']}/use", json={"element_id": other["id"]}).status_code == 404


def test_generated_images_are_marked(env):  # noqa: F811
    _, _, gen_mod, _ = env
    marked = gen_mod.mark_ai(PNG)
    assert gen_mod.AI_MARK.encode() in marked and marked.startswith(PNG[:33]) and marked.endswith(PNG[33:])


def test_old_database_accepts_the_image_target(tmp_path):
    import shared.db as db_mod
    path = str(tmp_path / "old.db")
    db_mod.init_db(path)
    conn = db_mod.get_db(path)
    old = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'create_images'").fetchone()["sql"]
    conn.execute("DROP TABLE create_images")
    conn.execute(old.replace(",'image')", ")"))
    conn.close()
    db_mod.init_db(path)
    conn = db_mod.get_db(path)
    assert "'image'" in conn.execute("SELECT sql FROM sqlite_master WHERE name = 'create_images'").fetchone()["sql"]
    conn.close()


@needs_ffmpeg
def test_upscaler_enlarges_a_still_image(tmp_path):
    np = pytest.importorskip("numpy")
    spec = importlib.util.spec_from_file_location("vf_upscaler", REPO_ROOT / "upscaler" / "upscaler.py")
    service = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(service)
    src, dst = _png(tmp_path, 40, 30), tmp_path / "out.png"
    double = lambda w, h: (lambda f: np.repeat(np.repeat(f, 4, axis=0), 4, axis=1), w * 4, h * 4)
    service.process_image(str(src), str(dst), double, 60)      # 4x model, requested short side 60
    from shared import video
    assert video.image_size(str(dst)) == (80, 60)


def test_gallery_uses_elements_and_element_lists_who_uses_it(env):  # noqa: F811
    client, db_mod, gen_mod, ready = env
    ready()
    ana = client("ana@x.com")
    rex, bia = _element(ana), _element(ana, "Bia")
    assert rex["reference"] is False
    _upload(ana, rex["id"])
    candidate = ana.get(f"/api/create/elements/{rex['id']}/images").get_json()["images"][0]
    ana.post(f"/api/create/images/{candidate['id']}/approve", json={"approved": True})

    gallery = ana.post("/api/create/projects", json={"name": "Cartazes", "kind": "images",
                                                     "data": {"element_ids": [rex["id"], bia["id"]]}}).get_json()["item"]
    assert {e["name"]: e["reference"] for e in gallery["elements"]} == {"Rex": True, "Bia": False}
    url = f"/api/create/projects/{gallery['id']}/images"
    made = ana.post(url, json={"target": "image", "instruction": "na praia"}).get_json()["images"][0]
    assert made["refs"] == [candidate["id"]] and made["view"] == "elements"
    prompt = db_mod.get_create_image(made["id"])["prompt"]
    assert "Image 1 is Rex" in prompt and "Also in the image: Bia" in prompt and prompt.endswith("na praia")

    usage = ana.get(f"/api/create/elements/{rex['id']}/usage").get_json()
    assert usage == {"projects": [{"id": gallery["id"], "name": "Cartazes", "kind": "images"}], "hidden": 0}
    assert client("root@x.com").get(f"/api/create/elements/{rex['id']}/usage").status_code == 404   # does not see the element
    assert db_mod.element_usage(rex["id"], 999999) == {"projects": [], "hidden": 1}


def test_gallery_refuses_more_than_three_references(env):  # noqa: F811
    client, _, _, ready = env
    ready()
    ana = client("ana@x.com")
    ids = []
    for name in "ABCD":
        element = _element(ana, name)
        image = _upload(ana, element["id"])
        ana.post(f"/api/create/images/{image['id']}/approve", json={"approved": True})
        ids.append(element["id"])
    gallery = ana.post("/api/create/projects", json={"name": "g", "kind": "images",
                                                     "data": {"element_ids": ids}}).get_json()["item"]
    r = ana.post(f"/api/create/projects/{gallery['id']}/images", json={"target": "image", "instruction": "x"})
    assert r.get_json()["error"] == "too_many_references"


def test_new_project_follows_installation_language(env):  # noqa: F811
    client, db_mod, _, _ = env
    ana = client("ana@x.com")

    def created(data):
        return ana.post("/api/create/projects", json={"name": "p", "data": data}).get_json()["item"]["data"]

    db_mod.set_setting("default_language", "en")
    assert created({})["language"] == "en"
    db_mod.set_setting("default_language", "es")
    assert created({})["language"] == "es"
    assert created({"language": "pt-BR"})["language"] == "pt-BR"       # an explicit choice wins
