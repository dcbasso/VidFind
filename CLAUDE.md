# Ad-Search — Contexto do Projeto

## O que é

**VidFind** — sistema para indexar e buscar por texto o conteúdo falado em vídeos de um acervo local. Transcreve os vídeos com Whisper, salva legendas `.srt`, indexa os segmentos no Meilisearch e expõe uma interface web de busca com retorno de timestamp.

## Arquitetura (4 serviços Docker)

```
ad-search/
├── docker-compose.yml
├── .env                        ← VIDEOS_PATH + MEILI_MASTER_KEY
├── indexer/
│   ├── Dockerfile
│   └── indexer.py              ← pipeline de transcrição e indexação
└── web/
    ├── Dockerfile
    ├── app.py                  ← API Flask (busca + filtros)
    └── templates/index.html    ← frontend de busca
```

| Serviço          | Imagem / Build         | Porta | Função                                      |
|------------------|------------------------|-------|---------------------------------------------|
| `meilisearch`    | getmeili/meilisearch   | 7700  | Motor de busca full-text                    |
| `whisper-worker` | openai-whisper-asr-webservice | 9000 | Transcrição de áudio para SRT via HTTP |
| `indexer`        | ./indexer              | —     | Job único: percorre vídeos, transcreve, indexa |
| `web`            | ./web                  | 8080  | Interface de busca (Flask + Jinja2)         |

## Pipeline do indexador (`indexer/indexer.py`)

1. Aguarda Meilisearch e Whisper ficarem disponíveis
2. Percorre recursivamente `VIDEOS_PATH` buscando `.mp4 / .mov` (ignora pastas ocultas)
3. Para cada vídeo, pula se já tem `.srt` salvo **e** está indexado no Meilisearch
4. Extrai áudio com `ffmpeg` → WAV PCM 16kHz mono (arquivo temporário)
5. Envia o WAV para `POST /asr?output=srt&language=pt` no Whisper
6. Salva o `.srt` em volume separado (`srt_data`), espelhando a estrutura de pastas
7. Parseia o SRT em segmentos e indexa no Meilisearch com os campos:
   - `id` (MD5 do caminho + índice do segmento)
   - `video_path`, `video_name`, `folder`
   - `srt_path`, `start`, `end`, `timestamp`
   - `text` (fala transcrita — campo de busca principal)
   - `context` (segmento + vizinhos; só alimenta o embedding da busca semântica)

## API web (`web/app.py`)

- `GET /` — serve `index.html`
- `GET /video` — serve `video.html` (página de detalhe de vídeo): player com legenda, linha do tempo (falas/cenas/cortes, por teclado), painel Transcrição/Cenas/Detalhes/Arquivos/Cortes (**Arquivos**: versões para assistir ou baixar, SRT/TXT/cenas e exportar faixa de áudio; botão Baixar abre a aba) e **Gerenciar** (só o que muda o item: coleção, trocar faixa de áudio, miniatura, tags, apagar); estilo em `web/static/video.css`
- **Conversor** (menu Converter, `/convert`; `shared/convert.py`, `web/convert_routes.py`, `web/static/convert.js`): `GET /api/convert/source?video_path=`, `POST /api/convert/check`, `POST /api/convert {video_path, items:[{preset}|{spec, tracks?, name?}]}` (um job com uma etapa `conv:<id>` por saída, na ordem; não conta como estado do vídeo), `GET /api/convert[?video_path=|batch=]`, `POST /api/convert/plan {video_paths, items}` (lote: o que gera e o que pula; o web envia um `POST /api/convert` por arquivo com o mesmo `batch`, coluna `conversions.batch`), `GET /api/convert/<id>/file[?download=1]`, `DELETE /api/convert/<id>`, `/api/convert/profiles` (pessoais). Tabelas `conversions` e `convert_profiles`; arquivos em `VIDEOS_PATH/.converted/<video_id>/`; não entram em `video_files` nem mudam o player. `spec.kind` = `video`|`audio`|`image` (sem `kind` = vídeo): áudio sai de item de áudio ou da faixa de um vídeo (mesma fila; `shared/audio_edit.command`); imagem é convertida na hora pelo `web` (`shared/images.convert`, sem job) e refaz a imagem pelos pixels, para nenhum metadado passar sem ser pedido. Legendas (`spec.subs` = `embed`|`burn`): transcrições do VidFind (`convert.transcripts`) ou faixas do original; a gravada usa o `force_style` do libass, em que topo-centro é 6. `GET /api/convert/extracted` agrupa o áudio tirado de vídeos (aba Áudios do vídeo, `web/static/extracted.js`). **Itens tirados de vídeos** (`shared/derived.py`, tabela `derived_items`): cada faixa/trecho extraído vira um item de áudio do acervo (o worker cria com `derived.sync`, sem job nem transcrição, com arquivo próprio em `RAW/`); os outros formatos continuam sendo conversões do vídeo (`derived.conversions_of`) e são apagados junto com o item. `GET /api/audio/item` e `web/static/audio_page.js` montam a página do áudio (mesmo `video.html`); `/api/transcript` devolve as falas do vídeo de origem (`from_source`). **Cópia para web** (`shared/webcopy.py`, tabela `web_copies`): o worker cria sozinho um MP4 H.264 para o que o navegador não abre (conversão com `preset=webcopy`, prioridade baixa; `POST /api/video/web-copy` pede de novo); `web/static/watch.js` escolhe o que toca. Vídeo, áudio e imagem usam o mesmo modelo de tela (`video.css`: visão à esquerda, abas à direita, Gerenciar em diálogo). **Quadros**: `POST /api/video/frame {video_path, time, format: png|jpg}` grava o quadro como imagem do acervo (`shared/frames.py`), `GET /api/video/frames?video_path=` (aba Quadros, `web/static/frames.js`). **Taxa de quadros**: `tech.frame_timing` mede pelos pacotes (`video_tech.fps_mode` cfr|vfr); "como no original" grava CFR se a fonte é CFR. Pendências em `.todo/FEATURES.md` 11.6
- `GET /api/home` — tela **Início** (`/`, `web/static/home.js`): para revisar, comentários abertos, adicionados há pouco. A busca fica na barra do topo em todas as telas (`shell.js`, `#vf-q`); os resultados saem agrupados por vídeo e "Onde buscar" substitui as antigas abas Legendas/Cenas (`?tab=legendas|cenas` continuam valendo)
- `GET /api/config` — configuração injetável (`web/config.json`)
- **Áudio** (`shared/media.py`: `AUDIO_EXTS`, `is_audio`, `free_name`): mesmo catálogo dos vídeos (`videos`), separado pela extensão; `create_job` força sem cenas/conversão; cortes e quadros devolvem `audio_not_supported`; `/api/library?kind=audio|video`; menus Todos, Vídeos, Áudios e Imagens (`?tab=todos|videos|audios|imagens`) usam a mesma tela com o tipo fixo (`SECTIONS` em `library.js`). O nome sem extensão é a chave da legenda, por isso um áudio nunca repete o nome de um vídeo na pasta
- **Imagens** (`shared/images.py`, `shared/media.py: IMAGE_EXTS`): JPG/PNG/WebP/GIF (sem SVG), mesmo catálogo, sem etapas no worker; o envio confere o conteúdo com Pillow e grava a ficha técnica no próprio `web`; `/video?path=` redireciona para `/image` (`web/image_routes.py`, `web/static/image.js`), dados da câmera por `GET /api/image/info`. Só o `web` importa Pillow (inclusive na conversão)
- **Envio em lote** (`web/static/add_files.js`): vários arquivos, um por vez, pela mesma API de blocos; o job é criado assim que cada vídeo/áudio sobe; `DELETE /api/uploads/<id>` cancela e apaga o parcial (dono ou admin). `/upload?kind=video|audio|image` pré-seleciona o tipo (botões dos menus)
- **Qualidade do áudio** (`shared/audio_quality.py`, tabela `audio_quality`): o worker mede cada faixa numa thread própria (LUFS, LRA, true peak, silêncios, clipping, canal mudo, fase, forma de onda); `GET /api/audio/quality?video_path=`; filtro `quality` do Acervo e `audio_quality` no assistente. Rotas de áudio em `web/audio_routes.py`: `GET /api/audio/export?video_path=&track=&format=&mono=`, `POST /api/audio/save` (faixa vira item novo) e `POST /api/audio/track {audio_path, mode: add|replace}` (vídeo novo; imagem copiada); o original nunca muda (`shared/audio_edit.py`). `GET /api/audio/info`, `PUT /api/audio/tracks` e `PUT /api/video/rights`: metadados embutidos, função/idioma por faixa e direitos (`shared/audio_meta.py`); filtros `rights` e `role` no Acervo. Export/save aceitam `start`, `end`, `fade_in`, `fade_out`, `normalize` (-23|-16|-14). **Quem fala**: `GET/POST /api/audio/speakers`, `PUT .../names` — job de etapa `speakers` (não conta como estado do vídeo), sherpa-onnx na CPU no indexer (`shared/speakers.py`)
- **Acesso** (`web/auth.py`): `can_see_queue` (setting `queue_editors`, padrão ligado; desligado o editor só recebe os próprios jobs em `/api/jobs` e não vê o menu Fila de processamento) e `can_create` (`users.create_access` por pessoa em `PATCH /api/users/<id>`; `null` segue `create_editors`). `/api/auth/me` devolve `access: {queue, create}`, usado pelo menu. `/queue` é a tela da fila
- `GET /api/search?q=&folder=&limit=` — busca no Meilisearch, retorna hits com texto destacado (`<mark>`)
- `GET /api/search/scenes?q=&folder=&limit=` — busca no índice de cenas
- `GET /api/search/all?q=&folder=&limit=&mode=` — **busca geral** (falas + cenas, multi-search federado). `mode=hybrid|keyword|semantic` (padrão `hybrid`) também vale para os dois endpoints acima; cai para `keyword` se o embedder não estiver pronto
- `GET /api/ai/models` — modelos de IA liberados para o perfil do usuário (seletor do chat); admin: `/api/ai/providers` (CRUD de provedores e modelos, `discover`, `test`). Provedores/modelos ficam no SQLite (`ai_providers`, `ai_models`); chamadas via LiteLLM (`shared/ai.py`). Hoje só provedores **locais** (`ollama`, `openai_compat`); `kind=remote` já existe no schema, sem chaves/criptografia ainda. Backlog: `.todo/FEATURES.md` seção 4
- `POST /api/ask` `{question, model_id?, conversation_id?, folder?}` — pergunta ao acervo (RAG, resposta em **SSE**: eventos `meta`, `sources`, `token`, `done`, `error`). Busca híbrida → trechos numerados → LLM; citações `[n]` inexistentes são removidas (`shared/rag.py`). Conversas isoladas por usuário: `GET/DELETE /api/ai/conversations[/<id>]`. Com `agent: true` o modelo usa ferramentas **só de leitura** (`search_archive`, `list_videos`, `get_transcript` em `shared/agent.py`, até 5 passos; evento SSE extra `tool`); ferramenta fora da lista é recusada. A resposta é gerada numa thread no `web` (`shared/chat_runs.py`, em memória): `GET /api/ai/conversations/<id>/stream` reata depois de trocar de tela; 409 se a conversa já está respondendo. `list_videos` usa a ficha técnica e os filtros do Acervo; modelo sem ferramentas cai para a busca simples. As respostas antigas não voltam ao modelo (só as perguntas e, quando a pergunta diz "ele/esses", os vídeos citados relidos do acervo) e resposta sem consulta é recusada (o servidor busca): sem isso ele inventa. Tela: `web/static/assistant.js` (balão em todas as páginas + aba Perguntar; preferência `assistant`)
- `GET /api/ai/metrics` (admin; `?limit=&since=&format=csv`) — medição de cada chamada ao modelo (`shared/ai_metrics.py`, tabela `ai_metrics`, linha `vidfind.ai ...` no `docker logs`): tempo total, tempo até o 1º token, tokens e tokens/s (só no streaming; agente/scripts não têm tok/s). Sem texto de perguntas/respostas. O evento SSE `done` traz `metrics`
- `GET /profile` + `GET/PATCH /api/me/prefs` (`{debug, assistant: bool, theme, lang}`, tabela `user_prefs`) + `PATCH /api/me/profile` (nome; senha exige a atual e sessão de navegador) — perfil do usuário (`web/profile_routes.py`). Com **modo debug** ligado, o `done` do `/api/ask` traz `debug` (consultas de busca, trechos, passos do agente, `num_ctx`) e a tela mostra o rodapé técnico
- `GET/PATCH /api/ai/params` (admin) — parâmetros globais dos modelos em `settings`: `ai_num_ctx`, `ai_temperature_ask`, `ai_temperature_skill`, `ai_agent_max_steps` (limites em `shared/ai.py: PARAM_SPECS`). Admin > aba **Medições de IA** mostra médias/medianas por modelo e as últimas chamadas
- `GET /api/skills` (ativas p/ o perfil), `POST /api/skills/<id>/run` `{video_path, instruction?, model_id?}` — executa skill de conteúdo sobre a transcrição (SSE, mesmos eventos). Admin: `/api/skills/all`, `/import` (url https / .zip / texto), `PATCH` (revisar/ativar), `/suggest` (versão enxuta), `DELETE`. Skills de **instruções** rodam direto; skills com **scripts** (`.py`/`.sh` do `.zip`) só rodam no container isolado `skill-runner` (sem rede, sem acervo/banco, uid 65534, limites; `shared/sandbox.py`, `sandbox/runner.py`, `shared/skill_exec.py`, `docs/SKILLS-SANDBOX.md`). Ativar exige `confirm_scripts:true` (admin leu o código) e o runner vivo (`GET /api/sandbox/status`); sem runner, 409/503. Teste de isolamento: `python3 scripts/test-sandbox.py` (na VM)
- `GET/POST /api/recipes`, `GET/PATCH/DELETE /api/recipes/<id>` (`?format=md` devolve Markdown) — **Receitas**: pedidos de edição reutilizáveis (objetivo, regras, início, fim, formato, estrutura, exemplos). Cada edição grava versão (`/versions`, `/restore/<v>`); `/duplicate` copia para o usuário; `PUT /shares` compartilha com `use` ou `edit` (só o dono compartilha/apaga); `/people` lista quem pode receber. Isolada por usuário: receita alheia = 404. Ainda não executa (passo 7). `shared/recipes.py`, `web/recipe_routes.py`
- `/create` + `/api/create/*` — **Área criativa** (menu; projeto em fluxo Ideia → Elementos → Cenas → Vídeo → Livro, começa com o nome, obrigatório, e a ideia) (fase 1): **elementos** (pessoa, animal, veículo, objeto, ambiente, outro) e **projetos** (enredo, elementos, cenas) com versões e compartilhamento como nas receitas; a IA escreve o roteiro em cenas (`/projects/<id>/script`, `/scenes/<sid>/rewrite`). Editores só com o setting `create_editors` (Admin > Configurações Globais, junto da liberação de ebooks e formatos). `shared/creation.py`, `web/create_routes.py`, tabelas `create_items/_versions/_shares`, `docs/CREATION.md`. Vídeo: `.todo/FEATURES.md` seção 6
- `/api/create/projects/<id>/book/{outline,chapters/<cid>/write,export/<fmt>}` e `/api/create/ebook` — **ebook** (fase 3): capítulos escritos um a um (resumo dos anteriores no contexto), ilustrações na mesma fila de imagens (`scene_id` = `cover` ou id do capítulo), PDF (reportlab)/EPUB/HTML; admin libera editores e formatos; `POST .../book/audiobook` narra os capítulos (M4B/MP3 com marcas) pela fila, `target=audiobook`. `shared/ebook.py`, `web/create_book_routes.py`, `web/static/create_book.js`. No `web` só vale sintaxe de Python 3.11
- `/api/create/<grupo>/<id>/images`, `/api/create/images/<id>/{file,approve}` — **imagens** (fase 2): fila em `create_images`, gerada pelo laço do worker (`run_next_image`, um trabalho de GPU por vez, prompt traduzido pelo Ollama) no serviço opcional `imagegen` (ComfyUI, perfil `imagegen`, `IMAGEGEN_URL`, sem porta publicada). `shared/imagegen.py` (grafos e motores; só licença que permite uso comercial), `web/create_image_routes.py`, `web/static/create_images.js`, `imagegen/`
- **Projetos de imagens** (Área criativa > Imagens): projeto com `kind=images`, `target=image` na mesma fila; proporção/tamanho em `shared/imagegen.py: RATIOS/AREAS`; `POST /api/create/images/<id>/upscale` (`view=upscale`, sempre a partir do original; motores de imagem em `shared/upscaling.py: IMAGE_ENGINES`), `.../use` (vira referência de um elemento); download `?format=png|jpg|webp` com marca de IA nos metadados (PNG/JPG). Ver `docs/CREATION.md`
- **Elementos nos projetos de imagens e "Usado em"**: o projeto de imagens guarda `element_ids`; imagem nova leva até 3 referências aprovadas (`view=elements`). `GET /api/create/elements/<id>/usage` lista os projetos que usam o elemento (os não compartilhados com a pessoa vêm só como `hidden`)
- `POST /api/create/images/<id>/continue` — **continuar uma cena**: o último quadro da animação vira o quadro aprovado de uma cena nova logo depois
- `POST /api/create/projects/<id>/video` `{voice?, narration?, subtitles?, transition?, music?}`, `GET/POST/DELETE /api/create/projects/<id>/music` (trilha enviada pela pessoa) e `target=clip` em `/images` — **vídeo** (fase 4): anima o quadro aprovado (Wan 2.2 5B no `imagegen`) e monta o MP4 com ffmpeg no worker; narração no serviço opcional `tts` (Kokoro, CPU, perfil `tts`, `TTS_URL`). Clipes e vídeos usam a mesma fila `create_images` (`target` `clip`|`video`). `shared/video.py`, `tts/`
- `POST /api/edits/plan` `{recipe_id?, video_id|video_path, instruction?, model_id?}` — o modelo **propõe** um plano de edição (JSON validado contra o catálogo fechado `cut`/`remove_silence`/`vertical`/`burn_subtitles`, `shared/edits.py`); nada executa. `POST /api/edits/<id>/approve` (**só sessão de navegador**, API key recebe 403) cria o job `edit:<id>` na fila; `GET /api/edits[/<id>]`, `GET /api/edits/<id>/download`, `DELETE`. Isolado por usuário (alheio = 404). O worker (`run_edit_step`) só executa plano aprovado, não altera o original e grava em `VIDEOS_PATH/.edits/<id>/`
- `POST /api/edits/suggest` `{video_path, instruction, count?, max_seconds?, model_id?}` — **sugestão de cortes por IA**: cria propostas (`status=proposed`, mesmo `batch_id`), com o prompt exato e a proposta original (`proposal_json`); a transcrição vai em blocos conforme `ai_num_ctx` (máx. 6). Nada é gerado até `POST /api/edits/<id>/approve`, que nesses candidatos aceita `{start, end, vertical?, burn_subtitles?, remove_silence?}`. `shared/cut_suggest.py`
- `GET/PATCH /api/upscaling` — **upscaling**: motores e o estado de cada um no servidor (`ready`, `disabled_admin`, `needs_gpu`, `low_vram`, `coming_soon`); admin define o padrão (`auto` = melhor disponível) e desliga motores. Ampliar é a operação `upscale` do plano de edição (cortes ou vídeo inteiro, sem `start`/`end`). Executam: `lanczos` (no indexer) e `realesrgan`, `realesrgan_anime`, `realcugan` e, se a imagem os incluir e houver NVIDIA, `rtx_vsr`, `seedvr2` (serviço opcional `upscaler`, perfil `upscaling` do compose; HTTP interno em `UPSCALER_URL`; sem ele o estado é `not_installed`). `upscaler/upscaler.py`, `shared/upscaling.py`, `web/upscale_routes.py`, `docs/UPSCALING.md`
- `POST /api/edits/manual` `{video_path, start, end, title?, vertical?, burn_subtitles?, remove_silence?}` — **corte manual** (aba **Cortes** em `/video`): já nasce aprovado, por isso só sessão de navegador. Mesma tabela `ai_edit_plans` das edições por IA (`origin` `manual`|`ai`, `title`, `model_name`, `prompt_json`; `proposal_json`/`batch_id` reservados para sugestão de cortes). `GET /api/edits?video_path=` lista os do vídeo; o prompt só sai em `GET /api/edits/<id>`. Jobs `edit:` não contam como estado do processamento do vídeo. `POST /api/edits/<id>/promote {name?}` salva o corte pronto como **vídeo original**: move para `RAW/<coleção>`, cadastra com `videos.source_video_id` e enfileira a indexação (`ai_edit_plans.promoted_video_id`; apagar o corte não apaga o vídeo). `GET /api/video/lineage?video_path=` devolve origem e derivados
- `GET /api/video/delete-preview?video_path=` e `DELETE /api/video?video_path=` — **apagar vídeo** (admin ou quem enviou; só sessão de navegador). Apaga arquivos de nome exato (original, versões, cortes prontos, legendas), documentos dos dois índices e as linhas em cascata; vídeos derivados ficam e só perdem `source_video_id`. 409 com job em execução; 503 se o Meilisearch não responder (nada é apagado). `shared/video_delete.py`, `web/delete_routes.py`
- `GET/POST /api/downloads`, `GET/DELETE /api/downloads/<id>`, `POST /<id>/cancel|retry` — **Downloader** (Adicionar > De um link): baixa links (YouTube, Instagram, TikTok…) com yt-dlp para `RAW/<pasta>` e cria o job de indexação. Isolado por usuário (alheio = 404). `GET/PUT/DELETE /api/downloads/cookies` (admin) guarda o `cookies.txt` e só devolve domínios. Opções: `quality` (RAW), `resolutions`, `extra_langs`, `timebox_interval`; cada vídeo traz o `job` mais recente, e a tela mostra um só estado até "Pronto para busca". Cookies: Admin > Configurações Globais. Regras em `shared/downloads.py`; execução no serviço `downloader` (`downloader/downloader.py`, rede própria sem acesso a Meilisearch/Ollama, 1 download por vez, yt-dlp autoatualizado). Ver `docs/DOWNLOADER.md`
- `GET/POST /api/conversion-profiles`, `PATCH/DELETE /<id>`, `POST /<id>/duplicate` — **Perfis de conversão** (H.264/H.265, resolução, qualidade/CRF, velocidade, fps, áudio; listas fechadas em `shared/conversion.py`). Do sistema (só leitura) + pessoais (alheio = 404). `profile_ids` em `/api/jobs`, `/api/inbox/import` e `/api/downloads`: cada perfil = uma etapa `convert:<n>`, com cópia da configuração em `options.conversions`; sem o campo, vale `resolutions` (legado, garante proxy web). Falha numa conversão não impede a indexação. Arquivos em `video_files`; `play_path` é a identidade no índice e **não muda depois da primeira indexação**. CPU ou NVENC: cada perfil tem `spec.device` (`auto`/`cpu`/`gpu`); `settings.conversion_device` é a política do `auto` (`auto` = GPU só no H.265, `nvidia`, `cpu`; 409 ao escolher `nvidia` sem teste OK em `conversion_gpu`) e `conversion_force_cpu` desliga a GPU. Regra única: `resolve_device` (espelhada em `runsOn`, `conversion.js`). Volta automática para a CPU. Ver `docs/CONVERSION.md`
- **Ajustes de saída** (`VFConv.dialog`): nos cortes, `output` `{codec, quality, crf, speed, fps, audio_kbps, device}` vira a operação `output` do plano (só a pessoa pede); em `profile_ids` vale também um ajuste avulso `{name, spec}`
- `GET/POST /api/collections`, `PATCH/DELETE /<id>` — **Coleções** (o nome que a tela dá às pastas; tabela `collections`, `shared/collections_registry.py`). `folder` é o diretório no disco e **não muda**; renomear altera só `name`. Pastas já usadas por vídeos viram coleções sozinhas. Qualquer usuário cria; renomear/apagar = admin ou criador; apagar só sem vídeos. O parâmetro `folder` de busca, `/api/ask`, upload, download e importação continua valendo (aceita pasta; a busca aceita também o nome). Na interface, nunca escrever "pasta" para isso. Cadastro: Admin > Coleções
- `GET/POST /api/video/comments`, `PATCH/DELETE /<id>`, `PUT /api/video/review` — **comentários** no instante do vídeo (respostas em um nível; resolver; apagar = autor ou admin) e **status de revisão** (`review`/`changes`/`approved`). `shared/review.py`, `web/comment_routes.py`, `web/static/comments.js`; tabelas `video_comments`, `video_reviews` (cascata ao apagar o vídeo). O Acervo filtra por `review` e o assistente por `review_status`
- `GET/POST /api/fields`, `PATCH/DELETE /<id>` (admin), `GET/PUT /api/video/fields`, `POST /api/video/fields/suggest`, `GET /api/fields/search` — **campos personalizados** por coleção (`text`/`number`/`date`/`choice`/`boolean`); a IA só sugere, quem grava é a pessoa. Entram no Acervo (`q` e filtro `field=<id>:<valor>`), na Busca e no assistente. `shared/fields.py`, `web/field_routes.py`, `web/static/fields.js`
- `GET /api/tags`, `GET/POST/DELETE /api/video/tags` — **tags** compartilhadas: qualquer usuário cria e marca/desmarca; só o admin apaga a tag (`DELETE /api/tags/<id>`, Admin > Tags). `/api/videos` traz `tags`; a aba Vídeos filtra por elas. `shared/tags.py`, `web/tag_routes.py`. A coleção **padrão** (pasta `''`, nome inicial `RAW`) é renomeável pelo admin e nunca é apagada
- `POST /api/videos/move` `{video_paths, collection_id}` — muda a coleção no catálogo e na busca; **os arquivos não mudam de lugar**; 409 com job em execução (`shared/video_move.py`)
- `GET/POST/DELETE /api/video/thumbnail` — miniatura automática (gerada no primeiro pedido) ou própria (imagem enviada ou `time` do player); arquivos ao lado do banco (`shared/thumbs.py`)
- `POST /api/create/{elements|projects}/<id>/images/from-video` — área Criar com o acervo: `{video_path, time, target}` tira um quadro (na hora); `{video_path, start, end, target:"clip", scene_id}` corta um trecho (fila, `engine=archive`, som original mantido na montagem). A origem fica em `create_images.source_*` e é herdada pelo que for gerado a partir dela. `/api/jobs` traz também `creations` (gerações da pessoa ou compartilhadas com ela). **Todo processo mostra início, término, total e tokens** (`VFJobs.timing`); processo novo precisa gravar `started_at`/`finished_at` e, se chamar modelo, os tokens
- `GET /api/folders` — valores de `folder` presentes no acervo (o filtro da tela os agrupa por coleção)
- `GET /api/video/tech?video_path=` — **ficha técnica** gravada (contêiner, vídeo, **todas** as faixas de áudio, legendas embutidas; `status` `ok`|`pending`|`error`). O indexer a preenche numa thread própria (`shared/tech.py`, tabelas `video_tech`, `video_audio_tracks`), para vídeo novo, arquivo alterado e acervo antigo; `/api/jobs` traz `tech: {total, done, errors}`
- `GET /api/languages` — idiomas de conteúdo do acervo (facet `lang` de legendas + cenas) para o filtro de idioma
- `GET /api/stats` — estatísticas do índice Meilisearch
- `GET /api/system` — dados agregados para o diálogo "Dados do sistema" (pastas, vídeos, legendas, cenas, última indexação, espaço em disco)
- `GET /api/videos` — lista vídeos únicos indexados com contagem de segmentos
- `GET /api/library` — **Acervo**: `/api/videos` + ficha técnica, com filtros (`folder`, `tag`, `resolution`, `audio` = 0|1|2+, `vcodec`, `acodec`, `alang`, `slang`, `lang`, `status`, `q`), `sort`, `page`, `per_page`; devolve `facets` (contagem por opção) e `without_tech`. A regra fica em `shared/library.py` (o assistente deve usar a mesma); tela em `web/static/library.js`. Os idiomas e a contagem de segmentos vêm de `/documents/fetch` paginado (a busca pararia em 1000)
- `GET /api/transcript?video_path=` — todos os segmentos de um vídeo
- `GET /api/scenes?video_path=` — todas as cenas de um vídeo
- `GET /api/subtitle?video_path=` — download do SRT; `&format=vtt` devolve a faixa WebVTT usada pelo player
- `GET /api/transcript/txt?video_path=` — download do TXT sem timestamps
- `GET /api/scenes/txt?video_path=` — download das descrições de cenas em TXT
- `GET /api/video?path=` — streaming do vídeo com suporte a byte-range
- `GET /api/video?path=&download=1` — download do vídeo
- `GET /api/resolutions?video_path=` — variantes de resolução (4k/1080p/720p) que existem em disco para aquele vídeo (pasta + sufixo espelhados); alimenta o menu de download por resolução

## Frontend

Ver **[FRONTEND.md](FRONTEND.md)** para o SDD completo (temas, componentes, APIs, regras de extensão).

Resumo operacional:
- Vanilla JS/CSS, sem framework/build (recriar nesse estilo — não introduzir React/Vue/build tooling)
- Configuração injetável em `web/config.json` (logo, título, tema e idioma padrão) — não alterar código para personalizar
- Oito temas: `grafite` (padrão) / `lago` / `ameixa` / `claro` / `estudio` / `contraste` / `sepia` / `papel`, mais `auto` (claro ou grafite, como o sistema) — `data-theme` em `<html>`, 5 roles por tema + rampas por fórmula (`color-mix`), tokens só em `web/static/theme.css`
- i18n **só da interface** (não do conteúdo): `web/static/i18n.js` (pt/en/es) em **todas** as páginas (texto novo entra nos três idiomas), seletor de idioma na UI, persistido em `localStorage["vf-lang"]`
- Navegação: `web/static/shell.js` cria menu lateral e barra superior em todas as telas (tela nova não desenha cabeçalho próprio); meta de acessibilidade WCAG 2.1 AA
- Rotas frontend: `/` (busca/cenas/vídeos) e `/video?path=&t=` (detalhe)
- Nunca hardcodar cores (usar CSS variables) nem strings de UI (usar `t()`/`data-i18n`)

## Templates

```
web/templates/
├── index.html   ← busca, cenas, listagem de vídeos (3 abas)
└── video.html   ← detalhe: player + legenda + cenas (página dedicada)
```

## Configuração essencial (`.env`)

```env
VIDEOS_PATH=/caminho/para/seus/videos
MEILI_MASTER_KEY=sua-chave-secreta-aqui
```

## Comandos principais

```bash
# Sobe serviços persistentes
docker compose up -d meilisearch whisper-worker web

# Roda o indexador (uma vez; retoma de onde parou se interrompido)
docker compose up indexer

# Acompanha logs do indexador
docker compose logs -f indexer

# Reindexa novos vídeos adicionados à pasta
docker compose up indexer
```

## Instalação e orientação ao usuário

Toda feature nova sai com: explicação na própria tela (inclusive como ligar o que aparece desativado), deploy simples, guia (`docs/INSTALL.md`) e script de instalação (`scripts/install.sh`) atualizados.

## Perfis de hardware (CPU × GPU)

- `docker-compose.yml` é a base (CPU); `docker-compose.gpu.yml` é o overlay NVIDIA (reserva GPU para `whisper-worker` e `ollama`, imagem `latest-gpu`, `ASR_QUANTIZATION`).
- Modelos por perfil ficam em `presets/*.env` (`cpu`, `nvidia-8gb`, `-12gb`, `-16gb`, `-24gb`), anexados ao `.env`; o preset NVIDIA define `COMPOSE_FILE` para ativar o overlay. Valores anexados depois sobrescrevem os anteriores.
- Não criar um compose por tamanho de VRAM: o que varia é só a escolha de modelos (env). Guia completo em `docs/GPU.md`.
- Validado: `nvidia-12gb` numa RTX 3060 12GB (Whisper `medium` float16 ≈ 2,1 GB). Os demais presets são estimativas.

## Modelo Whisper em uso

`small` (ASR_ENGINE: faster_whisper) — ~1 GB RAM, qualidade ótima. Hardware alvo: J1800 sem GPU (lento — considere rodar overnight para acervos grandes).

## Detalhes técnicos importantes

- **Idempotência**: o indexador verifica existência do `.srt` no volume E presença no índice antes de reprocessar — seguro para rodar múltiplas vezes.
- **Idioma fixo**: transcrição sempre em `language=pt` (português). Se o acervo mudar de idioma, ajustar a URL no `transcribe()`.
- **Formatos suportados**: `.mp4`, `.MP4`, `.mov`, `.MOV` — definidos em `VIDEO_EXTS`.
- **Timeout ffmpeg**: 5 minutos por vídeo. Timeout Whisper: 30 minutos por arquivo.
- **Índice Meilisearch**: `videos` — atributos pesquisáveis: `text`, `video_name`, `folder`; filtráveis: `video_path`, `folder`, `lang`; ordenáveis: `start`.
- **Busca semântica**: embedder `default` (fonte `ollama`, modelo `OLLAMA_EMBED_MODEL`) configurado pelo indexer em `videos` e `video_scenes`; o Meilisearch vetoriza sozinho (inclusive o acervo antigo — sem reprocessar). Requer Meilisearch ≥ v1.13 (compose usa v1.15); upgrade da v1.7 via `scripts/migrate-meili.sh`. Ver `docs/SEMANTIC-SEARCH.md`.
- **Modelos**: trocar/listar/limpar via `scripts/models.sh` (catálogo em `presets/models.tsv`; atualizar após cada comparação). Reprocessar cenas usa a opção de job `replace_scenes`.
- **Vídeo sem áudio / sem fala**: o indexer checa a faixa de áudio (`ffprobe`); sem áudio, a etapa de legenda fica `skipped` com `checkpoint.reason = "no_audio"` e as cenas seguem. Com áudio, o Whisper usa `vad_filter` (`WHISPER_VAD`) e frases alucinadas ("Legendas pela comunidade Amara.org", "Obrigado por assistir") são descartadas; se não sobrar nada, `reason = "no_speech"`. `/api/transcript` devolve `no_audio` quando a lista vem vazia.
- **Gravação no índice**: sempre via `index_documents()` no indexer (espera a task do Meilisearch, retry com backoff, falha o step se persistir — o job aparece com retry). Nunca chamar `add_documents`/`update_documents` sem esperar a task: com embedder, Ollama fora = task falha em silêncio.

## Evolução v3.0 (Upload, Pipeline Persistente, Auth e API para Agentes IA)

- **Banco compartilhado (`shared/db.py`)**: SQLite em modo WAL (`/data/vidfind.db`, volume `db_data`), compartilhado entre `web` e `indexer`.
- **Autenticação obrigatória (`web/auth.py`)**: email + senha com perfis `admin` e `editor` (bootstrap via `ADMIN_EMAIL`/`ADMIN_PASSWORD` ou tela de setup inicial em `/login`).
- **API Keys + OpenAPI (`web/openapi.py`)**: qualquer `/api/*` aceita `Authorization: Bearer vf_<token>` (escopos `read`, `write`, `admin`) e expõe especificação em `GET /api/openapi.json` para Claude/MCP/agentes de IA.
- **Upload resumível em chunks (`/upload`)**: `POST /api/uploads/init` → `PATCH /api/uploads/<id>/chunk` → `POST /api/uploads/<id>/complete` salva em `RAW/`, detecta resolução via `ffprobe` e libera apenas downscales (garantindo proxy web `720p`/`1080p` quando não há `profile_ids`).
- **Ingestão Samba (`_inbox`)**: `/api/inbox` lista vídeos copiados via Samba (com verificação de estabilidade) e `/api/inbox/import` move para `RAW/` e enfileira.
- **Worker persistente (`indexer/indexer.py`)**: roda contínuo (`restart: unless-stopped`), respeita `max_concurrent_jobs` (padrão `1`, claim atômico pronto para paralelismo), recupera jobs após queda de energia (`heartbeat_at`), e suporta **pause / resume / cancel / retry** preservando checkpoints por etapa/frame.
- **Painel de jobs** (`web/static/jobs.js`, em todas as páginas logadas): aba lateral direita com os jobs recentes; qualquer elemento com `data-job="<id>"` abre o painel nele (`VFJobs.link`/`VFJobs.message`). Ao mostrar número de job novo na tela, usar esses helpers
- **Multi-idioma**: idioma principal (`pt-BR`, `en`, `es`) + idiomas adicionais traduzidos via Ollama (`OLLAMA_TRANSLATE_MODEL`), com slider de intervalo de cenas de `2s` a `10s`.
- **Novas páginas**: `/login` (`login.html`), `/upload` (`upload.html`) e `/admin` (`admin.html`), além de banner de progresso ao vivo e seletor de idioma de conteúdo em `/video` (`video.html`).

