# VidFind — Backlog de Features

## Prioridade sugerida

1. [ ] Notificações (email / Telegram / webhook)
2. [ ] Compartilhamento de vídeo + ZIP
3. [~] Busca semântica (branch `feature-semantic-search`) + RAG "pergunte ao acervo"
4. [ ] Export de clipes → Edição guiada por LLM
5. [ ] Integração S3 (começar por backup)

---

## 1. Notificações de processamento

- [ ] Tabela `notification_channels` (config global no `/admin`: SMTP, bot token Telegram)
- [ ] Tabela `user_notification_prefs` (usuário escolhe canal + eventos)
- [ ] Eventos: job concluído, job falhou, fila vazia, resumo diário
- [ ] Canal **webhook** genérico (n8n, Home Assistant, Discord, ntfy)

## 2. Integração S3 / MinIO

- [ ] Abstração `StorageBackend` (local / S3 / MinIO)
- [ ] Modo **backup/arquivo frio**: RAW vai para S3 após processar, local fica só proxy 720p
- [ ] Modo **origem de ingestão**: bucket como `_inbox`
- [ ] Modo **storage primário** (streaming via presigned URLs) — mais complexo

## 3. Compartilhamento de vídeo

- [ ] Links públicos com token (`/s/<token>`)
- [ ] Expiração, senha opcional, limite de downloads
- [ ] Escopo: `video` | `video+legendas+cenas`
- [ ] ZIP gerado em streaming (`zipstream`), sem arquivo temporário
- [ ] Página pública só de visualização (player + legenda)
- [ ] Compartilhar trecho específico (`t=` início/fim)

## 4. Edição de vídeo com LLM + ffmpeg

LLM gera um **plano de edição** (JSON de cortes); ffmpeg executa. Novo tipo de job no worker.

- [ ] Provider plugável: Ollama / Claude / OpenAI
- [ ] "Corte de 60s com os melhores momentos sobre X" (seleção via SRT + `concat`)
- [ ] Remoção de silêncios/vícios de fala (`silencedetect` + transcrição)
- [ ] Shorts/reels verticais (crop 9:16) com legenda queimada (`subtitles=`)

---

## Busca & descoberta

- [x] Busca semântica/híbrida (embeddings via Ollama `nomic-embed-text` + hybrid search do Meilisearch)
- [ ] "Pergunte ao acervo" (RAG com citações e timestamps clicáveis)
- [ ] Resumo, capítulos e tags automáticos por vídeo (LLM no fim do pipeline)
- [ ] Diarização de falantes (whisperX / pyannote)
- [ ] OCR de frames (texto que aparece na tela)
- [ ] Busca visual com CLIP sobre os frames de cenas
- [ ] Reconhecimento facial opt-in (desligado por padrão)

## Organização

- [ ] Coleções / playlists
- [ ] Favoritos e bookmarks em timestamps com nota
- [ ] Busca salva com alerta ("avise quando vídeo novo mencionar X")
- [ ] Detecção de duplicados (hash perceptual)

## Edição & qualidade

- [ ] Editor de legenda na UI (corrige texto → salva `.srt` → reindexa segmento)
- [ ] Glossário/vocabulário por pasta ou projeto (`initial_prompt` do Whisper)
- [ ] Export de clipe: selecionar trecho no player e baixar MP4 (`ffmpeg -ss -to -c copy`)

## Operação

- [ ] MCP server nativo sobre o OpenAPI existente
- [ ] Métricas Prometheus + healthcheck
- [ ] Painel de fila com ETA
- [ ] Watch folder via inotify (em vez de polling)
- [ ] Agendamento de processamento (ex.: só de madrugada)
- [ ] Audit log (downloads, compartilhamentos)
- [ ] Backup/restore do SQLite + índice Meilisearch
