# VidFind — Backlog de Features

## Prioridade sugerida

1. [~] Criação de imagens com IA (seção 8) — em andamento na branch `feature-images`
2. [ ] Notificações (email / Telegram / webhook)
3. [ ] Compartilhamento de vídeo + ZIP
4. [ ] Integração S3 (começar por backup)
5. [ ] Áudio: upload próprio, extração dos vídeos e melhoria com IA (seção 5)
6. [~] Criação de vídeos com IA, por projetos (seção 6): fases entregues, restam acabamentos
7. [~] Edição de vídeos com LLM, além dos cortes atuais (seção 7)
8. [ ] Conversão de vídeos: legenda, faixas de áudio, container e upscaling (seção 9)
9. [ ] Skill de design e revisão visual, com mais temas (seção 10) — adiado em 2026-12-25, ver depois

Já entregues: busca semântica (PRs #7 e #8), IA sobre o acervo (PR #9), downloader, conversão e
perfis (PRs #10 e #11), cortes, tags e coleções (PRs #12 a #16). O que sobrou de cada tema está
nas seções abaixo. `[~]` = feito em parte.

## Falta validar na VM `llms-env`

- [ ] Área Criar: tirar um quadro e um trecho de um vídeo real do acervo e montar o vídeo final
- [ ] Área Criar: animação aparecendo em Jobs e no Admin, com início, término e total
- [ ] Tokens registrados na tradução e na descrição de cenas com os modelos reais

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

## 5. Áudio

Objetivo: tratar áudio como conteúdo do acervo (subir e buscar), tirar o áudio dos vídeos no formato
escolhido e melhorar o resultado com IA.

### 5.1 Upload de áudio (tela própria)

- [ ] Tela separada do upload de vídeo, com envio em partes e retomada (mesma base do `/upload`)
- [ ] Formatos de entrada: MP3, M4A/AAC, WAV, FLAC, OGG/Opus
- [ ] Pipeline: transcrição → `.srt` → traduções → índice de falas (sem etapa de cenas)
- [ ] Busca, "Perguntar", tags e coleções valem para áudio também
- [ ] Página do áudio: player, transcrição clicável e downloads

### 5.2 Extrair áudio dos vídeos

- [ ] Botão na página do vídeo (e depois em lote, na lista)
- [ ] Usuário escolhe um ou mais formatos: MP3, OGG (Vorbis ou Opus), WAV, FLAC, M4A/AAC
- [ ] Ajustes por formato: bitrate, taxa de amostragem, mono/estéreo
- [ ] Vídeo inteiro ou só um trecho (início/fim)
- [ ] Roda na fila do worker; o original não muda; download quando ficar pronto
- [ ] Vídeo sem faixa de áudio: opção desativada, com o motivo na tela
- [ ] Vídeo com várias faixas de áudio: escolher quais extrair

### 5.3 Melhorar o áudio com IA

- [ ] Redução de ruído e realce de voz
- [ ] Separar voz e música/fundo
- [ ] Normalizar volume (`loudnorm` do ffmpeg, não precisa de IA)
- [ ] Prévia antes/depois de um trecho antes de processar tudo
- [ ] Resultado é sempre um arquivo novo
- [ ] Vale para áudio enviado e para áudio extraído de vídeo
- [ ] Antes de escolher o modelo, comparar na VM (RTX 3060 12GB): qualidade, tempo por minuto, VRAM,
      CPU sem placa e licença. Candidatos (não verificados): DeepFilterNet, Resemble Enhance, Demucs
- [ ] Como no upscaling: catálogo de motores, o que o servidor não roda aparece desativado com o motivo

### 5.4 Criar áudios com IA (baixa prioridade, a avaliar)

- [ ] Gerar narração, música ou efeitos a partir de texto; avaliar modelos, VRAM e licença antes
      (a narração dos projetos de vídeo está na seção 6)

### A decidir

- [ ] "Melhorar com IA" é só o som, ou também a transcrição/texto (pontuação, resumo, capítulos)?
- [x] Áudio extraído vira item do acervo, sem transcrição própria, para a busca não repetir cada trecho

### Entrega

- [ ] Explicação na tela, `docs/INSTALL.md` e `scripts/install.sh` atualizados

## 6. Criação de vídeos (projetos)

Status: fases 0 a 4 entregues (PRs #20 a #27, `docs/CREATION.md`); conferido no código em 2026-12-25.
Falta medir o roteiro com o modelo real na VM.
Objetivo: cadastrar os elementos uma vez e a IA criar vários
vídeos que se mantêm consistentes entre si.

### 6.1 Conceitos

- **Elemento**: personagem e ambiente abaixo são tipos de elemento (ver 6.2.1); um projeto usa 0 ou N
- **Projeto**: todo vídeo criado pertence a um. Guarda enredo, formato (16:9, 9:16), duração alvo,
  idioma e os elementos que usa
- **Personagem** (0 ou N por projeto): idade aparente, altura, corpo, cor da pele, olhos, rosto, cabelo,
  barba, marcas, acessórios, figurino (vários), voz e **imagens de referência**. Personalidade é
  opcional (temperamento, jeito de falar, bordões)
- **Ambiente**: local, época, hora do dia, clima, luz, paleta, objetos fixos, imagens de referência
- **Tipo de cena** (diálogo, ação, apresentação...), **tipo de filmagem** (plano, ângulo, movimento de
  câmera, lente) e **estilo** (realista, animação, cores, ritmo)
- **Enredo**: texto livre → a LLM propõe o roteiro em cenas; a pessoa edita
- **Cena** (a "parte"): personagens, ambiente, ação, falas, câmera, duração. Cada uma é gerada,
  revisada e refeita sozinha
- **Vídeo final**: montagem das cenas aprovadas

### 6.2 Regras

- [x] Todo cadastro tem campos estruturados **e** um campo livre; só o nome é obrigatório
- [x] Elementos ficam numa biblioteca reutilizável entre projetos
- [~] Cadastros versionados; cada geração grava prompt, motor e `seed` (falta gravar a versão do cadastro usada)
- [x] Isolamento por usuário e compartilhamento `use`/`edit`, como nas receitas
- [x] O servidor monta o prompt a partir dos cadastros (a LLM não redescreve o personagem a cada cena)

### 6.2.1 Elementos com aprovação visual

Um mesmo cadastro e um mesmo fluxo para qualquer **elemento** visual: pessoa, animal (cachorro...),
veículo (carro...), objeto, ambiente e o que mais a pessoa quiser.

- [x] Tipos de elemento com campos próprios, sempre com campo livre
- [~] Tipo "outro" existe; falta o admin criar tipos e campos sem mudar código
- [x] Personalidade/comportamento opcional para pessoas e animais
- [x] Folha de referência conforme o tipo (vistas em `shared/imagegen.py: VIEWS`)
- [x] Aviso na tela (pt/en/es), ao juntar vários elementos, de que o modelo pode misturar características
- [x] Vários elementos na mesma cena (até 3 como imagem; os outros entram pela descrição)
- [x] Lote de até 4 opções, cada uma com seu `seed`
- [x] Gerar mais, escolher a melhor e pedir ajuste em texto, editando a imagem escolhida
- [x] Ajustar os campos do cadastro e gerar de novo
- [x] Histórico das opções, para voltar a uma anterior
- [x] Folha de referência a partir da imagem aprovada; a pessoa aprova as vistas
- [x] Enviar foto/desenho próprio (ou um quadro do acervo) como ponto de partida
- [x] Mudar a referência não altera cenas já prontas

### 6.3 Pipeline

enredo → roteiro em cenas (LLM, JSON validado) → **aprovação** → imagem-chave de cada cena (com as
referências) → **aprovação** → animar a imagem → narração/falas (TTS) → montagem (ffmpeg)

- [~] Gerar em partes de poucos segundos, na fila do worker (feito); falta pausar/retomar (só cancela o que espera)
- [ ] Prévia em baixa resolução; a final só nas cenas aprovadas (depois upscaling)
- [x] Refazer uma cena não refaz as outras
- [x] Serviço opcional de geração (`imagegen`, ComfyUI); sem ele a tela mostra o recurso desativado com o motivo
- [~] Um modelo pesado na GPU por vez: vale para a fila do worker, não para o chat/embeddings do Ollama
- [ ] Vídeo criado pode virar item do acervo, marcado como gerado por IA

### 6.4 Modelos candidatos (RTX 3060 12GB)

Levantados em 2026-12-25 em fontes de terceiros: **nenhum medido**; conferir VRAM e licença na página
oficial antes de adotar.

| Função | Começar com | Comparar | Observação |
|---|---|---|---|
| Roteiro e plano (LLM) | `qwen2.5:7b` (já instalado) | `gemma4:12b`, `qwen3.5:9b`, `mistral-nemo:12b` | usar saída com JSON schema do Ollama |
| Imagem-chave e personagem | Qwen-Image-Edit 2511 (FP8/GGUF) | FLUX.2 Klein | é o que sustenta a consistência |
| Imagem → vídeo | Wan 2.2 (5B; Apache 2.0) | LTX-2.x (som junto; licença própria), Wan VACE 1.3B (referências) | 14B só em GGUF, mais lento |
| Narração pt-BR | Chatterbox (finetune pt-BR) | Qwen3-TTS; Kokoro (voz fixa, leve) | F5-TTS pt-BR é não comercial |

Provedor remoto (LLM e geração de vídeo pagos) fica como alternativa futura, junto do `kind=remote`.

### 6.4.1 Outros candidatos avaliados (2026-12-25, fontes de terceiros, sem medição)

| Modelo | Serve para | Licença |
|---|---|---|
| Qwen-Image 2.1 | foto | só pesquisa / não comercial (2512 e Edit 2511: Apache 2.0) |
| FLUX.2 Klein 9B | foto | não comercial; o **4B** é Apache 2.0 |
| FLUX.1 Dev | foto | não comercial (conferir o que vale para as imagens geradas) |
| SD 3.5 Medium | foto | Community License: comercial até US$ 1 mi/ano de receita |
| SDXL e finetunes (Juggernaut, RealVis, Illustrious) | foto / anime | varia por finetune: conferir um a um |

Ferramentas: **ComfyUI** como motor (API, imagem e vídeo, serviço próprio no compose); Wan2GP como
alternativa para vídeo em pouca VRAM (tem headless/API; a licença exige avisar que ele é usado);
SwarmUI/Forge são interfaces e StabilityMatrix é instalador de desktop: não entram no VidFind.

- [~] Catálogo de motores com a licença visível (feito); falta o admin escolher o padrão e desligar motores
- [x] Mostrar a licença do motor na hora de gerar e guardar, em cada arquivo, qual motor foi usado,
      para a pessoa saber o que pode vender

### 6.5 Riscos

- Personagem idêntico entre cenas não é garantido: imagem de referência aprovada reduz a variação, e a
  pessoa precisa poder refazer a cena
- Tempo de geração local pode ser de vários minutos por cena: medir antes de prometer duração
- Referência de pessoa real (rosto ou voz): exigir consentimento e marcar a saída como gerada por IA
  (**ainda não há** pedido de consentimento na tela nem marca no vídeo/imagem)

### 6.6 Fases

0. [x] (2026-12-25: FLUX.2 Klein 4B 9–38 s/imagem; Qwen-Image-Edit 80–130 s; consistência boa) Prova na VM: 1 pessoa, 1 cachorro, 1 carro e 1 ambiente (juntos em parte das cenas), 3 cenas, medir consistência, tempo e VRAM
1. [x] Cadastros + projeto + enredo → roteiro editável (só LLM, já útil sem gerar vídeo)
2. [x] Imagens-chave por cena (storyboard), com aprovação visual dos elementos
3. [x] Animação, narração e montagem
4. [x] Edição das partes, música, transições, referências por cena — feito: trilha enviada pela pessoa e
   esmaecer (2026-12-25); escolher as referências por cena e aparar os trechos

### 6.7 Ebook (outra saída do mesmo projeto)

Reaproveita elementos, referências, enredo e aprovação; não precisa dos modelos de vídeo.

- [x] O projeto escolhe a saída: vídeo, ebook ou os dois (mesmo enredo e mesmos personagens)
- [x] Capítulos e páginas escritos pela LLM em partes, editáveis e aprovados um a um
- [x] Ilustrações a partir das folhas de referência, com refazer por página; capa
- [x] Manter resumo do enredo e das fichas entre capítulos, para o texto não se contradizer
- [~] Modelos de página (ilustrado e romance feitos; falta quadrinhos) e exportação em EPUB, PDF e HTML
- [~] Audiolivro M4B/MP3 com capítulos feito (2026-12-25, uma voz); falta a voz de cada personagem
- [~] Formatos: PDF, EPUB, HTML, audiolivro (M4B/MP3) feitos; falta avaliar DOCX, CBZ (quadrinhos) e EPUB com
      narração sincronizada
- [x] Admin libera a geração de ebooks por perfil de usuário (e quais formatos); formato ou recurso
      indisponível aparece desativado com o motivo
- Entrega sugerida: logo após a fase 2 (storyboard), antes da animação

### A decidir

- [x] Estilo do primeiro alvo: realista (decidido em 2026-12-25)
- [ ] Duração e formato típicos
- [ ] Sincronia labial (hoje só narração, uma voz por vídeo)
- [ ] Aceita provedor pago como opção?
- [x] Uso comercial (decidido em 2026-12-25): tudo o que o app gerar pode ser vendido. O catálogo só
      traz modelos cuja licença permite uso comercial; os "não comerciais" (FLUX.2 Klein 9B, FLUX.1 Dev,
      Qwen-Image 2.1, F5-TTS pt-BR) ficam de fora. Licença com limite de receita (SD 3.5, LTX) entra
      com aviso do limite

## 7. Edição de vídeos com LLM

Já existe (seção 4): plano `cut`/`remove_silence`/`vertical`/`burn_subtitles`, sugestão de cortes,
receitas e aprovação. Falta:

- [ ] Edição por conversa: ajustar o plano em várias mensagens ("tira o começo", "encurta a parte 2")
- [~] Linha do tempo na tela: na área Criar dá para reordenar e aparar cenas; falta a linha do tempo
- [~] Juntar trechos de vários vídeos do acervo: feito à mão, uma cena por trecho; falta montar por tema
      a partir da busca
- [~] Transições, trilha e narração (área Criar); falta título/texto na tela, marca d'água e vinhetas
- [ ] Edição generativa (trocar fundo, remover objeto, estender cena): pesquisar modelo; depende da seção 6
- [ ] Manter as regras atuais: catálogo fechado de operações, original intocado, aprovação humana

## 8. Criação de imagens

Objetivo: gerar e editar imagens com IA a partir de texto, sem precisar criar um projeto de vídeo.
Usa o mesmo serviço, catálogo de modelos e licenças da seção 6 (6.2.1, 6.4 e 6.4.1).

- [x] Projeto de imagens (Área criativa > Imagens): descrição → opções, "gerar mais" e histórico
- [x] Ajustar a imagem escolhida por texto, sem sobrescrever
- [x] Partir de imagem própria ou de um quadro de vídeo do acervo
- [x] Proporção e tamanho (1:1, 16:9, 9:16, 4:5, 3:2, 2:3); ampliar 2×–4× com os motores de upscaling
- [x] Usar como referência de um elemento; baixar em PNG, JPG ou WebP
- [~] Usos: ilustração, capa e elementos (feitos); falta a miniatura do vídeo
- [~] Fila, prompt/motor/`seed`, isolamento e marca de IA nos metadados (PNG/JPG); falta a marca no WebP e nos vídeos
- [x] Sem o serviço de geração, a tela mostra o motivo
- [~] Explicação na tela e `docs/CREATION.md` (feitos; o instalador já liga `imagegen` e `upscaling`)
- [ ] Validar na VM: tamanhos grandes (VRAM e tempo) e ampliação com os modelos reais
- [ ] Imagens no acervo: guardar e indexar imagens (busca por descrição e tags) e poder escolhê-las em
      elementos e cenas, como já se faz com os vídeos

---

## 9. Conversão de vídeos

Já existe: perfis de conversão (H.264/H.265, resolução, qualidade, fps, áudio), ajustes de saída nos
cortes, legenda queimada sem estilo configurável e upscaling em cortes ou no vídeo inteiro. Falta uma
tela de conversão que junte tudo, gerando sempre um arquivo novo.

### 9.1 Imagem

- [ ] Upscaling dentro da conversão, com os motores da seção Upscaling
- [ ] Resolução, codec, qualidade e fps (reaproveitar os perfis)

### 9.2 Legendas

- [ ] Escolher a legenda (idioma original, traduções ou `.srt` enviado)
- [ ] Modo: queimada na imagem ou faixa embutida que liga/desliga
- [ ] Estilo da queimada: cor do texto, contorno, fundo (cor e opacidade), fonte, tamanho e posição
- [ ] Prévia de um quadro/trecho com o estilo; salvar estilos para reutilizar
- [ ] Mais de uma faixa embutida (um idioma por faixa); escolher a padrão. A faixa embutida não
      preserva todo o estilo em qualquer container (MKV com ASS preserva; MP4 não)

### 9.3 Faixas de áudio

- [ ] Listar as faixas do arquivo (idioma, codec, canais)
- [ ] Remover, adicionar (arquivo enviado ou áudio da seção 5) e substituir faixas
- [ ] Escolher a faixa padrão, nomear o idioma e ajustar o sincronismo (atraso)
- [ ] Volume/normalização; opção de mixar (ex.: trilha de fundo) em vez de adicionar faixa

### 9.4 Container

- [ ] Saída em MP4, MKV, MOV ou WebM
- [ ] Trocar só o container sem recodificar (remux) quando os codecs permitirem: rápido e sem perda
- [ ] Combinação inválida aparece desativada com o motivo (ex.: WebM exige VP8/VP9/AV1 com Vorbis/Opus)
- [ ] Avisar quando a saída não toca no navegador (ex.: MKV): só download

### Regras

- [ ] O original não muda; roda na fila do worker, com opções de listas fechadas (sem comando ffmpeg livre)
- [ ] Explicação na tela, `docs/INSTALL.md` e `scripts/install.sh` atualizados

### A decidir

- [ ] Vale também para lote (vários vídeos) e para Upload/Downloader, ou só na página do vídeo?

---

## 10. Design da aplicação (alta prioridade)

Objetivo: deixar a aplicação mais bonita e melhorar as telas.

- [ ] Adicionar uma skill de design ao projeto (`.claude/skills`), com os padrões visuais do VidFind,
      para guiar a revisão e as telas novas
- [ ] Revisar tela por tela (`/`, `/video`, `/upload`, `/admin`, `/profile`, `/login` e o painel de jobs):
      hierarquia, espaçamento, consistência, estados vazios, uso no celular e acessibilidade
- [ ] Mais temas além de `nocturne`, `ocean`, `palenight` e `onedark` (incluir ao menos um claro)
- [ ] Manter as regras do `FRONTEND.md`: JS/CSS puro sem build, cores por variáveis e textos em pt/en/es
- [ ] Atualizar o `FRONTEND.md` com o que mudar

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

---

## 11. Ideias anotadas em 27/12/2026 (a priorizar)

Só registro: nada aqui foi implementado nem medido. Viabilidade é uma avaliação inicial; modelos e licenças
precisam ser conferidos antes (só modelos com licença que permite uso comercial).

### 11.1 Reconhecimento de rostos e cadastro de pessoas e coisas

Buscar nos vídeos por uma pessoa (ou um objeto) cadastrada.

- [ ] A cada processamento, detectar rostos e guardar os encontrados num cadastro
- [ ] Quadros analisados: a pessoa escolhe de **10% a 100%**, vendo a estimativa de tempo antes
- [ ] Cadastro com as aparições: vídeo, segundos, quadro recortado e posição na imagem; a mesma pessoa em
      vários momentos e vários vídeos
- [ ] Rosto já cadastrado é reconhecido sozinho; desconhecido fica para vincular a um cadastro (novo ou existente)
- [ ] A partir de um cadastro, **procurar rostos parecidos** já guardados e ligar vários vídeos e quadros de uma vez,
      **sem reprocessar** (guardar o vetor de cada rosto detectado)
- [ ] Juntar e separar cadastros; corrigir reconhecimento errado
- [ ] Cadastro também de coisas (objetos, logotipos, locais)
- [ ] Busca e assistente: "em quais vídeos aparece Fulano?", com o instante

Viabilidade: possível localmente. Candidatos a conferir: YuNet + SFace (OpenCV). Os modelos prontos do
InsightFace são, até onde sabemos, só para uso não comercial.

**Privacidade (LGPD):** rosto é dado biométrico, considerado sensível. Nascer desligado, admin decide quem usa,
apagar a pessoa apaga os vetores e recortes, nada sai do servidor, e documentar a base legal de quem instalar.

### 11.2 Análise de expressões faciais

- [ ] Marcar a expressão aparente (sorriso, surpresa, neutro…) por rosto e instante; buscar por ela
- Viabilidade: possível, com erro considerável. Mostrar como "expressão aparente", não como emoção da pessoa.

### 11.3 Upload de imagem com análise

- [ ] Enviar imagem (e lotes) e processar: rostos (11.1), **lista de objetos** e **descrição**
- [ ] Imagens entram no acervo e na busca (liga com o item "Imagens no acervo" da seção 8)
- Viabilidade: a descrição aproveita o modelo de visão já usado nas cenas. Para objetos, conferir licença
  (Ultralytics YOLO é AGPL; avaliar RT-DETR, YOLOX ou OWLv2).

### 11.4 Onde foi tirada a foto ou filmado o vídeo

- [ ] Ler o GPS dos metadados (EXIF na imagem, tags do contêiner no vídeo) e mostrar no mapa
- [ ] Sem GPS: sugerir o local a partir do que aparece (placas, pontos conhecidos), marcado como palpite
- [ ] Agrupar e filtrar por local; local cadastrado manualmente
- Viabilidade: com GPS é confiável (muitos arquivos não têm, e redes sociais removem). Só pela imagem é pouco
  confiável, salvo lugares muito conhecidos.

### 11.5 Distância de objetos

- [ ] Estimar profundidade: o que está perto ou longe; distância aproximada
- Viabilidade: ordem relativa (perto/longe) é razoável; metros com uma câmera só é aproximado e pede calibração.

### 11.6 Conversor completo (amplia a seção 9)

Aprovado em 27/12/2026 a partir de protótipo clicável: menu próprio, passos Mídia → Saídas → Conversão, perfis prontos e
personalizados, várias faixas de áudio.

- [x] **Fase 1 — vídeo** (branch `redesign-dec-2026-converter`): tela, contêiner, codecs, resolução, fps, qualidade ou
      bitrate, troca de contêiner sem recodificar, faixas de áudio com idioma e atraso, perfis pessoais, fila
- [ ] Estimativa de tamanho por amostras (hoje é uma conta aproximada)
- [ ] Upscaling com os motores de IA (hoje amplia com Lanczos)
- [x] **Fase 2 — áudio** na mesma tela: formatos, corte, fade, volume, faixa; a exportação da aba Arquivos passou para
      a fila (branch `redesign-dec-2026-converter-2-3`)
- [x] **Fase 3 — imagens**: formato, tamanho máximo, qualidade, metadados e GPS (mesma branch)
- [x] **Fase 4 — lote**: até 50 arquivos do mesmo tipo, pelo conversor ou pelo Acervo; o que não serve é pulado com o
      motivo; acompanhamento e cancelamento do lote (branch `redesign-dec-2026-converter-4-5`)
- [x] **Fase 5 — legendas** (queimada com estilo ou embutida) e legendas do original (mesma branch)
- [x] Áudio tirado de vídeo vira item do acervo (um por faixa ou trecho), com página própria; a fala vem do vídeo
- [x] Capturar um quadro do vídeo como imagem do acervo, ligada ao vídeo e ao instante
- [x] Cópia para web automática para o que o navegador não abre, e seletor do que assistir no player
- [x] Áudio e imagem no mesmo modelo de tela do vídeo
- [ ] Escolher o formato (FLAC, MP3…) a ouvir na página do áudio; comentários em imagens
- [ ] Admin desligar a cópia para web automática
- [ ] Capturar vários quadros de uma vez (a cada N segundos) e usar o quadro capturado como miniatura
- [x] Taxa de quadros constante/variável: medida, filtrada e mantida ou fixada na conversão
- [ ] Taxa constante também nas outras conversões (versões geradas no envio e cortes)
- [ ] Medir a taxa das conversões feitas antes desta mudança

### 11.7 Edição de áudio (nível Audacity)

- [ ] Começar pelo essencial: forma de onda, cortar, juntar, fade, volume, normalizar e reduzir ruído
- [ ] Depois: várias faixas, efeitos
- Extrair áudio dos vídeos **ainda não existe** (planejado em 5.2). Um editor completo é um projeto grande.

### 11.8 Lotes

- [ ] Enviar vários arquivos de uma vez (hoje o envio pela tela é um por vez; a pasta de rede já importa vários)
- [ ] Processar em lote: selecionar no Acervo e converter, reprocessar, extrair áudio, mover ou marcar
- [ ] Acompanhar o lote como um todo na Fila de processamento (hoje é na tela do lote, no conversor)

### 11.9 Upload sem conversão

- [ ] Deixar explícito na tela uma opção "Manter só o original". Hoje já acontece quando nenhum perfil de
      conversão é marcado, mas não é óbvio; avisar quando o formato não toca no navegador

### 11.10 Gestão de áudio (ficou de fora)

**Anotado em 27/12/2026:** o redesenho não incluiu gestão de áudio. Áudio só aparece como parte do vídeo (faixas na
ficha técnica, transcrição da fala e filtros do Acervo). A seção 5 já planejava upload, extração e melhoria; nada foi feito.

O que se espera de um MAM, além da seção 5:

- [ ] Áudio como item do acervo (WAV/BWF, FLAC, MP3, AAC), com coleção, tags, campos, comentários e revisão
- [ ] Ficha técnica: codec, taxa de amostragem, profundidade de bits, canais e layout, bitrate, duração
- [ ] Metadados embutidos: ID3, BWF e iXML (ler e preservar)
- [ ] Papel e idioma de cada faixa: diálogo, música e efeitos, narração, audiodescrição
- [ ] Player com forma de onda, comentários no instante e prévia leve
- [ ] **Loudness**: LUFS integrado, true peak e faixa de loudness (EBU R128 / ATSC A/85), com normalização
- [ ] Controle de qualidade automático: silêncio longo, clipping, canal mudo, fase invertida
- [ ] Transcrição com identificação de quem fala
- [ ] Extrair, substituir, adicionar e exportar faixas (liga com a seção 9.3)
- [ ] Direitos e licenças de música e voz: autor, ISRC, licença, validade e onde foi usada

#### Plano de entrega (aprovado em 27/12/2026)

- [x] **Fase 1 — upload de áudio:** WAV, FLAC, MP3, M4A, AAC, OGG e Opus no mesmo catálogo dos vídeos; ficha técnica,
      transcrição, busca, player e filtro "Tipo" no Acervo (branch `redesign-dec-2026-audio`)
- [x] **Fase 2 — qualidade:** loudness (LUFS/true peak), forma de onda, silêncio, clipping, canal mudo, fase
      (branch `redesign-dec-2026-audio-2`)
- [x] **Fase 3 — faixas:** extrair áudio dos vídeos, converter, exportar, substituir e adicionar (branch
      `redesign-dec-2026-audio-3`)
- [x] **Fase 4 — metadados e direitos:** ID3/BWF/iXML, função de cada faixa, licenças (branch
      `redesign-dec-2026-audio-4`)
- [x] **Fase 5:** quem fala; cortar, fade e normalizar (branch `redesign-dec-2026-audio-5`)

Ficou de fora: identificar fase/quem fala em faixas além da primeira, nomes de quem fala na busca e nas
exportações de texto, preservar iXML nas conversões e edição em forma de onda (item 11.7).

### 11.8 Eventos com várias faixas de gravação

Ideia de 27/12/2026: um "evento" reúne as gravações de várias câmeras e gravadores do mesmo momento.

- [ ] Cadastrar o evento e juntar nele vídeos e áudios do acervo
- [ ] Sincronizar as faixas (pelo timecode ou pelo áudio), com ajuste manual
- [ ] Assistir lado a lado e trocar de câmera no mesmo instante
- [ ] Gerar um arquivo com várias faixas de vídeo (MKV) ou uma versão editada alternando câmeras


## 12. Inglês como idioma do projeto (decidido em 27/12/2026)

O inglês passa a ser o idioma do projeto e o padrão da aplicação; português e espanhol continuam disponíveis. As
traduções em português no `i18n.js` ficam. Commits e PRs antigos ficam como estão.

- [x] Etapa 1: `CLAUDE.md`, documentação e `.todo/` (com as cópias `.pt-BR.md`)
- [x] Etapa 2: comentários, docstrings, logs, scripts, `.env.example`, arquivos do compose e `web/openapi.py`
- [x] Etapa 3: inglês como padrão da aplicação (interface, `config.json`, texto de reserva no HTML, instalações novas);
      instalações existentes mantêm `pt-BR` como padrão de transcrição
- [x] Etapa 4: prompts em inglês, testados na VM. As respostas da IA seguem o idioma da pergunta (o servidor o
      informa quando consegue distinguir pt/en/es) e, quando não dá para saber, o idioma da interface; os padrões
      de detecção nos três idiomas continuam
