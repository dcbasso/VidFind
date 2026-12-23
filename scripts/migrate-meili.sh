#!/usr/bin/env bash
# Migra o índice do Meilisearch v1.7 para a versão do docker-compose.yml (v1.15)
# sem reprocessar vídeos: gera um dump na versão antiga e importa na nova.
#
# Uso (com o container ANTIGO ainda rodando, antes de "docker compose up"):
#   ./scripts/migrate-meili.sh
#
# O banco antigo é preservado em /meili_data/data.ms.v1.7-bak (volume meili_data).
set -euo pipefail

CONTAINER=ad-search-meili
NEW_IMAGE=$(grep -oE 'getmeili/meilisearch:[^[:space:]"]+' docker-compose.yml | head -1)
KEY=$(grep -E '^MEILI_MASTER_KEY=' .env 2>/dev/null | tail -1 | cut -d= -f2- || true)
KEY=${KEY:-changeme123}
URL=http://localhost:7700
AUTH=(-H "Authorization: Bearer ${KEY}")

image=$(docker inspect -f '{{.Config.Image}}' "$CONTAINER" 2>/dev/null || true)
if [[ -z "$image" ]]; then
  echo "❌ Container $CONTAINER não encontrado. Instalação nova? Basta 'docker compose up -d'." >&2; exit 1
fi
if [[ "$image" == "$NEW_IMAGE" ]]; then
  echo "✅ $CONTAINER já está em $NEW_IMAGE — nada a migrar."; exit 0
fi
volume=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/meili_data"}}{{.Name}}{{end}}{{end}}' "$CONTAINER")
echo "→ Origem: $image | Destino: $NEW_IMAGE | Volume: $volume"

echo "→ Gerando dump na versão antiga..."
task=$(curl -fsS -X POST "${AUTH[@]}" "$URL/dumps" | grep -oE '"taskUid":[0-9]+' | cut -d: -f2)
while :; do
  info=$(curl -fsS "${AUTH[@]}" "$URL/tasks/$task")
  status=$(grep -oE '"status":"[a-z]+"' <<<"$info" | cut -d'"' -f4)
  [[ "$status" == "succeeded" ]] && break
  [[ "$status" == "failed" ]] && { echo "❌ Dump falhou: $info" >&2; exit 1; }
  sleep 2
done
dump=$(grep -oE '"dumpUid":"[^"]+"' <<<"$info" | cut -d'"' -f4)
echo "  dump: $dump.dump"

echo "→ Parando serviços..."
docker compose stop indexer web meilisearch
docker compose rm -f meilisearch

echo "→ Preservando banco antigo..."
docker run --rm -v "$volume":/meili_data alpine \
  sh -c 'rm -rf /meili_data/data.ms.v1.7-bak && mv /meili_data/data.ms /meili_data/data.ms.v1.7-bak'

echo "→ Importando dump em $NEW_IMAGE (pode demorar)..."
docker run -d --name vidfind-meili-import -p 7799:7700 -v "$volume":/meili_data \
  -e MEILI_MASTER_KEY="$KEY" -e MEILI_ENV=production \
  "$NEW_IMAGE" meilisearch --import-dump "/meili_data/dumps/$dump.dump" >/dev/null
until curl -fsS http://localhost:7799/health >/dev/null 2>&1; do
  if [[ "$(docker inspect -f '{{.State.Running}}' vidfind-meili-import)" != "true" ]]; then
    docker logs vidfind-meili-import | tail -20; docker rm vidfind-meili-import >/dev/null
    echo "❌ Importação falhou. Banco antigo em data.ms.v1.7-bak (renomeie de volta para data.ms)." >&2; exit 1
  fi
  sleep 3
done
docker stop vidfind-meili-import >/dev/null && docker rm vidfind-meili-import >/dev/null

echo "→ Subindo serviços..."
docker compose up -d --build meilisearch web indexer
echo "✅ Migração concluída. O indexer configura o embedder e o Meilisearch vetoriza o acervo em background."
