# Narration of the Create tab: Kokoro-82M (Apache 2.0) on CPU, internal network only.
# kokoro-onnx (MIT) uses espeak-ng (GPL-3) for pronunciation, installed by pip into this image.
FROM python:3.12-slim

WORKDIR /app
RUN pip install --no-cache-dir kokoro-onnx==0.6.1 soundfile

ARG MODELS=https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0
RUN python -c "import urllib.request as u; [u.urlretrieve('$MODELS/'+f, f) for f in ('kokoro-v1.0.onnx','voices-v1.0.bin')]"

COPY tts/server.py .
EXPOSE 9200
CMD ["python", "-u", "server.py"]
