# Frontend — Documento de Design (SDD)

> Leia junto com `CLAUDE.md`. Este arquivo descreve a arquitetura do frontend e serve como fonte de verdade para futuras modificações de UI.

---

## 1. Páginas

| Rota | Template | Função |
|------|----------|--------|
| `/` | `index.html` | Busca, cenas, listagem de vídeos (abas) |
| `/video?path=&t=` | `video.html` | Detalhe de vídeo: player + legenda + cenas |

---

## 2. Configuração injetável (`web/config.json`)

Permite que quem usa o projeto personalize a identidade visual **sem alterar código**.

```json
{
  "logo_url": "",
  "title": "VidFind",
  "theme": "grafite",
  "lang": "pt",
  "resolutions": ["4k", "1080p", "720p"]
}
```

| Campo | Tipo | Descrição |
|-------|------|-----------|
| `logo_url` | string ou null | URL/path da logo. Vazio (padrão) mostra o logo em texto. |
| `title` | string ou null | Nome exibido no menu lateral (no lugar do logo em texto) e na aba do navegador. |
| `theme` | `"auto"` \| `"grafite"` \| `"lago"` \| `"ameixa"` \| `"claro"` \| `"estudio"` \| `"contraste"` \| `"sepia"` \| `"papel"` | Tema padrão (pode ser sobrescrito pelo usuário nas Configurações rápidas). |
| `lang` | `"pt"` \| `"en"` \| `"es"` | Idioma padrão da **interface** (pode ser sobrescrito pelo usuário nas Configurações rápidas). |
| `resolutions` | string[] | Tokens de resolução para o menu de download, em ordem de exibição. Ver §4.3. |

O frontend carrega via `GET /api/config`. Falhas silenciosas — o sistema funciona sem o arquivo.

### Regra de prioridade de tema
1. `localStorage.getItem("vf-theme")` (escolha do usuário)
2. `config.json > theme`
3. Fallback: `"grafite"`

Nomes antigos salvos no navegador ou no `config.json` viram o mais próximo: `nocturne` e `onedark` → `grafite`, `ocean` → `lago`, `palenight` → `ameixa`.

---

## 3. Sistema de temas

Temas são controlados pelo atributo `data-theme` na tag `<html>`. Nunca hardcode cores — use sempre variáveis CSS.

Cada tema define **apenas 5 roles**; todas as rampas de cor (100–900), o divider e as
sombras **derivam por fórmula** (`color-mix`) desses 5 valores. Assim um tema novo só
precisa dessas 5 linhas.

Os tokens ficam **só em `web/static/theme.css`** (nenhuma página redefine cores). Temas: `grafite` (padrão),
`lago`, `ameixa`, `claro`, `estudio` (cinza sem matiz, para avaliar cor), `contraste` (alto contraste, linhas e
textos secundários reforçados), `sepia` e `papel`. Nos claros (`claro`, `papel`) a rampa do destaque é invertida.
`auto` é só uma escolha: `data-theme` recebe `claro` ou `grafite` conforme o sistema. O id não muda se o nome na tela mudar.
Nomes na tela: Core, Data Hub, Linhagem, Staging, Baseline, Validação, Legado e Dicionário (ids na mesma ordem).

### Roles (definidos por tema) + rampas derivadas

| Variável | Uso |
|----------|-----|
| `--color-bg` | Fundo da página |
| `--color-surface` | Fundo de cards/painéis |
| `--color-text` | Texto principal |
| `--color-accent` / `--color-accent-2` | Destaque (linhas, texto ativo, botão primário, `<mark>`) |
| `--color-accent-100..900` | Rampa do accent (derivada) |
| `--color-neutral-100..900` | Rampa neutra derivada de text↔bg (labels, bordas, muted) |
| `--color-divider` | Divisórias (`text 16%` transparente) |
| `--shadow-sm/md/lg` | Sombras (contorno + drop shadow) |

`<mark>` de busca usa `--color-accent-800` (fundo) + `--color-accent-100` (texto).

Tema, idioma e o balão do assistente ficam nas **Configurações rápidas** (engrenagem na barra superior; no login, só
o idioma), em `static/shell.js`, que expõe `VFTheme.set(id, lembrar)`; o tema vai em
`data-theme` e persiste em `localStorage["vf-theme"]`.
Tema e idioma também ficam na conta (`PATCH /api/me/prefs` `{theme, lang}`): a conta vale mais que o navegador, e
quem só tinha a escolha local a leva para a conta no primeiro acesso.

> **`video.html`** usa uma camada de *aliases* (`--bg`, `--surface`, `--border`,
> `--accent`, etc. → tokens `--color-*`) para reaproveitar seu CSS existente. Em
> código novo, prefira os tokens `--color-*` diretamente.

---

## 4. Tipografia

Fonte única: **Schibsted Grotesk** (Google Fonts), exposta como `--font-heading` e `--font-body`.

| Peso | Uso |
|------|-----|
| `500` (às vezes 600) | Títulos, labels, botões, contadores, timestamps |
| `400` | Texto corrido, cards, UI geral |

- **Tamanho base**: `15px` (body)
- **Labels**: `11px` uppercase + `letter-spacing: .06em`
- **Texto de resultado**: `14px`

## 4.1 Ícones

Ícones são **SVG inline self-hosted** (sem CDN — o app roda offline/LAN). No
`index.html` há um mapa `ICONS` (markup de cada ícone) e um helper `icon(name, cls)`
que devolve o `<svg viewBox="0 0 24 24">`. Para adicionar um ícone, inclua a entrada
em `ICONS` e use `icon("nome")`. `video.html` usa glyphs unicode simples.

## 4.2 Internacionalização (i18n) — só a interface

A i18n cobre **apenas os textos da interface**, não o conteúdo indexado (falas/cenas
seguem no idioma do acervo). Módulo compartilhado: [`web/static/i18n.js`](web/static/i18n.js),
carregado por `index.html` e `video.html` via `<script src="/static/i18n.js">`. Sem
build, sem dependência.

API (`window.VFI18N` + global `t`):

| Chamada | Uso |
|---------|-----|
| `VFI18N.init(configLang?)` | Uma vez, cedo. Define o idioma: `localStorage["vf-lang"]` → `config.lang` → `"pt"` |
| `t("chave", { var })` | Traduz, com interpolação `{var}` |
| `VFI18N.applyStatic(root?)` | Preenche `[data-i18n]` (textContent), `[data-i18n-ph]` (placeholder), `[data-i18n-title]` (title) |
| `VFI18N.setLang("en")` | Troca idioma: persiste, seta `<html lang>`, aplica estáticos e dispara `onChange` |
| `VFI18N.onChange(fn)` | Callback de re-render ao trocar idioma |
| `VFI18N.langs` / `VFI18N.lang` | Idiomas disponíveis `[{id,label}]` / idioma atual |

**Dois tipos de string:**
- **Estáticas no HTML** → marcadas com `data-i18n="chave"` (ou `-ph`/`-title`); traduzidas por `applyStatic()`.
- **Geradas por JS** (render de resultados, cards, diálogos) → usam `t("chave")` direto; a
  troca de idioma re-renderiza (via `refreshI18n()` em index.html / `onChange` em video.html).

**Nunca** ponha `data-i18n` em elemento cujo texto é dado dinâmico (ex.: `#detail-name`
recebe o nome do vídeo) — o `applyStatic()` sobrescreveria o dado.

Seletor de idioma: `<select id="ui-lang">` na barra superior (criado pelo `shell.js`) e no login. Formatação de
número/data segue o idioma (`pt-BR`/`en-US`). `data-i18n-aria` preenche o `aria-label`.

### Regra de prioridade de idioma
1. `localStorage.getItem("vf-lang")` (escolha do usuário)
2. `config.json > lang`
3. Fallback: `"pt"`

---

## 4.3 Download por resolução

O botão **VÍDEO** (resultados de busca e cards de vídeo) baixa o arquivo. Quando o
acervo tem o mesmo vídeo em várias resoluções, o botão vira um **menu** para o
usuário escolher qual baixar (label + tamanho do arquivo).

**Convenção de acervo (pasta + sufixo espelhados):** a resolução aparece **tanto**
no primeiro segmento de pasta sob `VIDEOS_PATH` **quanto** como sufixo `_<token>` no
nome do arquivo. Só o `1080p` é indexado; as demais são derivadas dele:

```
1080p/STUDIO HEXATA/SINDUSCON/C0214_169_1080p.mp4   ← indexado
   4k/STUDIO HEXATA/SINDUSCON/C0214_169_4k.mp4      ← derivado (troca pasta + sufixo)
 720p/STUDIO HEXATA/SINDUSCON/C0214_169_720p.mp4
```

**Fluxo:**
1. O front (só conhece o path do `1080p`) chama `GET /api/resolutions?video_path=`.
2. O backend deriva os candidatos para cada token de `config.json > resolutions`,
   **checa `os.path.exists`** e retorna só os que existem em disco
   (`{ token, label, path, size }`), na ordem do config.
3. **0 ou 1 variante** → baixa direto o original (botão simples, sem menu).
   **2+** → abre o menu `.dl-menu` (label do backend + `fmtBytes(size)`); cada item
   dispara `GET /api/video?path=<variante>&download=1`. Fecha por clique-fora ou `Esc`.

Config-driven e existence-checked: enquanto o acervo tiver só uma resolução, o botão
não muda; ao adicionar os arquivos espelhados (4K/720p), o menu surge sozinho — sem
tocar no código. Tokens não-reconhecidos no 1º segmento de pasta ou paths fora de
`VIDEOS_PATH` retornam lista vazia (fallback seguro para download único).

---

## 5. Estrutura e componentes (`index.html`)

### Base comum (`static/shell.js` + `theme.css`)

Toda tela inclui `<script src="/static/shell.js" data-page="…">` como primeiro elemento do `<body>`. Ele cria o
menu lateral (`#vf-side`, com `#nav-list`) e a barra superior (`#vf-top`: engrenagem das Configurações rápidas, usuário,
Sair). Página nova não desenha cabeçalho próprio; o que for só dela vai em `#vf-page-tools`. `data-page="login"` e
`?embed=1` aplicam apenas o tema.

- Itens que são abas do `index.html` têm `.nav-item[data-tab]` e apontam para `/?tab=<id>`; o `index` intercepta o
  clique e troca de aba sem recarregar. Os demais são `.vf-link`.
- Até `820px` o menu vira gaveta (botão **Menu**, fecha com Esc ou clique fora).
- Acessibilidade: um `h1` e uma região principal por tela, foco visível, `aria-current` no item ativo, rótulo em
  todo campo, "reduzir movimento" respeitado.

Layout do `index.html`: barra superior do shell, `.stats-btn` em `#vf-page-tools`, conteúdo e rodapé.

### `.filter-bar` — Barra de filtros (topo do `main`)
Não aparece na aba Vídeos (o Acervo tem filtros próprios). Campo de busca (`.field.grow`) + `<select>` de coleção
(`.field.folder`, `#folder-select`, reconstruído por aba em `buildFolderSelect()`).

### Estado vazio (`.empty`) — Legendas/Cenas sem query
4 `.stat-card` (legendas, cenas, vídeos, pastas) + `.chips` de **buscas recentes**
(`localStorage["vf-recent"]`, dedupe, até 8; clique preenche a busca) + hint.

### `.card.rcard` — Resultado de busca
Linha: coluna de timestamp + tag (LEGENDA/CENA) | corpo (path/câmera + texto com
`<mark>` + ações). Botões variam: Legenda → VER VÍDEO/SRT/TXT/VÍDEO/COPIAR;
Cena → VER VÍDEO/VÍDEO/COPIAR (sem SRT/TXT).

### Acervo (aba Vídeos): `static/library.js` + `library.css`
`<section id="library">`, separado de `#content` para os campos não perderem o foco. O `index` chama
`VFLibrary.init(el, {icon, escHtml, fmtBytes, play, download})` **antes** do primeiro `setTab` (a URL traz os
filtros) e depois `show()`, `hide()`, `relabel()` (troca de idioma) e `focusSearch()` (tecla `/`).

- Filtros, ordenação e páginas vêm de `/api/library`; as opções mostram a contagem (`facets`). O estado fica na URL.
- Visões **Grade** (`.lib-card`, prévia sem som ao passar o mouse, desligada com "reduzir movimento" ou sem mouse)
  e **Tabela técnica** (`.lib-table`, rola sozinha em tela estreita); a escolha fica em `localStorage["vf-lib-view"]`.
- Marcar vídeos abre a barra de mudança de coleção; a seleção vale entre páginas.

### `.btn` — Botão/link de ação
Variantes: `.btn-primary` (accent), `.btn-secondary` (borda neutra),
`.btn-ghost` (sem borda), `.btn-icon`, `.copied` (feedback de clipboard).

### Diálogos e modal
`.dialog-backdrop` + `.dialog` para **Sobre** (`#about-dialog`, estático) e
**Dados do sistema** (`#system-dialog`, populado por `/api/system` com fallback).
`.dialog-backdrop.vm` (`#video-modal`) é o **modal de player**: abre pelo botão
VER VÍDEO, faz `currentTime = start` no `loadedmetadata`, mostra "saltou para
HH:MM:SS" e link "abrir página completa" → `/video`. Fecha por X, clique fora e `Esc`.

### Atalhos de teclado
`/` foca a busca; `1`–`6` trocam de tela (seção 5.1); `Esc` fecha modal/diálogo/popover.
Ignorados quando o foco está num campo (exceto `Esc`).

---

## 5.1 Início e busca (`/`)

- `?tab=inicio` (padrão): `static/home.js` + `home.css`, dados de `GET /api/home`; o botão "Dados do sistema" fica aqui
- Busca: campo único na barra do topo (`#vf-q`, criado por `shell.js`). Na Busca procura ao digitar; nas outras telas, Enter abre a Busca. `/` foca o campo (no Acervo, o filtro por nome)
- A URL guarda `q` e `type` (voltar do vídeo restaura os resultados)
- Resultados agrupados por vídeo, na ordem do melhor trecho; 3 trechos visíveis e "Mostrar mais"
- Atalhos 1–6: Início, Busca, Vídeos, Assistente, Criar, Adicionar
- Abaixo da Busca, "Encontrado nos campos" (`#field-hits`, `GET /api/fields/search`)

## 5.2 Adicionar (`/upload`) e Admin

- `/upload?src=file|link|folder`: enviar arquivo (no próprio template), de um link (`static/add_link.js`) e pasta de rede (`static/add_folder.js`); estilo em `add.css`. `/?tab=downloader` e `/admin#inbox` redirecionam
- **Fila** é tela própria (`/queue`, mesmo template do Admin; `/admin#queue` redireciona). Menu: "Admin" só para administradores; "Fila" e "Área criativa" conforme `access` de `/api/auth/me` (editor sem Área criativa vê "Receitas" no menu principal)
- Admin em três grupos (`.adm-nav`): Acervo (Coleções, Tags, Campos); IA (Modelos, Medições, Skills); Sistema (Usuários, API Keys, Configurações)
- Campos personalizados: `static/fields.js` + `fields.css` (`VFFields.video`, `.manager`, `.showHits`). Sugestão da IA nunca é gravada sem a pessoa salvar

---

## 6. Página de detalhe de vídeo (`/video`)

### Parâmetros de URL
- `path` (obrigatório): caminho do vídeo codificado com `encodeURIComponent`
- `t` (opcional): timestamp em segundos para iniciar o seek

### Layout (`web/static/video.css`)
Duas colunas quando o conteúdo tem 900 px ou mais (container query: conta o menu e o assistente aberto):
à esquerda player, linha do tempo, nome/ficha resumida, **Gerenciar** e o andamento do job; à direita o painel com
abas Transcrição, Cenas, Detalhes, Cortes e Comentários (botão "Ampliar painel"). Abaixo disso vira uma coluna que rola.

### Comportamento
- Legenda no player: `<track kind="captions">` de `/api/subtitle?...&format=vtt`, no idioma escolhido; liga/desliga em `localStorage["vf-captions"]`
- Falas e cenas são botões (`.sub-row`); a linha atual leva `aria-current` e o painel acompanha, sem puxar quem está com mouse ou foco nele
- Linha do tempo: `role="slider"`; ← → 5 s, Page Up/Down fala seguinte/anterior, Home/End
- Detalhes: `GET /api/video/tech` (todas as faixas) + versões com `/api/metadata` sob demanda
- Gerenciar (`<dialog>`): SRT, TXT, cenas, versões do vídeo, coleção, miniatura, tags e apagar
- Com mais de um idioma, abre no idioma original do vídeo
- Comentários (`static/comments.js`, `/api/video/comments`): lista na ordem do vídeo (gerais no fim), respostas em um nível, resolver, "Criar corte daqui"; marcadores na quarta trilha da linha do tempo (só abertos); começar a escrever pausa o vídeo; Ctrl+Enter envia; o foco volta ao botão usado
- Revisão: `<select>` no título (`PUT /api/video/review`), com cor **e** texto; no Acervo vira filtro e selo
- Download de cenas → `GET /api/scenes/txt?video_path=...`
- Botão voltar: `history.back()` se `document.referrer` for a mesma origem, senão `/`

---

## 7. APIs consumidas pelo frontend

| Método | Rota | Usado em |
|--------|------|----------|
| `GET` | `/api/config` | Toda página — logo, título, tema |
| `GET/POST/PATCH/DELETE` | `/api/video/comments[/<id>]`, `PUT /api/video/review` | Página do vídeo: comentários e status de revisão |
| `GET` | `/api/stats` | Header — contagem de legendas/cenas |
| `GET` | `/api/system` | Diálogo "Dados do sistema" (pastas, vídeos, legendas, cenas, última indexação, espaço) |
| `GET` | `/api/search/all` | Aba Busca geral (falas + cenas, `mode`) |
| `GET` | `/api/languages` | `<select id=content-lang-select>` (idioma do conteúdo nas abas de busca; `localStorage["vf-content-lang"]`, padrão = idioma da UI se existir no acervo) |
| `GET` | `/api/folders` | Valores para o filtro de coleção (Legendas/Cenas) |
| `GET/POST/PATCH/DELETE` | `/api/collections[/<id>]` | Nomes das coleções (`web/static/collections.js`: rótulo, lista de escolha e cadastro em Admin > Coleções) |
| `GET` | `/api/search?q=&folder=&limit=` | Aba Legendas |
| `GET` | `/api/search/scenes?q=&folder=&limit=` | Aba Cenas |
| `GET` | `/api/library` | Aba Vídeos (Acervo): filtros, ordenação, páginas e contagens |
| `GET` | `/api/videos` | Contagem de vídeos; Perguntar, Receitas e Área criativa |
| `GET` | `/api/ai/models` | Assistente: seletor de modelo (Local/Remoto) |
| `POST` | `/api/ask` | Assistente: sempre `agent:true`, com `video_path` do vídeo aberto; SSE (`meta`/`tool`/`token`/`done`/`error`), citações `[n]` e link para o Acervo filtrado (`sources` com `type:"library"`; em perguntas "quais", `videos: [{name,path}]` com a lista completa) |
| `GET` | `/api/ai/conversations/<id>/stream` | Assistente: reata a resposta em andamento depois de trocar de tela (a conversa traz `running`) |
| `GET/DELETE` | `/api/ai/conversations[/<id>]` | Assistente: lista de conversas por usuário |
| `GET/PATCH` | `/api/me/prefs` (`assistant`) | Perfil: liga/desliga o balão |
| `POST` | `/api/edits/plan`, `/api/edits/<id>/approve` | Receitas → "Aplicar a um vídeo": mostra o plano proposto, só enfileira ao aprovar; "Minhas edições" (`GET /api/edits`, atualiza sozinha enquanto há job ativo) com Assistir/Baixar (`/api/edits/<id>/download`) |
| `GET/POST/PATCH/DELETE` | `/api/recipes[/<id>]` | Aba Receitas (tecla `6`): lista (minhas + compartilhadas), editor com 7 campos, versões (`/versions`, `/restore/<v>`), cópia (`/duplicate`), compartilhar (`/shares`, `/people`), Markdown (`?format=md`) |
| `GET/POST/DELETE` | `/api/downloads[/<id>]`, `/<id>/cancel`, `/<id>/retry` | Aba Downloader (tecla `7`): links, qualidade, pasta; lista "Meus downloads" atualiza sozinha (2 s) enquanto há item ativo. Últimas opções em `localStorage["vf-dl-form"]` |
| `GET/POST/PATCH/DELETE` | `/api/conversion-profiles[/<id>]`, `/<id>/duplicate` | `web/static/conversion.js`: `VFConv.picker(el, {rawSafe})` (Downloader, Upload, importação; última escolha em `localStorage["vf-conv"]`) e `VFConv.manager(el)` (`/profile#conversion`) |
| `GET/PUT/DELETE` | `/api/downloads/cookies` | `/admin` > Configurações Globais: envia/remove o `cookies.txt` (a API devolve só os domínios) |
| `GET` | `/api/transcript?video_path=` | Modal de legenda (index), aba Legenda (video.html) |
| `GET` | `/api/scenes?video_path=` | Aba Cenas (video.html) |
| `GET` | `/api/subtitle?video_path=` | Download SRT; `&format=vtt` é a legenda do player |
| `GET` | `/api/transcript/txt?video_path=` | Download TXT |
| `GET` | `/api/scenes/txt?video_path=` | Download descrição de cenas |
| `GET` | `/api/video?path=&download=1` | Download de vídeo |
| `GET` | `/api/video?path=` | Streaming para `<video>` |
| `GET` | `/api/resolutions?video_path=` | Variantes de resolução em disco (menu de download) |

---

## 8. State management (index.html)

Todo estado vive em variáveis module-level no `<script>`:

| Variável | Tipo | Descrição |
|----------|------|-----------|
| `activeTab` | string | Aba ativa (`geral`/`legendas`/`cenas`/`videos`/`perguntar`/`receitas`/`downloader`; padrão `geral`) |
| `searchMode` | string | `hybrid`/`keyword`/`semantic`, `<select id=mode-select>`, persistido em `localStorage["vf-search-mode"]` |
| `folderByTab` | object | Pasta ativa por aba `{ geral, legendas, cenas, videos, perguntar, receitas, downloader }` |
| `foldersCaptions` | array | Pastas de `/api/folders` (Legendas/Cenas) |
| `allVideos` | array | Cache de todos os vídeos (filtro client-side) |
| `videosLoaded` | bool | Lazy load da aba Vídeos |
| `statsData` | object | `{ captions, scenes, videos, folders }` (contadores) |
| `lastResults` / `lastVideos` | array | Últimos itens renderizados (referenciados por `data-idx` no play/copy) |

---

## 9. Regras de extensão

- **Novo tema**: adicionar `[data-theme="nome"] { --color-bg/surface/text/accent/accent-2 }`
  (só 5 roles — as rampas caem por fórmula) + incluir em `THEMES` de
  `web/static/shell.js` e o nome `theme.<id>` nos três idiomas do `i18n.js`.
- **Texto novo**: entra em `pt`, `en` e `es`; com marcação própria use `data-i18n-html`
- **Novo idioma**: adicionar uma entrada em `TRANSLATIONS` e em `LANGS` no
  `web/static/i18n.js` (traduzindo todas as chaves existentes). Nada mais a mudar.
- **Nova string de UI**: adicionar a chave em `TRANSLATIONS` (pt **e** en) e usar
  `t("chave")` (JS) ou `data-i18n="chave"` (HTML estático).
- **Novo ícone**: adicionar entrada em `ICONS` e usar `icon("nome")`.
- **Novo campo no config.json**: ler em `fetch("/api/config").then(...)` e aplicar. Manter retrocompatibilidade (campos opcionais).
- **Nova aba em index.html**: adicionar o item em `static/shell.js` (`tab(id, chave)`), tratar em `setTab()`/`render()`, e um `TAB_DEFS`.
- **Novo botão de ação**: usar classe `.btn`. Adicionar `data-action="..."` e tratar no listener de delegação de `#content`.
- **Novos campos de vídeo no detalhe**: adicionar na response de `/api/videos` e renderizar em `renderVideos()`.

## Assistente (`web/static/assistant.js` + `assistant.css`)

Um componente só (`.vfa`), movido entre a gaveta (balão em todas as telas) e a aba Perguntar (`VFAssistant.page(el)` /
`leavePage()`). Tela nova precisa incluir os dois arquivos depois de `i18n.js`. Estado em `localStorage["vf-assistant"]`
(conversa aberta, gaveta aberta) e rascunho em `sessionStorage`. Minimizar (`–`, Esc) mantém a conversa; fechar (`×`)
começa outra. Ctrl+J abre e fecha. Acima de 1100px a gaveta fica ao lado do conteúdo (`body.vfa-docked`); abaixo de
600px ocupa a tela. Não abre junto com o painel de jobs. A espera é uma linha com as palavras de `asst.words`; leitor de
tela ouve só "está pensando" e a resposta pronta.
