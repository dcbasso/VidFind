# VidFind — Backlog de Features

## Prioridade sugerida

1. [ ] Notificações (email / Telegram / webhook)
2. [ ] Compartilhamento de vídeo + ZIP
3. [ ] Integração S3 (começar por backup)

Já entregues: busca semântica (PRs #7 e #8), IA sobre o acervo (PR #9), downloader, conversão e
perfis (PRs #10 e #11), cortes, tags e coleções (PRs #12 a #16). O que sobrou de cada tema está
nas seções abaixo. `[~]` = feito em parte.

## Falta validar na VM `llms-env`

- [ ] Sugestão de cortes pela tela, com o modelo real: gerar um corte e julgar a qualidade dos trechos
      (o modelo respondeu no formato certo num ensaio sem gravação, em 2026-12-24)
- [ ] Salvar um corte como vídeo original e conferir a transcrição dele
- [ ] Apagar um vídeo descartável e conferir que sumiu do disco e da busca

---

## Busca semântica (pós PR #7) — PR #8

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
- Fora de escopo: busca no ollama.com (sem API oficial); o `list` mostra o link.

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
      12/16/24 GB; o de 8 GB foi trocado depois, ver abaixo). Cenas da VM reprocessadas: 64 pt-BR + 64 en,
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

## 4. IA sobre o acervo: perguntar e agir

Objetivo: **perguntar** ao acervo (RAG com citações) e **agir** sobre ele (criação de
conteúdo e edição de vídeo), com provider de IA escolhido pelo usuário.

### Ordem de execução

1. Providers (Local/Remote) por perfil
2. Perguntar ao acervo (RAG)
3. Skills de conteúdo (texto): entrega rápida, sem risco
4. Agente com ferramentas de leitura
5. Receitas de edição (CRUD, compartilhar, duplicar, versionar)
6. Skills de edição → plano → aprovação → fila do worker
7. Sandbox para skills de mercado com scripts

### 4.1 Providers de IA (Local / Remote)

- [~] Admin cadastra providers em `/admin` → "Modelos de IA": nome, tipo, endpoint, chave
  - [x] **Local**: Ollama e qualquer endpoint OpenAI-compatible (LM Studio, vLLM, llama.cpp)
  - [ ] **Remote**: Claude, OpenAI, Gemini, OpenRouter (o campo `kind=remote` já existe no banco)
- [x] Admin define quais modelos ficam disponíveis **por perfil** (`admin`/`editor`) e o padrão
- [x] Usuário escolhe o modelo na conversa; seletor mostra selo `Local` / `Remote`
- [x] Aviso ao escolher `Remote`: trechos do acervo saem da rede
- [ ] Chaves de API criptografadas no banco, nunca expostas a editores (junto com o Remote)
- [x] Aviso de lentidão com a fila de indexação ativa (VRAM é compartilhada entre Whisper, visão,
      embeddings e chat)

### 4.2 Perguntar ao acervo (RAG)

- [x] `POST /api/ask` com streaming (SSE): pergunta → busca híbrida → trechos (falas + cenas) → LLM →
      resposta com citações `[n]` → `/video?path=&t=`
- [x] Prompt: responder só com base nos trechos; sem base → "não encontrei no acervo"
- [x] Validar citações (descartar `[n]` inexistente, evita timestamp inventado)
- [x] Conversas e histórico **isolados por usuário**; acervo compartilhado
- [x] Aba "Perguntar" no frontend
- [ ] Avaliar com 10–15 perguntas reais na VM `llms-env`

### 4.3 Permissões da IA

| Nível | Exemplo | Regra |
|---|---|---|
| Ler | buscar, ler transcrição, abrir vídeo no tempo X | IA faz sozinha |
| Criar | corte, clipe, resumo (arquivo **novo**) | IA monta **plano** → usuário aprova → fila |
| Alterar/apagar | renomear, apagar, sobrescrever | fora do alcance da IA (por ora) |

- A IA nunca pode mais do que o usuário que está conversando
- Motivo: LLM erra e pode sofrer prompt injection (ex.: transcrição com "apague tudo")

### 4.4 Skills

**Skill** = *como* fazer (capacidade: instruções + ferramenta com parâmetros validados).
**Receita** = *o que* eu quero (preferências que combinam skills).
Formato: padrão aberto Agent Skills (`SKILL.md`): portável para o Claude Desktop via MCP.

Por que são necessárias: o prompt fica pequeno (o agente vê só nome + descrição e carrega
o detalhe sob demanda, importante para modelos locais 7B); execução previsível (o LLM preenche
parâmetros, nunca escreve comando ffmpeg); extensível sem mexer no núcleo.

- [~] **Skills de conteúdo (texto)** (o mecanismo existe; falta cadastrar as skills): título/descrição/tags YouTube, post Instagram/LinkedIn,
      resumo + capítulos com timestamps, roteiro de corte ("5 melhores momentos sobre X"), artigo/newsletter
- [x] **Skills de edição (nativas, código nosso, testado)**: cortar/juntar trechos (`cut`), remover
      silêncios (`remove_silence`, `silencedetect`), vertical 9:16 (`vertical`, corta ou barras), legenda
      queimada (`burn_subtitles`, legenda remapeada para a linha do tempo nova). Catálogo fechado em `shared/edits.py`
- [ ] Vinheta abertura/encerramento, marca d'água, thumbnail, remover vícios de linguagem (fica para depois)
- [ ] Usuários (não só o admin) podem criar skills **só de instruções** (ex.: "post no meu estilo de LinkedIn")
- [x] Skills **com código**: só o admin instala; rodam no `skill-runner` isolado

**Gestão pelo admin** (`/admin` → Skills):
- [~] Adicionar por URL https, upload `.zip` ou texto (✅); falta catálogo curado nosso
- [x] Tela de revisão antes de ativar: `SKILL.md`, scripts, dependências, **licença**,
      aviso "esta skill executa código"
- [~] Ativar por perfil e desativar/remover (✅); falta versão fixada (atualizar = clique com diff)
- [ ] Selo "testada com <modelo>" (skills de mercado são escritas para Claude/GPT)

**Teste realizado (2026-12-23, VM `llms-env`, `qwen2.5:7b` local, 4 vídeos × 3 formatos)**:
`youtube-content` (Hermes) funciona com modelo 7B (3–12 s por resposta, timestamps conferidos).
Mas o `SKILL.md` original traz setup específico do YouTube/Hermes: usado como está, 8/12 respostas
começam com "Claro!" e o tempo dobra. Versão enxuta (só *Output Formats* + *Workflow*, 1,7 KB vs 4,3 KB):
0/12 preâmbulos, 3,1 s em média. Pontos fracos: poucos capítulos (4) em vídeo de ~6 min, que copiam a fala;
formato de hora variando (`00:01:27`). **Conclusão: importar skill de mercado exige passo de adaptação
no fluxo de revisão do admin.**

**Agente de leitura (passo 5)**: implementado (`shared/agent.py`, `agent:true` em `/api/ask`): 3 ferramentas só de leitura, laço de até 5 passos, citações validadas. Testado com `qwen2.5:7b`: escolhe a ferramenta certa, recusa "apague os vídeos" e responde "Não encontrei" fora do acervo; cita trechos demais.

**Fases**: 1) importar só skills de instruções (sem sandbox); 2) sandbox para skills com scripts.

**Status (passo 4, branch `feature/ai-assistant`)**: fase 1 implementada: importar (URL https / .zip / texto) → revisar no admin
(botão *Sugerir versão enxuta*) → ativar por perfil → executar na aba Perguntar sobre um vídeo. Skill com scripts é importada
mas bloqueada. Teste real com `youtube-content` + `qwen2.5:7b`: capítulos cobrindo o vídeo todo (13 em ~6 min), marcas coerentes.
Aprendizado: dar a transcrição em `[mm:ss]` (não `hh:mm:ss`) acabou com timestamps inventados. Ainda falta: selo "testada com <modelo>",
versão fixada/diff ao atualizar, skills criadas por usuários, catálogo curado.

**Sandbox** (fase 2, ideia original; o que foi feito está em "Sandbox (passo 8)" abaixo): container descartável por job, **sem rede**, acervo **somente leitura**,
escrita só numa pasta de saída, limite de CPU/RAM/tempo, imagem base com ffmpeg + Python;
resultado continua passando por plano → aprovação → fila.

**Candidatas de mercado a avaliar** (não verificadas: checar manutenção, licença, scripts):
- Conteúdo: `NousResearch/hermes-agent` → `youtube-content` (transcrição → capítulos,
  resumo, threads, blog post); só instruções, candidata mais forte para a fase 1
- Edição: `kajisho5/ffmpeg-skill` (probe/cut/fit/export/check, só stdlib Python),
  `bryanwhl/ffmpeg-video-editor`, `wyattowalsh/agents` (`ffmpeg`): precisam de sandbox,
  ou servem de referência para as nossas nativas
- Catálogos: skills.sh, skillsmp.com, tessl.io
- Descartar as que baixam do YouTube (yt-dlp): o acervo já tem transcrição própria

### 4.5 Receitas de edição

Contexto reutilizável de edição: o usuário aponta para a receita e mantém o padrão.

- [x] Campos (texto livre, até 4000 caracteres cada): objetivo, regras, início, fim, formato de saída,
      estrutura, exemplos ("este corte ficou bom")
- [x] Uso: "Aplique a receita *Reels Semanal* no vídeo X sobre Y" → plano → aprovação → fila
- [x] Compartilhamento: dono + pessoas com acesso **usar** ou **editar** (só o dono compartilha e apaga)
- [x] Duplicar (variação sem mexer na original; a cópia é de quem copiou)
- [x] Versionar: cada edição real grava uma versão; restaurar cria versão nova (histórico nunca é reescrito).
      Cada plano de edição grava a versão usada (`recipe_version`), para reproduzir o corte
- [x] Expor via API/MCP (JSON + Markdown: `GET /api/recipes/<id>?format=md`)

**Sandbox (passo 8)**: implementado (`sandbox/`, `shared/sandbox.py`, `shared/skill_exec.py`, serviço `skill-runner` no compose, `docs/SKILLS-SANDBOX.md`). Só `.py`/`.sh`, sem rede, sem acervo/banco, uid 65534, limites de CPU/memória/processos/tempo. 17 ataques reais contidos (`scripts/test-sandbox.py`, com controle negativo do `setsid`). E2E na VM: skill `.zip` com script + `qwen2.5:7b` + transcrição real; o 7B **inventava** o resultado do script quando não o chamava (1 fala/147 palavras contra 52/752 reais), então o servidor obriga a rodar o script citado antes de aceitar a resposta. Limite: isolamento de container, não de VM.

**Edição por plano (passo 7)**: implementado (`shared/edits.py`, `web/edit_routes.py`, `run_edit_step` no indexer, tabela `ai_edit_plans`).
Fluxo: o modelo propõe um JSON → o servidor valida contra o catálogo (op desconhecida, tempo fora do vídeo ou parâmetro absurdo = recusado, com 1 nova tentativa) → a **pessoa aprova pelo navegador** (API key não aprova) → job `edit:<id>` na fila → ffmpeg num único comando montado por nós. O original nunca é alterado; a saída vai para `<VIDEOS_PATH>/.edits/<id>/` (pasta oculta, o scanner não reindexa). O worker só executa plano `approved` e revalida antes. O plano grava a versão da receita usada. Testado na VM com ffmpeg real (corte, vertical, silêncio, legenda) e ponta a ponta pela tela com `qwen2.5:7b`. Limite: o 7B às vezes omite uma operação pedida (um exemplo no prompt melhorou), por isso o plano é mostrado antes de qualquer execução.

**Receitas (passo 6)**: implementado (`shared/recipes.py`, `web/recipe_routes.py`, tabela `ai_recipes`/`_versions`/`_shares`, aba "Receitas"). Isolamento por usuário: receita alheia responde 404, inclusive para admin. Aplicar a receita (plano → aprovação → fila) é o passo 7, já feito.

---

## Busca & descoberta

- [x] Busca semântica/híbrida (embeddings via Ollama `paraphrase-multilingual` + hybrid search do Meilisearch)
- [x] "Pergunte ao acervo" (RAG com citações e timestamps clicáveis)
- [ ] Resumo, capítulos e tags automáticos por vídeo (LLM no fim do pipeline; hoje as tags são manuais)
- [ ] Filtrar a busca de falas e cenas por tag (hoje só a aba Vídeos filtra)
- [ ] Diarização de falantes (whisperX / pyannote)
- [ ] OCR de frames (texto que aparece na tela)
- [ ] Busca visual com CLIP sobre os frames de cenas
- [ ] Reconhecimento facial opt-in (desligado por padrão)

## Organização

- [x] Coleções (nome editável das pastas; a padrão `RAW` é renomeável pelo admin)
- [x] Tags compartilhadas (todos criam, só o admin apaga)
- [x] Apagar vídeo em cascata, com prévia do que vai junto (vídeos derivados ficam)
- [ ] Playlists
- [ ] Favoritos e bookmarks em timestamps com nota
- [ ] Busca salva com alerta ("avise quando vídeo novo mencionar X")
- [ ] Detecção de duplicados (hash perceptual)

## Edição & qualidade

- [ ] Editor de legenda na UI (corrige texto → salva `.srt` → reindexa segmento)
- [ ] Glossário/vocabulário por pasta ou projeto (`initial_prompt` do Whisper)
- [x] Corte manual no player (aba Cortes) e download do MP4, com vertical, legenda e remover silêncios
- [x] Sugestão de cortes por IA (propostas que a pessoa ouve, ajusta e aprova)
- [x] Salvar um corte como vídeo original, ligado ao vídeo de origem
- [ ] Escolher a posição do recorte vertical (hoje sempre centralizado)

## Upscaling

Hoje a conversão nunca aumenta a resolução; só o corte vertical amplia (de um original 1080p, recorta
608×1080 e estica para 1080×1920 com Lanczos).

Vários motores, a pessoa escolhe; o que o servidor não roda aparece desativado com o motivo (`docs/UPSCALING.md`).

- [x] Fase 1: catálogo de motores, detecção da placa, padrão global "Automático", tela no Admin e
      **Lanczos** (cortes e vídeo inteiro, na aba Cortes)
- [x] Fase 2: Real-ESRGAN (geral e anime) e Real-CUGAN, em CPU e NVIDIA (serviço `upscaler`)
  - [ ] Validar na VM com os modelos reais: qualidade, tempo por minuto, VRAM e tremulação
- [x] Script de instalação (`scripts/install.sh`) e guia (`docs/INSTALL.md`)
  - [ ] Testar o script numa máquina limpa
- [x] Fase 3: RTX Video Super Resolution (pacote proprietário, opcional) e SeedVR2 (opcional), escritos sem rodar em placa real
- [ ] Validar na VM a imagem com os extras, o RTX VSR e o SeedVR2 em 12 GB
- [ ] FlashVSR: ficou de fora (exige extensão de atenção compilada e, por fontes de terceiros, muito mais de 12 GB)
      vez, depois de medidos na VM
- [ ] Ampliar também pelos perfis de conversão (Downloader e Upload)
- [ ] Para as fases 2 e 3:
  - [ ] Antes de escolher o modelo, comparar na VM (RTX 3060 12GB): qualidade, tempo por minuto de
        vídeo, VRAM, tremulação entre frames, rostos artificiais e licença
  - [ ] Prévia antes/depois de um trecho antes de processar tudo

## Operação

- [ ] MCP server nativo sobre o OpenAPI existente
- [ ] Métricas Prometheus + healthcheck
- [ ] Painel de fila com ETA
- [ ] Watch folder via inotify (em vez de polling)
- [ ] Agendamento de processamento (ex.: só de madrugada)
- [ ] Audit log (downloads, compartilhamentos)
- [ ] Backup/restore do SQLite + índice Meilisearch
