FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y ffmpeg fonts-dejavu-core && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir requests meilisearch tqdm

COPY shared/ shared/
COPY indexer/indexer.py .

CMD ["python", "indexer.py"]
