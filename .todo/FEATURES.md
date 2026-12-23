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
- [x] **Falha silenciosa ao gravar documentos**: o indexer chama `add_documents`/`update_documents`
      sem esperar a task do Meilisearch. Se o Ollama estiver fora/travado, o embedding falha,
      **a task inteira falha e os documentos não entram no índice** (nem por palavra-chave),
      mas o job aparece como concluído. Corrigir: aguardar cada task, tentar de novo com
      backoff e, se persistir, marcar o step como erro (aparece na fila com retry).
- [x] Mesmo cuidado na manutenção (`run_index_maintenance`): só gravar
      `index_maintenance_version` depois que as tasks terminarem com sucesso.
- [x] Teste automatizado do caso "Ollama indisponível durante a indexação".

### Gerenciamento de modelos (feature nova) ✅
- [x] `scripts/models.sh`: `status`, `list` (catálogo curado `presets/models.tsv` + instalado/em uso),
      `list --installed`, `preset`, `set vision|translate|embed|score`, `reprocess-scenes`, `prune`.
- [x] Backup do `.env`, uma linha por chave, recusa com fila ativa (`--wait`), reinício com `--no-deps`.
- [x] Opção de job `replace_scenes`: apaga as cenas antigas do vídeo antes de regravar (só no início;
      retry não apaga de novo).
- [ ] Busca no ollama.com fora de escopo (sem API oficial); o `list` mostra o link.

### Vídeos sem áudio / sem fala
- [x] Etapa de legenda `skipped` (`no_audio` / `no_speech`) em vez de falhar o job; cenas seguem.
- [x] Aviso na fila (`/admin`), na página do vídeo e no upload (legenda desmarcada automaticamente).
- [x] VAD no Whisper (`WHISPER_VAD`) + filtro de frases alucinadas.
- [ ] Validar com os vídeos de produto enviados pelo usuário (com e sem áudio, só música).

### Validação
- [x] Teste ponta a ponta com **vídeo novo** enviado via `/upload` na VM `llms-env`
      (transcrição → legendas → cenas → traduções → vetores), conferindo
      `numberOfEmbeddedDocuments` = `numberOfDocuments` ao final.
- [x] Repetir com o Ollama parado no meio do processamento (valida a correção acima).
      _2026-12-23, VM `llms-env`: upload novo → `videos` 48/48 e `video_scenes` 47/47 embedados;
      Ollama parado durante as legendas → job `failed` ("Ollama indisponível…") em ~9 min;
      Ollama religado + retry → `completed`, `videos` 80/80, `video_scenes` 85/85._

### Qualidade
- [x] **Modelo de visão alucina** (`llava:13b` inventou "máquina de café"): comparar
      `llava:13b` × `qwen2.5vl:7b` × `minicpm-v` × `llama3.2-vision:11b` nos mesmos frames;
      ajustar prompt ("só o que é claramente visível, sem supor objetos") e `temperature` baixa.
      Trocar o modelo exige reprocessar as cenas.
      _Comparação 2026-12-23 (VM, 6 frames, prompt atual × restrito + temperature 0,1): cena real =
      cozinha com pendentes, armários de madeira e ilha de mármore preto. `llava:13b` inventa
      escritório/estante/livros e recusou 1 frame (~6–14 s/frame); `qwen2.5vl:7b` acerta o ambiente
      em 12/12 (~1–2,5 s); `minicpm-v` acerta o ambiente mas com português ruim e detalhes inventados
      ("gravata preta"); `llama3.2-vision:11b` não carrega no Ollama atual (arquitetura `mllama`).
      Decisão: `qwen2.5vl:7b` + prompt restrito + `OLLAMA_VISION_TEMPERATURE=0.1` (padrão e presets
      12/16/24 GB; o de 8 GB segue `llava:7b`, sem teste). Cenas da VM reprocessadas: 64 pt-BR + 64 en,
      128/128 com vetores, nenhuma menção a escritório/estante/livros/café._
- [ ] Testar `llama3.2-vision:11b` quando o Ollama voltar a suportar a arquitetura `mllama` (falha na 0.40.25).
- [x] 2ª comparação de visão com mais vídeos (10 frames de 8 entrevistas novas):
      _`qwen2.5vl:7b` 10/10 e detalhado; `minicpm-v` correto porém vago; `qwen2.5vl:3b` omite os óculos
      e inventa "recepção", "cadeira/calça de couro". Mantido `qwen2.5vl:7b` como padrão._
- [x] Preset `nvidia-8gb` passa a usar `qwen2.5vl:3b` (no lugar do `llava:7b`); ressalva: inventa detalhes.
- [x] Calibração de `SEMANTIC_MIN_SCORE` e `bge-m3` × `paraphrase-multilingual` (18 vídeos, 554 falas, 374 cenas):
      _`paraphrase-multilingual`: relevantes 0,75–0,92, distratores (futebol, bolo, pneu…) até 0,62 nas cenas
      e até 0,71 nas falas → 0,65 deixa passar ruído nas falas; **0,72** corta todos os distratores.
      `bge-m3`: top resultados das falas um pouco melhores, mas separa pior (distratores 0,68–0,76) — mantido o atual._
- [x] Padrão de `SEMANTIC_MIN_SCORE` sobe de 0,65 para 0,72.
- [ ] Repetir tudo com acervo variado (cenas externas, produtos, texto na tela): hoje são todas entrevistas no mesmo local.

### Limpeza na VM `llms-env`
- [x] Alinhar `/DOCKER/STACKS/vidfind` ao git (`git fetch && git checkout -f <branch>`) — hoje
      os arquivos foram copiados via rsync.
- [x] Apagar `~/vidfind-backups/meili_v1.7_*.tgz` e `.env.bak-before-bge` quando não forem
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
