FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# CPU por padrão; o overlay NVIDIA troca o índice pelas rodas CUDA
ARG TORCH_INDEX=https://download.pytorch.org/whl/cpu
RUN pip install --no-cache-dir torch torchvision --index-url "$TORCH_INDEX"
RUN pip install --no-cache-dir spandrel==0.4.2

COPY upscaler/upscaler.py .

CMD ["python", "-u", "upscaler.py"]
