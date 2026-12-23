# VidFind — Backlog de Features

## Prioridade sugerida

1. [ ] Notificações (email / Telegram / webhook)
2. [ ] Compartilhamento de vídeo + ZIP
3. [~] Busca semântica (PR #7, `feature-semantic-search`) + RAG "pergunte ao acervo"
4. [ ] Export de clipes → Edição guiada por LLM
5. [ ] Integração S3 (começar por backup)

---

## Próximo ticket — pendências da busca semântica (pós PR #7)

### Robustez da indexação
- [ ] **Falha silenciosa ao gravar documentos**: o indexer chama `add_documents`/`update_documents`
      sem esperar a task do Meilisearch. Se o Ollama estiver fora/travado, o embedding falha,
      **a task inteira falha e os documentos não entram no índice** (nem por palavra-chave),
      mas o job aparece como concluído. Corrigir: aguardar cada task, tentar de novo com
      backoff e, se persistir, marcar o step como erro (aparece na fila com retry).
- [ ] Mesmo cuidado na manutenção (`run_index_maintenance`): só gravar
      `index_maintenance_version` depois que as tasks terminarem com sucesso.
- [ ] Teste automatizado do caso "Ollama indisponível durante a indexação".

### Validação
- [ ] Teste ponta a ponta com **vídeo novo** enviado via `/upload` na VM `llms-env`
      (transcrição → legendas → cenas → traduções → vetores), conferindo
      `numberOfEmbeddedDocuments` = `numberOfDocuments` ao final.
- [ ] Repetir com o Ollama parado no meio do processamento (valida a correção acima).

### Qualidade
- [ ] **Modelo de visão alucina** (`llava:13b` inventou "máquina de café"): comparar
      `llava:13b` × `qwen2.5vl:7b` × `minicpm-v` × `llama3.2-vision:11b` nos mesmos frames;
      ajustar prompt ("só o que é claramente visível, sem supor objetos") e `temperature` baixa.
      Trocar o modelo exige reprocessar as cenas.
- [ ] Recalibrar `SEMANTIC_MIN_SCORE` (hoje 0,65) com acervo maior e mais variado.
- [ ] Reavaliar `bge-m3` × `paraphrase-multilingual` nesse acervo maior.

### Limpeza na VM `llms-env`
- [ ] Alinhar `/DOCKER/STACKS/vidfind` ao git (`git fetch && git checkout -f <branch>`) — hoje
      os arquivos foram copiados via rsync.
- [ ] Apagar `~/vidfind-backups/meili_v1.7_*.tgz` e `.env.bak-before-bge` quando não forem
      mais necessários.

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
