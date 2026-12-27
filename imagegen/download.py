"""Downloads the weights of one or more engines into the /models volume. Resumes interrupted downloads.

Usage: python /opt/download.py flux2_klein_4b [qwen_edit_2511 ...]
"""
import json
import os
import sys
import urllib.error
import urllib.request

MODELS = os.environ.get("MODELS_PATH", "/models")
CHUNK = 1 << 20


def fetch(url: str, dest: str) -> None:
    part = dest + ".part"
    have = os.path.getsize(part) if os.path.exists(part) else 0
    req = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
    try:
        r = urllib.request.urlopen(req, timeout=60)
    except urllib.error.HTTPError as e:
        if e.code != 416:          # 416 = the .part is already complete
            raise
        os.replace(part, dest)
        return
    with r, open(part, "ab" if r.status == 206 else "wb") as f:
        total = int(r.headers.get("Content-Length") or 0) + (have if r.status == 206 else 0)
        done, shown = f.tell(), -1
        while chunk := r.read(CHUNK):
            f.write(chunk)
            done += len(chunk)
            if total and (pct := done * 10 // total) != shown:
                shown = pct
                print(f"  {pct * 10}% of {total / 1e9:.1f} GB", flush=True)
    if total and os.path.getsize(part) != total:
        raise SystemExit(f"download incompleto: {dest}. Rode de novo para continuar.")
    os.replace(part, dest)


def main(names: list[str]) -> None:
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "models.json")) as f:
        catalog = json.load(f)
    unknown = [n for n in names if n not in catalog]
    if unknown or not names:
        raise SystemExit(f"Escolha entre: {', '.join(catalog)}")
    for name in names:
        print(f"== {catalog[name]['label']} (license {catalog[name]['license']})", flush=True)
        for item in catalog[name]["files"]:
            folder = os.path.join(MODELS, item["dir"])
            os.makedirs(folder, exist_ok=True)
            dest = os.path.join(folder, os.path.basename(item["path"]))
            if os.path.exists(dest):
                print(f"already exists: {dest}")
                continue
            print(f"downloading {os.path.basename(dest)}", flush=True)
            fetch(f"https://huggingface.co/{item['repo']}/resolve/main/{item['path']}", dest)


if __name__ == "__main__":
    main(sys.argv[1:])
