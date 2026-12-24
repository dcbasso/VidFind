FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# CPU por padrão; o overlay NVIDIA troca o índice pelas rodas CUDA
ARG TORCH_INDEX=https://download.pytorch.org/whl/cpu
RUN pip install --no-cache-dir torch torchvision --index-url "$TORCH_INDEX"
RUN pip install --no-cache-dir spandrel==0.4.2

# Extras para placa NVIDIA (o overlay GPU passa os argumentos a partir do .env).
# RTX Video Super Resolution: pacote proprietário da NVIDIA; só entra se quem instala pedir.
ARG RTX_VSR=0
RUN if [ "$RTX_VSR" = 1 ]; then pip install --no-cache-dir "nvidia-vfx==0.2.1.0"; fi

# SeedVR2 (Apache-2.0), fixado no commit da v2.5.23. O OpenCV sem interface gráfica evita libGL.
ARG SEEDVR2=0
ARG SEEDVR2_COMMIT=5a4bf428f3735cc72ac760d40f372f94dec28422
RUN if [ "$SEEDVR2" = 1 ]; then \
      mkdir -p /opt/seedvr2 \
      && python -c "import urllib.request as u; u.urlretrieve('https://github.com/numz/ComfyUI-SeedVR2_VideoUpscaler/archive/$SEEDVR2_COMMIT.tar.gz', '/tmp/s.tgz')" \
      && tar -xzf /tmp/s.tgz -C /opt/seedvr2 --strip-components=1 && rm /tmp/s.tgz \
      && sed -i 's/^opencv-python$/opencv-python-headless/' /opt/seedvr2/requirements.txt \
      && pip install --no-cache-dir -r /opt/seedvr2/requirements.txt; \
    fi

COPY upscaler/upscaler.py .

CMD ["python", "-u", "upscaler.py"]
