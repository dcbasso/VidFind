# Narração da aba Criar: Kokoro-82M (Apache 2.0) na CPU, só na rede interna.
# O kokoro-onnx (MIT) usa o espeak-ng (GPL-3) para a pronúncia, instalado pelo pip nesta imagem.
FROM python:3.12-slim

WORKDIR /app
RUN pip install --no-cache-dir kokoro-onnx==0.6.1 soundfile

ARG MODELS=https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0
RUN python -c "import urllib.request as u; [u.urlretrieve('$MODELS/'+f, f) for f in ('kokoro-v1.0.onnx','voices-v1.0.bin')]"

COPY tts/server.py .
EXPOSE 9200
CMD ["python", "-u", "server.py"]
