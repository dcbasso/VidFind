# Image generation for the Create tab: ComfyUI only as the engine (API on the internal network, no published port).
FROM python:3.12-slim

WORKDIR /opt/comfyui

# Pinned versions: ComfyUI and the GGUF reader change nodes between releases.
ARG COMFYUI_REF=v0.50.0
ARG GGUF_REF=6ea2651e7df66d7585f6ffee804b20e92fb38b8a
ARG TORCH_INDEX=https://download.pytorch.org/whl/cu130

# PyTorch compiles kernels at generation time: without a C compiler every generation fails
RUN apt-get update && apt-get install -y --no-install-recommends gcc g++ libc6-dev \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir torch torchvision torchaudio --index-url "$TORCH_INDEX"

RUN python -c "import urllib.request as u; u.urlretrieve('https://github.com/Comfy-Org/ComfyUI/archive/refs/tags/$COMFYUI_REF.tar.gz', '/tmp/c.tgz'); u.urlretrieve('https://github.com/city96/ComfyUI-GGUF/archive/$GGUF_REF.tar.gz', '/tmp/g.tgz')" \
    && tar -xzf /tmp/c.tgz --strip-components=1 \
    && mkdir -p custom_nodes/ComfyUI-GGUF && tar -xzf /tmp/g.tgz -C custom_nodes/ComfyUI-GGUF --strip-components=1 \
    && rm /tmp/c.tgz /tmp/g.tgz \
    && pip install --no-cache-dir -r requirements.txt -r custom_nodes/ComfyUI-GGUF/requirements.txt

COPY imagegen/models.json imagegen/download.py /opt/

EXPOSE 8188
CMD ["python", "-u", "main.py", "--listen", "0.0.0.0", "--port", "8188", "--models-directory", "/models", "--disable-auto-launch"]
