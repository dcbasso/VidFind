# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""OpenAPI 3.1 specification for VidFind API (designed for AI agents & integrations)."""


def build_openapi_spec(server_url: str = "") -> dict:
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "VidFind API",
            "version": "3.0.0",
            "description": (
                "API REST do VidFind para busca de falas e cenas em vídeos locais, "
                "upload resumível, importação via Samba e acompanhamento da pipeline de indexação. "
                "Autentique via cookie de sessão ou header `Authorization: Bearer vf_<token>`."
            ),
        },
        "servers": [{"url": server_url or "/"}],
        "components": {
            "securitySchemes": {
                "BearerAuth": {
                    "type": "http",
                    "scheme": "bearer",
                    "bearerFormat": "VidFind API Key (vf_...)",
                }
            }
        },
        "security": [{"BearerAuth": []}],
        "paths": {
            "/api/auth/me": {
                "get": {
                    "summary": "Retorna o usuário autenticado e suas permissões",
                    "responses": {"200": {"description": "Dados do usuário atual"}},
                }
            },
            "/api/search": {
                "get": {
                    "summary": "Busca full-text nas falas (legendas) dos vídeos",
                    "parameters": [
                        {"name": "q", "in": "query", "required": True, "schema": {"type": "string"}},
                        {"name": "folder", "in": "query", "schema": {"type": "string"}},
                        {"name": "lang", "in": "query", "schema": {"type": "string", "enum": ["pt-BR", "en", "es"]}},
                        {"name": "limit", "in": "query", "schema": {"type": "integer", "default": 50}},
                        {"name": "mode", "in": "query", "schema": {"type": "string", "enum": ["hybrid", "keyword", "semantic"], "default": "hybrid"}, "description": "hybrid = palavra-chave + semântica; semantic = só significado; keyword = só termos exatos"},
                    ],
                    "responses": {"200": {"description": "Lista de segmentos com timestamp e trecho destacado"}},
                }
            },
            "/api/search/scenes": {
                "get": {
                    "summary": "Busca full-text nas descrições visuais de cenas",
                    "parameters": [
                        {"name": "q", "in": "query", "required": True, "schema": {"type": "string"}},
                        {"name": "folder", "in": "query", "schema": {"type": "string"}},
                        {"name": "lang", "in": "query", "schema": {"type": "string", "enum": ["pt-BR", "en", "es"]}},
                        {"name": "limit", "in": "query", "schema": {"type": "integer", "default": 50}},
                        {"name": "mode", "in": "query", "schema": {"type": "string", "enum": ["hybrid", "keyword", "semantic"], "default": "hybrid"}, "description": "hybrid = palavra-chave + semântica; semantic = só significado; keyword = só termos exatos"},
                    ],
                    "responses": {"200": {"description": "Lista de cenas com timestamp e descrição"}},
                }
            },
            "/api/search/all": {
                "get": {
                    "summary": "Busca geral (falas + cenas) num ranking único, híbrida por padrão",
                    "parameters": [
                        {"name": "q", "in": "query", "required": True, "schema": {"type": "string"}},
                        {"name": "folder", "in": "query", "schema": {"type": "string"}},
                        {"name": "lang", "in": "query", "schema": {"type": "string", "enum": ["pt-BR", "en", "es"]}},
                        {"name": "limit", "in": "query", "schema": {"type": "integer", "default": 50}},
                        {"name": "mode", "in": "query", "schema": {"type": "string", "enum": ["hybrid", "keyword", "semantic"], "default": "hybrid"}, "description": "hybrid = palavra-chave + semântica; semantic = só significado; keyword = só termos exatos"},
                    ],
                    "responses": {"200": {"description": "Hits com type (caption|scene), text destacado, timestamp, score e o mode efetivamente usado"}},
                }
            },
            "/api/languages": {
                "get": {
                    "summary": "Idiomas de conteúdo presentes no acervo (legendas + cenas), com contagem",
                    "responses": {"200": {"description": "Lista [{code, label, count}] para o filtro de idioma"}},
                }
            },
            "/api/videos": {
                "get": {
                    "summary": "Lista todos os vídeos do acervo (incluindo em processamento)",
                    "responses": {"200": {"description": "Lista de vídeos com status do job mais recente"}},
                }
            },
            "/api/audio/item": {"get": {"summary": "Página de um áudio: origem e arquivos em cada formato (video_path)", "responses": {"200": {"description": "Dados do áudio"}}}},
            "/api/video/frame": {"post": {"summary": "Guarda o quadro de um instante como imagem do acervo {video_path, time, format: png|jpg}", "responses": {"201": {"description": "Imagem criada"}}}},
            "/api/video/web-copy": {"post": {"summary": "Pede a cópia para web (MP4 H.264) de um vídeo que o navegador não abre {video_path}", "responses": {"201": {"description": "id e job_id"}, "200": {"description": "Já existia"}}}},
            "/api/video/frames": {"get": {"summary": "Quadros já capturados de um vídeo (video_path)", "responses": {"200": {"description": "Quadros"}}}},
            "/api/image/info": {
                "get": {
                    "summary": "Ficha de uma imagem: dimensões, formato, dados da câmera e direitos (video_path)",
                    "responses": {"200": {"description": "Dados da imagem"}},
                }
            },
            "/api/library": {
                "get": {
                    "summary": "Acervo com ficha técnica: filtra, ordena e pagina no servidor",
                    "parameters": [
                        {"name": "q", "in": "query", "schema": {"type": "string"}, "description": "Parte do nome"},
                        {"name": "folder", "in": "query", "schema": {"type": "string"}, "description": "Pasta da coleção; . = sem coleção"},
                        {"name": "tag", "in": "query", "schema": {"type": "string"}, "description": "Nome da tag"},
                        {"name": "resolution", "in": "query", "schema": {"type": "string"}, "description": "4k | fhd | hd | sd | vertical"},
                        {"name": "audio", "in": "query", "schema": {"type": "string"}, "description": "Faixas de áudio: 0, 1 ou 2 (2 ou mais)"},
                        {"name": "fpsmode", "in": "query", "schema": {"type": "string"}, "description": "Taxa de quadros: cfr (constante) | vfr (variável)"},
                        {"name": "vcodec", "in": "query", "schema": {"type": "string"}, "description": "Codec de vídeo (h264, hevc…)"},
                        {"name": "acodec", "in": "query", "schema": {"type": "string"}, "description": "Codec de áudio"},
                        {"name": "alang", "in": "query", "schema": {"type": "string"}, "description": "Idioma de faixa de áudio; und = não informado"},
                        {"name": "slang", "in": "query", "schema": {"type": "string"}, "description": "Idioma de legenda embutida"},
                        {"name": "lang", "in": "query", "schema": {"type": "string"}, "description": "Idioma do conteúdo (legendas e cenas)"},
                        {"name": "status", "in": "query", "schema": {"type": "string"}, "description": "ready | processing | failed"},
                        {"name": "sort", "in": "query", "schema": {"type": "string"}, "description": "name | created | duration | size | resolution; com - inverte"},
                        {"name": "page", "in": "query", "schema": {"type": "string"}, "description": "Página (1…)"},
                        {"name": "per_page", "in": "query", "schema": {"type": "string"}, "description": "Até 200; padrão 48"},
                    ],
                    "responses": {"200": {"description": "{items, total, page, pages, per_page, facets, without_tech}"}},
                }
            },
            "/api/transcript": {
                "get": {
                    "summary": "Retorna todos os segmentos de legenda de um vídeo",
                    "parameters": [
                        {"name": "video_path", "in": "query", "required": True, "schema": {"type": "string"}},
                        {"name": "lang", "in": "query", "schema": {"type": "string"}},
                    ],
                    "responses": {"200": {"description": "Segmentos ordenados por tempo"}},
                }
            },
            "/api/scenes": {
                "get": {
                    "summary": "Retorna todas as descrições de cena de um vídeo",
                    "parameters": [
                        {"name": "video_path", "in": "query", "required": True, "schema": {"type": "string"}},
                        {"name": "lang", "in": "query", "schema": {"type": "string"}},
                    ],
                    "responses": {"200": {"description": "Cenas ordenadas por tempo"}},
                }
            },
            "/api/metadata": {
                "get": {
                    "summary": "Retorna metadados técnicos (ffprobe) do vídeo",
                    "parameters": [
                        {"name": "video_path", "in": "query", "required": True, "schema": {"type": "string"}},
                    ],
                    "responses": {"200": {"description": "Resolução, codec, duração, fps, áudio"}},
                }
            },
            "/api/video/tech": {
                "get": {
                    "summary": "Ficha técnica gravada: contêiner, vídeo, todas as faixas de áudio e legendas embutidas",
                    "parameters": [
                        {"name": "video_path", "in": "query", "required": True, "schema": {"type": "string"}},
                    ],
                    "responses": {"200": {"description": "status ok | pending | error"}, "404": {"description": "Vídeo fora do catálogo"}},
                }
            },
            "/api/jobs": {
                "get": {
                    "summary": "Lista a fila de jobs da pipeline de indexação",
                    "parameters": [
                        {"name": "status", "in": "query", "schema": {"type": "string"}},
                    ],
                    "responses": {"200": {"description": "Lista de jobs com etapas e progresso"}},
                },
                "post": {
                    "summary": "Cria um novo job de processamento para um vídeo",
                    "responses": {"201": {"description": "Job criado"}},
                },
            },
            "/api/jobs/{job_id}": {
                "get": {
                    "summary": "Retorna o status detalhado e etapas de um job",
                    "parameters": [
                        {"name": "job_id", "in": "path", "required": True, "schema": {"type": "integer"}},
                    ],
                    "responses": {"200": {"description": "Detalhe do job"}},
                }
            },
            "/api/jobs/{job_id}/pause": {
                "post": {
                    "summary": "Pausa um job em execução ou na fila preservando checkpoints",
                    "parameters": [
                        {"name": "job_id", "in": "path", "required": True, "schema": {"type": "integer"}},
                    ],
                    "responses": {"200": {"description": "Job pausado"}},
                }
            },
            "/api/jobs/{job_id}/resume": {
                "post": {
                    "summary": "Retoma um job pausado exatamente de onde parou",
                    "parameters": [
                        {"name": "job_id", "in": "path", "required": True, "schema": {"type": "integer"}},
                    ],
                    "responses": {"200": {"description": "Job retomado"}},
                }
            },
            "/api/jobs/{job_id}/cancel": {
                "post": {
                    "summary": "Cancela um job mantendo o vídeo no acervo",
                    "parameters": [
                        {"name": "job_id", "in": "path", "required": True, "schema": {"type": "integer"}},
                    ],
                    "responses": {"200": {"description": "Job cancelado"}},
                }
            },
            "/api/jobs/{job_id}/retry": {
                "post": {
                    "summary": "Reenfileira etapas falhas ou canceladas de um job",
                    "parameters": [
                        {"name": "job_id", "in": "path", "required": True, "schema": {"type": "integer"}},
                    ],
                    "responses": {"200": {"description": "Job reenfileirado"}},
                }
            },
            "/api/inbox": {
                "get": {
                    "summary": "Lista arquivos disponíveis na pasta de entrada Samba (_inbox)",
                    "responses": {"200": {"description": "Arquivos detectados com status de estabilidade"}},
                }
            },
            "/api/inbox/import": {
                "post": {
                    "summary": "Move arquivos selecionados de _inbox para RAW/ e cria jobs na fila",
                    "responses": {"201": {"description": "Jobs criados para os arquivos importados"}},
                }
            },
            "/api/downloads": {
                "get": {
                    "summary": "Lista os downloads do usuário (Downloader) com progresso e vídeos gerados",
                    "responses": {"200": {"description": "Lista de downloads"}},
                },
                "post": {
                    "summary": "Baixa vídeos de links (YouTube, Instagram, TikTok…) para o acervo e enfileira a indexação",
                    "requestBody": {"required": True, "content": {"application/json": {"schema": {
                        "type": "object",
                        "required": ["urls"],
                        "properties": {
                            "urls": {"type": "array", "items": {"type": "string"}, "maxItems": 20},
                            "quality": {"type": "string", "enum": ["best", "2160", "1440", "1080", "720", "480"], "default": "1080", "description": "Qualidade do arquivo original (RAW)"},
                            "folder": {"type": "string", "default": "Downloads"},
                            "all_items": {"type": "boolean", "default": False, "description": "Playlist/carrossel inteiro (até 25 vídeos)"},
                            "profile_ids": {"type": "array", "items": {"oneOf": [{"type": "integer"}, {"type": "object", "required": ["name", "spec"]}]}, "maxItems": 10, "description": "Ids ou ajustes avulsos {name, spec}. Perfis de conversão (GET /api/conversion-profiles); cada um gera um arquivo. Substitui resolutions. spec.device de cada perfil: auto (padrão), cpu ou gpu"},
                            "resolutions": {"type": "array", "items": {"type": "string", "enum": ["4k", "1080p", "720p"]}, "description": "Conversões a gerar (nunca aumenta a resolução)"},
                            "primary_lang": {"type": "string", "enum": ["pt-BR", "en", "es"]},
                            "extra_langs": {"type": "array", "items": {"type": "string", "enum": ["pt-BR", "en", "es"]}},
                            "generate_subtitles": {"type": "boolean", "default": True},
                            "generate_scenes": {"type": "boolean", "default": True},
                            "timebox_interval": {"type": "integer", "minimum": 2, "maximum": 10},
                        },
                    }}}},
                    "responses": {"201": {"description": "Downloads na fila"}, "400": {"description": "Link ou opção inválida"}},
                },
            },
            "/api/downloads/{download_id}": {
                "get": {
                    "summary": "Status de um download",
                    "parameters": [
                        {"name": "download_id", "in": "path", "required": True, "schema": {"type": "integer"}},
                    ],
                    "responses": {"200": {"description": "Detalhe do download"}},
                }
            },
            "/api/collections": {
                "get": {"summary": "Coleções do acervo (nome, descrição, pasta no disco, quantidade de vídeos)",
                        "responses": {"200": {"description": "Lista de coleções"}}},
                "post": {
                    "summary": "Cria uma coleção; a pasta no disco é derivada do nome",
                    "requestBody": {"required": True, "content": {"application/json": {"schema": {
                        "type": "object", "required": ["name"],
                        "properties": {"name": {"type": "string", "maxLength": 200},
                                       "description": {"type": "string", "maxLength": 500}}}}}},
                    "responses": {"201": {"description": "Criada"}, "400": {"description": "Nome inválido"},
                                  "409": {"description": "Já existe"}},
                },
            },
            "/api/collections/{collection_id}": {
                "patch": {"summary": "Renomeia ou descreve (admin ou criador); a pasta não muda",
                          "parameters": [{"name": "collection_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                          "responses": {"200": {"description": "Atualizada"}, "403": {"description": "Sem permissão"}}},
                "delete": {"summary": "Apaga uma coleção sem vídeos (admin ou criador)",
                           "parameters": [{"name": "collection_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                           "responses": {"200": {"description": "Apagada"}, "409": {"description": "Tem vídeos"}}},
            },
            "/api/edits": {
                "get": {"summary": "Cortes e edições do usuário",
                        "parameters": [{"name": "video_path", "in": "query", "schema": {"type": "string"}}],
                        "responses": {"200": {"description": "Lista de edições"}}},
            },
            "/api/edits/{edit_id}": {
                "get": {"summary": "Detalhe da edição, com o prompt enviado ao modelo (se houve IA)",
                        "parameters": [{"name": "edit_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                        "responses": {"200": {"description": "Edição"}, "404": {"description": "Não encontrada"}}},
            },
            "/api/create/elements": {
                "get": {"summary": "Elementos reutilizáveis (pessoa, animal, veículo, objeto, ambiente, outro)", "responses": {"200": {"description": "OK"}, "403": {"description": "Criação não liberada para o perfil"}}},
                "post": {"summary": "Cria um elemento: name, kind, data", "responses": {"200": {"description": "OK"}, "403": {"description": "Criação não liberada para o perfil"}}},
            },
            "/api/create/projects": {
                "get": {"summary": "Projetos de criação (enredo, elementos, cenas)", "responses": {"200": {"description": "OK"}, "403": {"description": "Criação não liberada para o perfil"}}},
                "post": {"summary": "Cria um projeto: name, data", "responses": {"200": {"description": "OK"}, "403": {"description": "Criação não liberada para o perfil"}}},
            },
            "/api/create/projects/{project_id}/script": {
                "post": {"summary": "A IA escreve o roteiro em cenas (count, instruction, model_id, replace_approved)",
                         "parameters": [{"name": "project_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                         "responses": {"200": {"description": "OK"}, "403": {"description": "Criação não liberada para o perfil"}}},
            },
            "/api/create/projects/{project_id}/images": {
                "post": {"summary": "Enfileira quadros (target=scene) ou a animação (target=clip) de uma cena: scene_id, engine, count, source_id, instruction",
                         "parameters": [{"name": "project_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                         "responses": {"202": {"description": "Na fila"}, "409": {"description": "Serviço de imagem indisponível"}}},
            },
            "/api/create/elements/{element_id}/images": {
                "post": {"summary": "Enfileira opções (target=candidate) ou a folha de referência (target=sheet)",
                         "parameters": [{"name": "element_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                         "responses": {"202": {"description": "Na fila"}, "409": {"description": "Serviço de imagem indisponível"}}},
            },
            "/api/create/video/options": {
                "get": {"summary": "Vozes por idioma e se a narração está disponível", "responses": {"200": {"description": "voices, narration"}}},
            },
            "/api/create/projects/{project_id}/music": {
                "get": {"summary": "Trilha do projeto (?file=1 baixa)", "responses": {"200": {"description": "music: extensão ou null"}}},
                "post": {"summary": "Envia a trilha (multipart file; mp3, m4a, ogg, wav, flac; até 20 MB)", "responses": {"201": {"description": "OK"}}},
                "delete": {"summary": "Remove a trilha", "responses": {"200": {"description": "OK"}}},
            },
            "/api/create/projects/{project_id}/video": {
                "post": {"summary": "Monta o vídeo com as cenas aprovadas: {voice?, narration?, subtitles?, transition?: none|fade, music?}",
                         "parameters": [{"name": "project_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                         "responses": {"202": {"description": "Na fila"}, "400": {"description": "Cenas sem quadro aprovado"},
                                       "409": {"description": "Narração pedida sem o serviço tts"}}},
            },
            "/api/create/projects/{project_id}/book/audiobook": {
                "post": {"summary": "Narra o livro em um arquivo com capítulos: {format?: m4b|mp3, voice?}",
                         "parameters": [{"name": "project_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                         "responses": {"202": {"description": "Na fila"}, "400": {"description": "Livro sem capítulos com texto"},
                                       "403": {"description": "Formato não liberado"}, "409": {"description": "Sem o serviço tts"}}},
            },
            "/api/create/projects/{project_id}/book/export/{fmt}": {
                "get": {"summary": "Baixa o ebook do projeto (pdf, epub ou html)",
                        "parameters": [{"name": "project_id", "in": "path", "required": True, "schema": {"type": "integer"}},
                                       {"name": "fmt", "in": "path", "required": True, "schema": {"type": "string"}}],
                        "responses": {"200": {"description": "Arquivo"}, "403": {"description": "Formato ou perfil não liberado"}}},
            },
            "/api/upscaling": {
                "get": {"summary": "Motores de upscaling e o estado de cada um neste servidor (ready, disabled_admin, needs_gpu, low_vram, coming_soon)",
                        "responses": {"200": {"description": "engines, default, auto, heights, hardware"}}},
                "patch": {"summary": "Admin: motor padrão e motores desligados: {default?, disabled?: [id]}",
                          "responses": {"200": {"description": "Configuração atual"}, "409": {"description": "Motor indisponível"}}},
            },
            "/api/edits/manual": {
                "post": {
                    "summary": "Corte manual, já enfileirado (só sessão de navegador)",
                    "requestBody": {"required": True, "content": {"application/json": {"schema": {
                        "type": "object", "required": ["video_path", "start", "end"],
                        "properties": {"video_path": {"type": "string"}, "start": {"type": "number"},
                                       "end": {"type": "number"}, "title": {"type": "string", "maxLength": 120},
                                       "vertical": {"type": "string", "enum": ["crop", "pad"]},
                                       "burn_subtitles": {"type": "boolean"},
                                       "remove_silence": {"type": "boolean"}}}}}},
                    "responses": {"201": {"description": "Criado"}, "403": {"description": "API key não aprova"},
                                  "422": {"description": "Trecho inválido"}},
                },
            },
            "/api/edits/{edit_id}/promote": {
                "post": {"summary": "Salva o corte pronto como vídeo original (RAW) e enfileira a indexação",
                         "parameters": [{"name": "edit_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                         "requestBody": {"content": {"application/json": {"schema": {
                             "type": "object", "properties": {"name": {"type": "string", "maxLength": 120}}}}}},
                         "responses": {"201": {"description": "Vídeo criado"}, "409": {"description": "Não está pronto ou já foi salvo"}}},
            },
            "/api/video/lineage": {
                "get": {"summary": "Vídeo de origem e vídeos derivados",
                        "parameters": [{"name": "video_path", "in": "query", "required": True, "schema": {"type": "string"}}],
                        "responses": {"200": {"description": "Relação entre vídeos"}}},
            },
            "/api/video/delete-preview": {
                "get": {"summary": "O que seria apagado junto com o vídeo (admin ou quem enviou; só sessão)",
                        "parameters": [{"name": "video_path", "in": "query", "required": True, "schema": {"type": "string"}}],
                        "responses": {"200": {"description": "Contagens e derivados"}, "403": {"description": "Sem permissão ou API key"}}},
            },
            "/api/video": {
                "delete": {"summary": "Apaga o vídeo e tudo que é só dele (admin ou quem enviou; só sessão)",
                           "parameters": [{"name": "video_path", "in": "query", "required": True, "schema": {"type": "string"}}],
                           "responses": {"200": {"description": "Apagado"}, "409": {"description": "Job em execução"},
                                         "503": {"description": "Busca fora do ar; nada foi apagado"}}},
            },
            "/api/home": {"get": {"summary": "Tela Início: vídeos para revisar, comentários abertos e adicionados há pouco",
                                  "responses": {"200": {"description": "to_review, comments, recent e totais"}}}},
            "/api/video/comments": {
                "get": {"summary": "Comentários (com respostas), abertos e status de revisão de um vídeo",
                        "parameters": [{"name": "video_path", "in": "query", "required": True, "schema": {"type": "string"}}],
                        "responses": {"200": {"description": "comments, open, review"}}},
                "post": {"summary": "Comentar: {video_path, body, time? (segundos), parent_id? (resposta)}",
                         "responses": {"201": {"description": "Lista atualizada"}, "400": {"description": "Texto ou instante inválido"}}},
            },
            "/api/video/comments/{id}": {
                "patch": {"summary": "Resolver ou reabrir: {resolved}", "responses": {"200": {"description": "Lista atualizada"}}},
                "delete": {"summary": "Apagar comentário e respostas (autor ou admin)", "responses": {"200": {"description": "Lista atualizada"}, "403": {"description": "Não é o autor"}}},
            },
            "/api/video/review": {"put": {"summary": "Status de revisão: {video_path, status: review|changes|approved|''}",
                                          "responses": {"200": {"description": "Lista atualizada"}}}},
            "/api/fields": {
                "get": {"summary": "Campos personalizados definidos", "responses": {"200": {"description": "Lista"}}},
                "post": {"summary": "Criar campo (admin): {name, type: text|number|date|choice|boolean, options?, collection_id?}",
                         "responses": {"201": {"description": "Criado"}, "409": {"description": "Nome repetido ou limite"}}},
            },
            "/api/fields/{id}": {
                "patch": {"summary": "Renomear ou mudar opções (admin): {name?, options?}", "responses": {"200": {"description": "Campo"}}},
                "delete": {"summary": "Apagar o campo e os valores (admin)", "responses": {"200": {"description": "Apagado"}}},
            },
            "/api/fields/search": {"get": {"summary": "Vídeos com o texto (q, mín. 2 letras; folder?) em algum campo", "responses": {"200": {"description": "Lista"}}}},
            "/api/video/fields": {
                "get": {"summary": "Campos do vídeo, com valores (video_path)", "responses": {"200": {"description": "Lista"}}},
                "put": {"summary": "Gravar valores: {video_path, values: {id: valor}, from_ai?: [id]}; vazio apaga",
                        "responses": {"200": {"description": "Lista"}, "400": {"description": "Valor não cabe no tipo"}}},
            },
            "/api/video/fields/suggest": {"post": {"summary": "IA sugere valores a partir da transcrição e das cenas; não grava: {video_path, model_id?}",
                                                   "responses": {"200": {"description": "Sugestões"}, "422": {"description": "Sem conteúdo ou resposta ilegível"}}}},
            "/api/tags": {"get": {"summary": "Tags do acervo, com contagem", "responses": {"200": {"description": "Lista"}}}},
            "/api/tags/{id}": {"delete": {"summary": "Apagar uma tag de todos os vídeos (admin)", "responses": {"200": {"description": "Apagada"}}}},
            "/api/video/tags": {
                "get": {"summary": "Tags de um vídeo", "parameters": [{"name": "video_path", "in": "query", "required": True, "schema": {"type": "string"}}],
                        "responses": {"200": {"description": "Lista"}}},
                "post": {"summary": "Marcar o vídeo (cria a tag se preciso): {video_path, name}", "responses": {"200": {"description": "Tags do vídeo"}}},
                "delete": {"summary": "Desmarcar (video_path, tag_id)", "responses": {"200": {"description": "Tags do vídeo"}}},
            },
            "/api/edits/suggest": {"post": {"summary": "IA propõe vários cortes (status proposed): {video_path, instruction, count?, max_seconds?, model_id?}",
                                             "responses": {"201": {"description": "Candidatos"}, "422": {"description": "Sem transcrição ou sem trecho válido"}}}},
            "/api/convert/source": {"get": {"summary": "Conversor (vídeo, áudio ou imagem): o original (video_path), saídas possíveis, perfis prontos e, no vídeo, o que cada contêiner aceita", "parameters": [{"name": "video_path", "in": "query", "required": True, "schema": {"type": "string"}}], "responses": {"200": {"description": "Dados para montar o pedido"}}}},
            "/api/convert/check": {"post": {"summary": "Valida um ajuste {video_path, preset | spec, tracks?} sem criar nada", "responses": {"200": {"description": "spec, tamanho estimado e avisos"}, "400": {"description": "Código do motivo"}}}},
            "/api/convert": {"get": {"summary": "Conversões: do item (video_path) ou as da pessoa", "responses": {"200": {"description": "Lista com estado e progresso"}}}, "post": {"summary": "Converte {video_path, items:[{preset} | {spec, tracks?, name?}]}, na ordem; spec.kind = video|audio|image; no vídeo, spec.subs = none|embed|burn e sub_src; `batch` junta pedidos num lote (GET ?batch=)", "responses": {"201": {"description": "job_id e ids (imagem sai na hora, job_id nulo)"}, "422": {"description": "Imagem ilegível"}}}},
            "/api/convert/plan": {"post": {"summary": "Lote: {video_paths (até 50), items} diz o que cada saída gera em cada arquivo e o que é pulado, sem criar nada", "responses": {"200": {"description": "Arquivos (com o motivo de cada salto) e totais por saída"}, "400": {"description": "Pedido inválido"}}}},
            "/api/convert/extracted": {"get": {"summary": "Áudios tirados de vídeos, um item por vídeo, faixa e trecho, com os formatos dentro (video_path, q, sort)", "responses": {"200": {"description": "Itens"}}}},
            "/api/convert/{id}/file": {"get": {"summary": "Arquivo convertido (download=1 para baixar)", "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "integer"}}], "responses": {"200": {"description": "Arquivo, com byte-range"}}}},
            "/api/conversion-profiles": {
                "get": {
                    "summary": "Perfis de conversão do sistema e do usuário, com os valores aceitos em cada ajuste",
                    "responses": {"200": {"description": "Lista de perfis"}},
                },
                "post": {
                    "summary": "Cria um perfil de conversão pessoal",
                    "requestBody": {"required": True, "content": {"application/json": {"schema": {
                        "type": "object",
                        "required": ["name", "spec"],
                        "properties": {
                            "name": {"type": "string", "maxLength": 60},
                            "spec": {"type": "object", "properties": {
                                "codec": {"type": "string", "enum": ["h264", "h265"]},
                                "height": {"type": "integer", "enum": [0, 2160, 1440, 1080, 720, 480], "description": "0 = original"},
                                "quality": {"type": "string", "enum": ["high", "balanced", "economy"]},
                                "crf": {"type": ["integer", "null"], "minimum": 16, "maximum": 34},
                                "speed": {"type": "string", "enum": ["fast", "medium", "slow"]},
                                "fps": {"type": "integer", "enum": [0, 30, 60], "description": "0 = original"},
                                "audio_kbps": {"type": "integer", "enum": [96, 128, 192, 256, 320]},
                            }},
                        },
                    }}}},
                    "responses": {"201": {"description": "Perfil criado"}, "400": {"description": "Valor inválido"}},
                },
            },
            "/api/system": {
                "get": {
                    "summary": "Estatísticas globais do sistema (pastas, vídeos, legendas, cenas, disco)",
                    "responses": {"200": {"description": "Métricas do sistema"}},
                }
            },
        },
    }
