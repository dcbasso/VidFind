FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# curl-cffi: mimics a browser (TikTok and others require it). deno: JavaScript runtime that YouTube requires.
RUN pip install --no-cache-dir "yt-dlp[default,curl-cffi,deno]"

COPY shared/ shared/
COPY downloader/downloader.py .

CMD ["python", "-u", "downloader.py"]
