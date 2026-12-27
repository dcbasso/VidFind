#!/usr/bin/env bash
# Migrates the Meilisearch v1.7 index to the version in docker-compose.yml (v1.15)
# without reprocessing videos: creates a dump on the old version and imports it into the new one.
#
# Usage (with the OLD container still running, before "docker compose up"):
#   ./scripts/migrate-meili.sh
#
# The old database is kept in /meili_data/data.ms.v1.7-bak (meili_data volume).
set -euo pipefail

CONTAINER=ad-search-meili
NEW_IMAGE=$(grep -oE 'getmeili/meilisearch:[^[:space:]"]+' docker-compose.yml | head -1)
KEY=$(grep -E '^MEILI_MASTER_KEY=' .env 2>/dev/null | tail -1 | cut -d= -f2- || true)
KEY=${KEY:-changeme123}
URL=http://localhost:7700
AUTH=(-H "Authorization: Bearer ${KEY}")

image=$(docker inspect -f '{{.Config.Image}}' "$CONTAINER" 2>/dev/null || true)
if [[ -z "$image" ]]; then
  echo "❌ Container $CONTAINER not found. New installation? Just run 'docker compose up -d'." >&2; exit 1
fi
if [[ "$image" == "$NEW_IMAGE" ]]; then
  echo "✅ $CONTAINER is already on $NEW_IMAGE — nothing to migrate."; exit 0
fi
volume=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/meili_data"}}{{.Name}}{{end}}{{end}}' "$CONTAINER")
echo "→ Source: $image | Target: $NEW_IMAGE | Volume: $volume"

echo "→ Creating a dump on the old version..."
task=$(curl -fsS -X POST "${AUTH[@]}" "$URL/dumps" | grep -oE '"taskUid":[0-9]+' | cut -d: -f2)
while :; do
  info=$(curl -fsS "${AUTH[@]}" "$URL/tasks/$task")
  status=$(grep -oE '"status":"[a-z]+"' <<<"$info" | cut -d'"' -f4)
  [[ "$status" == "succeeded" ]] && break
  [[ "$status" == "failed" ]] && { echo "❌ Dump failed: $info" >&2; exit 1; }
  sleep 2
done
dump=$(grep -oE '"dumpUid":"[^"]+"' <<<"$info" | cut -d'"' -f4)
echo "  dump: $dump.dump"

echo "→ Stopping services..."
docker compose stop indexer web meilisearch
docker compose rm -f meilisearch

echo "→ Preserving the old database..."
docker run --rm -v "$volume":/meili_data alpine \
  sh -c 'rm -rf /meili_data/data.ms.v1.7-bak && mv /meili_data/data.ms /meili_data/data.ms.v1.7-bak'

echo "→ Importing the dump into $NEW_IMAGE (may take a while)..."
docker run -d --name vidfind-meili-import -p 7799:7700 -v "$volume":/meili_data \
  -e MEILI_MASTER_KEY="$KEY" -e MEILI_ENV=production \
  "$NEW_IMAGE" meilisearch --import-dump "/meili_data/dumps/$dump.dump" >/dev/null
until curl -fsS http://localhost:7799/health >/dev/null 2>&1; do
  if [[ "$(docker inspect -f '{{.State.Running}}' vidfind-meili-import)" != "true" ]]; then
    docker logs vidfind-meili-import | tail -20; docker rm vidfind-meili-import >/dev/null
    echo "❌ Import failed. Old database in data.ms.v1.7-bak (rename it back to data.ms)." >&2; exit 1
  fi
  sleep 3
done
docker stop vidfind-meili-import >/dev/null && docker rm vidfind-meili-import >/dev/null

echo "→ Starting services..."
docker compose up -d --build meilisearch web indexer
echo "✅ Migration complete. The indexer configures the embedder and Meilisearch vectorizes the archive in the background."
