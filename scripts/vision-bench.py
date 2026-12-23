"""Compara modelos de visão nos mesmos frames (ver docs/GPU.md). Roda dentro do container indexer:
  docker cp scripts/vision-bench.py ad-search-indexer:/tmp/ && docker exec ad-search-indexer python /tmp/vision-bench.py <modelo> /tmp/out.jsonl
Ajuste FRAMES para vídeos do seu acervo."""
import base64, json, subprocess, sys, time, requests
OLL = "http://ollama:11434"
FRAMES = [("/videos/720p/C9978_169_4k_720p.mp4", s) for s in (10, 30, 60, 90)] + \
         [("/videos/720p/Teste_001/C9988_169_4k_720p.mp4", s) for s in (10, 40)]
P_CUR = ("Descreva objetivamente o que está acontecendo nesta cena de vídeo em português do Brasil. "
         "Mencione pessoas, objetos, ações e ambiente visíveis. Seja conciso (1-2 frases).")
P_STRICT = ("Descreva em português do Brasil apenas o que é claramente visível nesta imagem. "
            "Não suponha objetos, marcas, finalidades ou ações que não estejam evidentes; "
            "se algo for incerto, omita. Seja conciso (1-2 frases).")
VARIANTS = [("atual", P_CUR, None), ("restrito_t0.1", P_STRICT, 0.1)]
model, out = sys.argv[1], sys.argv[2]
# Opcional: 3o argumento "caminho:seg,caminho:seg" substitui FRAMES; BENCH_ONLY_STRICT=1 roda so o prompt de producao
if len(sys.argv) > 3:
    FRAMES = [(f.rsplit(":", 1)[0], int(f.rsplit(":", 1)[1])) for f in sys.argv[3].split(",")]
import os
if os.environ.get("BENCH_ONLY_STRICT"):
    VARIANTS = VARIANTS[1:]
with open(out, "a") as fo:
    for path, sec in FRAMES:
        jpg = f"/tmp/bench_{path.split('/')[-1]}_{sec}.jpg"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(sec), "-i", path, "-frames:v", "1",
                        "-q:v", "4", jpg], check=True)
        b64 = base64.b64encode(open(jpg, "rb").read()).decode()
        for name, prompt, temp in VARIANTS:
            body = {"model": model, "prompt": prompt, "images": [b64], "stream": False}
            if temp is not None:
                body["options"] = {"temperature": temp}
            t = time.time()
            try:
                r = requests.post(f"{OLL}/api/generate", json=body, timeout=600)
                txt = r.json().get("response", r.text).strip()
            except Exception as e:
                txt = f"ERRO: {e}"
            rec = {"model": model, "frame": f"{path.split('/')[-1]}@{sec}s", "variant": name,
                   "secs": round(time.time() - t, 1), "text": txt}
            fo.write(json.dumps(rec, ensure_ascii=False) + "\n"); fo.flush()
            print(rec["frame"], name, rec["secs"], txt[:90], flush=True)
