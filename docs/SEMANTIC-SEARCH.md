# Busca semântica / híbrida

A aba **Busca geral** (atalho `1`) pesquisa falas **e** cenas num único ranking,
combinando palavra-chave (BM25) com similaridade semântica (embeddings).
Encontra "falou de dinheiro" mesmo quando a fala foi "grana" ou "orçamento".

## Como funciona

- Modelo de embeddings servido pelo **Ollama** (`OLLAMA_EMBED_MODEL`).
- O **Meilisearch** chama o Ollama sozinho: ao indexar documentos e a cada busca
  (para vetorizar a consulta). O indexer só configura o embedder `default` nos
  índices `videos` (campo `context`) e `video_scenes` (`description`).
- **Janela de contexto**: segmentos de legenda curtos ("clientes.") geram vetores
  genéricos que poluem o topo. Cada legenda tem um campo `context` = o próprio
  segmento + vizinhos até `EMBED_CONTEXT_MIN_CHARS` (padrão 200, no máx. 2 de cada
  lado). Ele só alimenta o embedding: exibição, destaque e busca por palavra
  continuam no `text`.
- `/api/search/all` usa *multi-search federado*; `/api/search` e
  `/api/search/scenes` também aceitam `mode`.

| `mode`     | `semanticRatio` | Uso                                   |
|------------|-----------------|---------------------------------------|
| `hybrid`   | 0.5             | padrão                                |
| `semantic` | 1.0             | só significado                        |
| `keyword`  | —               | só termos exatos (comportamento antigo) |

Consultas com menos de 4 caracteres (usuário ainda digitando) usam só
palavra-chave/prefixo: a parte vetorial sempre devolve "os menos distantes" e,
sem significado na consulta, isso é ruído. A resposta traz `"mode_reason": "short_query"`.

Se o embedder ainda não estiver pronto (ou o Ollama estiver fora), a API cai
automaticamente para `keyword` e devolve `"mode": "keyword"` com
`"mode_reason": "embedder_unavailable"`; só nesse caso a UI mostra um aviso.

## Vídeos já processados

**Não precisam ser reprocessados.** Ao receber a configuração do embedder, o
Meilisearch vetoriza em background todos os documentos existentes. Acompanhe em
`GET /tasks?types=settingsUpdate` no Meilisearch. Enquanto isso, a busca segue
funcionando (resultados ainda não vetorizados aparecem só por palavra-chave).

## Manutenção automática do índice

Na inicialização, o indexer roda uma manutenção única (versionada em
`settings.index_maintenance_version` no SQLite) que preenche o `context` das
legendas existentes e remove cenas gravadas com recusa do modelo de visão
("I'm sorry, I cannot assist…"). Recusas novas são detectadas na hora: o frame é
reenviado uma vez com instrução explícita e, se a recusa persistir, a cena é
ignorada; na tradução, a recusa é descartada e o texto original é mantido.

## Gravação no índice e Ollama indisponível

Com o embedder configurado, **cada gravação de documentos depende do Ollama**: se
ele estiver fora, o Meilisearch não gera o vetor e a task inteira falha (os
documentos não entram nem na busca por palavra-chave). Por isso o indexer grava
tudo por `index_documents()`, que envia, **espera a task** e confere o status:

- falha → nova tentativa com backoff (`INDEX_WRITE_RETRIES`, padrão 3);
- falha de embedding com o Ollama inacessível → erro imediato (o Meilisearch já
  tentou por ~9 min antes de falhar a task; insistir só trava a fila);
- erro persistente → o step termina como `failed` e o job vai para a fila com
  **"tentar de novo"**. Os IDs são determinísticos, então regravar é idempotente.

As cenas são gravadas em lotes de `SCENES_FLUSH_EVERY` frames (padrão 10); o
checkpoint só avança depois que o lote foi gravado, então um retry refaz no
máximo um lote. Erro HTTP do Ollama ao descrever um frame também falha o step
(antes a cena era pulada em silêncio). A manutenção do índice só marca `index_maintenance_version`
depois que todas as tasks terminam com sucesso.

## Upgrade a partir do Meilisearch v1.7

A busca híbrida exige Meilisearch ≥ v1.13 (o compose usa v1.15). O banco da v1.7
não abre na versão nova, então é preciso migrar via dump **uma vez**, com o
container antigo ainda rodando:

```bash
git pull                       # traz o compose com a v1.15
./scripts/migrate-meili.sh     # dump na v1.7 → import na v1.15
```

O banco antigo fica preservado em `data.ms.v1.7-bak` dentro do volume `meili_data`.
Instalações novas não precisam disso.

## Configuração

| Variável             | Padrão                    | Notas |
|----------------------|---------------------------|-------|
| `OLLAMA_EMBED_MODEL` | `paraphrase-multilingual` | vazio desativa. Validado com dados reais (todos os presets) |
| `EMBED_CONTEXT_MIN_CHARS` | `200`             | tamanho mínimo do texto vetorizado por legenda (segmento + vizinhos) |
| `SEMANTIC_MIN_SCORE` | `0.65`                    | corte de relevância (0–1); suba se vier ruído, baixe se faltar resultado |
| `INDEX_WRITE_RETRIES` | `3`                      | tentativas por gravação no Meilisearch antes de falhar o step |
| `INDEX_RETRY_BACKOFF` | `5`                      | segundos de espera inicial entre tentativas (dobra a cada uma) |
| `INDEX_TASK_TIMEOUT` | `900`                     | segundos de espera por task do Meilisearch |
| `SCENES_FLUSH_EVERY` | `10`                      | frames de cenas por lote gravado (alinhado ao checkpoint) |

Trocar o modelo faz o Meilisearch **revetorizar** todo o acervo (dimensões mudam).

**Cada modelo tem sua escala de score**: ao trocar, recalibre `SEMANTIC_MIN_SCORE`.
Teste em 2026-12-23 (RTX 3060, 1 vídeo, 61 documentos): o `bge-m3` não superou o
`paraphrase-multilingual` e separou pior relevante × ruído (acertos ~0,73,
ruído ~0,69 — nenhum corte funciona). Com 0,6 ele devolve quase o acervo inteiro.
Reteste em 2026-12-23 com 18 vídeos (554 falas, 374 cenas), consultas relevantes × distratoras
(futebol, bolo, pneu, avião), só semântica:

| embedder | relevantes (falas / cenas) | distratores (falas / cenas) |
|---|---|---|
| `paraphrase-multilingual` | 0,75–0,86 / 0,85–0,92 | até 0,71 / até 0,62 |
| `bge-m3` | 0,74–0,79 / 0,85–0,89 | até 0,73 / até 0,76 |

O `bge-m3` acerta um pouco melhor o topo das falas, mas não há corte que separe relevante de ruído;
segue o `paraphrase-multilingual`. Com ele, 0,65 ainda deixa passar ruído nas falas e **0,72** corta
todos os distratores sem perder os relevantes (adotado como padrão).
Ressalva: todo o acervo de teste são entrevistas no mesmo local.

Calibração do `paraphrase-multilingual` (mesmo teste, nº de resultados na busca geral):

| consulta | 0,60 | 0,65 | 0,70 |
|---|---|---|---|
| "quanto custa" (não existe no acervo) | 5 | **0** | 0 |
| "Solu" (digitando) | 17 | **0** | 0 |
| "construção de casas" | 21 | **4** | 0 |
| "atendimento ao consumidor" | 31 | **16** | 8 |

0,65 zera o ruído e mantém os acertos; 0,70 já perde consultas válidas. _(Teste antigo, com 1 vídeo; substituído pelo reteste acima, que adotou 0,72.)_

## Desempenho (CPU / J1800)

- `paraphrase-multilingual` (~280M parâmetros) é leve o bastante para CPU.
- Com `OLLAMA_MAX_LOADED_MODELS=1`, o modelo de embeddings disputa memória com o
  modelo de cenas/tradução: durante a indexação o Ollama troca de modelo com
  frequência. Funciona, só fica mais lento. Com RAM sobrando, use `2`.
- **Assistente (Perguntar):** cada pergunta vetoriza a busca (embeddings) e depois chama o modelo de
  chat. Com `OLLAMA_MAX_LOADED_MODELS=1` os dois se expulsam da memória e o 1º token leva ~6 s toda
  vez; com `2` (e `OLLAMA_KEEP_ALIVE` maior) cai para dezenas de ms. Veja o painel Admin > Medições de IA.
  Depois de reiniciar o Ollama, a 1ª pergunta paga o carregamento a frio (na VM de teste, ~70 s).
- A primeira vetorização de um acervo grande pode levar horas — rode overnight.
