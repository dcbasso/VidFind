# Frontend — Design Document (SDD)

> Read together with `CLAUDE.md`. This file describes the frontend architecture and is the source of truth for future UI changes.

---

## 1. Pages

| Route | Template | Purpose |
|------|----------|--------|
| `/` | `index.html` | Home, search, library (All/Videos/Audio/Images), assistant, recipes (tabs) |
| `/video?path=&t=` | `video.html` | Video and audio detail: player, timeline, tabs |
| `/image?path=` | `image.html` | Image detail |
| `/create` | `create.html` | Creative area |
| `/convert` | `convert.html` | Converter |
| `/upload` | `upload.html` | Add: upload, link, network folder |
| `/admin`, `/queue` | `admin.html` | Administration and processing queue |
| `/profile` | `profile.html` | User profile |
| `/login` | `login.html` | Sign in and first-run setup |

---

## 2. Injectable configuration (`web/config.json`)

Lets whoever uses the project customize the visual identity **without changing code**.

```json
{
  "logo_url": "",
  "title": "VidFind",
  "theme": "grafite",
  "lang": "en",
  "resolutions": ["4k", "1080p", "720p", "RAW"],
  "hidden_folder_segments": []
}
```

| Field | Type | Description |
|-------|------|-----------|
| `logo_url` | string or null | Logo URL/path. Empty (default) shows the text logo. |
| `title` | string or null | Name shown in the side menu (instead of the text logo) and in the browser tab. |
| `theme` | `"auto"` \| `"grafite"` \| `"lago"` \| `"ameixa"` \| `"claro"` \| `"estudio"` \| `"contraste"` \| `"sepia"` \| `"papel"` | Default theme (the user can override it in Quick settings). |
| `lang` | `"pt"` \| `"en"` \| `"es"` | Default **interface** language (the user can override it in Quick settings). |
| `resolutions` | string[] | Resolution tokens for the download menu, in display order. See §4.3. |
| `hidden_folder_segments` | string[] | Folder names left out of a collection's label while the collection has not been renamed. |

The frontend loads it through `GET /api/config`. Failures are silent: the system works without the file.

### Theme priority rule
1. `localStorage.getItem("vf-theme")` (user's choice)
2. `config.json > theme`
3. Fallback: `"grafite"`

Old names saved in the browser or in `config.json` map to the closest one: `nocturne` and `onedark` → `grafite`, `ocean` → `lago`, `palenight` → `ameixa`.

---

## 3. Theme system

Themes are controlled by the `data-theme` attribute on the `<html>` tag. Never hardcode colors; always use CSS variables.

Each theme defines **only 5 roles**; all color ramps (100–900), the divider and the
shadows **are derived by formula** (`color-mix`) from those 5 values. So a new theme
only needs those 5 lines.

The tokens live **only in `web/static/theme.css`** (no page redefines colors). Themes: `grafite` (default),
`lago`, `ameixa`, `claro`, `estudio` (hueless gray, for judging color), `contraste` (high contrast, stronger lines and
secondary text), `sepia` and `papel`. In the light ones (`claro`, `papel`) the accent ramp is inverted.
`auto` is only a choice: `data-theme` receives `claro` or `grafite` according to the system. The id does not change if
the on-screen name changes.
On-screen names (English): Core, Data Hub, Lineage, Staging, Baseline, Validation, Legacy and Dictionary (same order as the ids).

### Roles (defined per theme) + derived ramps

| Variable | Use |
|----------|-----|
| `--color-bg` | Page background |
| `--color-surface` | Card/panel background |
| `--color-text` | Main text |
| `--color-accent` / `--color-accent-2` | Highlight (lines, active text, primary button, `<mark>`) |
| `--color-accent-100..900` | Accent ramp (derived) |
| `--color-neutral-100..900` | Neutral ramp derived from text↔bg (labels, borders, muted) |
| `--color-divider` | Dividers (`text 16%` transparent) |
| `--shadow-sm/md/lg` | Shadows (outline + drop shadow) |

The search `<mark>` uses `--color-accent-800` (background) + `--color-accent-100` (text).

Theme, language and the assistant bubble live in **Quick settings** (gear in the top bar; on the login screen, only
the language), in `static/shell.js`, which exposes `VFTheme.set(id, remember)`; the theme goes into
`data-theme` and persists in `localStorage["vf-theme"]`.
Theme and language are also stored in the account (`PATCH /api/me/prefs` `{theme, lang}`): the account wins over the
browser, and whoever only had the local choice carries it to the account on first access.

> **`video.html`** uses an *alias* layer (`--bg`, `--surface`, `--border`,
> `--accent`, etc. → `--color-*` tokens) to reuse its existing CSS. In
> new code, prefer the `--color-*` tokens directly.

---

## 4. Typography

Single font: **Schibsted Grotesk** (Google Fonts), exposed as `--font-heading` and `--font-body`.

| Weight | Use |
|------|-----|
| `500` (sometimes 600) | Titles, labels, buttons, counters, timestamps |
| `400` | Body text, cards, general UI |

- **Base size**: `15px` (body)
- **Labels**: `11px` uppercase + `letter-spacing: .06em`
- **Result text**: `14px`

## 4.1 Icons

Icons are **self-hosted inline SVG** (no CDN: the app runs offline/LAN). In
`index.html` there is an `ICONS` map (markup of each icon) and an `icon(name, cls)` helper
that returns the `<svg viewBox="0 0 24 24">`. To add an icon, include the entry
in `ICONS` and use `icon("name")`. `video.html` uses simple unicode glyphs.

## 4.2 Internationalization (i18n) — interface only

i18n covers **only the interface texts**, not the indexed content (speech/scenes
stay in the archive's language). Shared module: [`web/static/i18n.js`](web/static/i18n.js),
loaded by every page via `<script src="/static/i18n.js">`. No
build, no dependency.

API (`window.VFI18N` + global `t`):

| Call | Use |
|---------|-----|
| `VFI18N.init(configLang?)` | Once, early. Sets the language: `localStorage["vf-lang"]` → `config.lang` → `"en"` |
| `t("key", { var })` | Translates, with `{var}` interpolation |
| `VFI18N.applyStatic(root?)` | Fills `[data-i18n]` (textContent), `[data-i18n-ph]` (placeholder), `[data-i18n-title]` (title) |
| `VFI18N.setLang("en")` | Changes language: persists, sets `<html lang>`, applies static texts and fires `onChange` |
| `VFI18N.onChange(fn)` | Re-render callback on language change |
| `VFI18N.serverText(text)` | Translates a message the server stored or returned in English (`shared/messages.py`) |
| `VFI18N.langs` / `VFI18N.lang` | Available languages `[{id,label}]` / current language |

**Two kinds of strings:**
- **Static in HTML** → marked with `data-i18n="key"` (or `-ph`/`-title`); translated by `applyStatic()`.
- **Generated by JS** (result rendering, cards, dialogs) → use `t("key")` directly; a
  language change re-renders them (via `refreshI18n()` in index.html / `onChange` in video.html).

**Never** put `data-i18n` on an element whose text is dynamic data (for example, `#detail-name`
receives the video name): `applyStatic()` would overwrite the data.

Language selector: `<select id="ui-lang">` in the top bar (created by `shell.js`) and on the login screen. Number/date
formatting follows the language (`pt-BR`/`es`/`en`). `data-i18n-aria` fills `aria-label`.

### Language priority rule
1. `localStorage.getItem("vf-lang")` (user's choice)
2. `config.json > lang`
3. Fallback: `"en"`

---

## 4.3 Download by resolution

The **VIDEO** button (search results and video cards) downloads the file. When the
archive has the same video in several resolutions, the button becomes a **menu** so the
user can choose which one to download (label + file size).

**Archive convention (mirrored folder + suffix):** the resolution appears **both**
in the first folder segment under `VIDEOS_PATH` **and** as a `_<token>` suffix in the
file name. Only `1080p` is indexed; the others are derived from it:

```
1080p/events/opening/C0214_169_1080p.mp4   ← indexed
   4k/events/opening/C0214_169_4k.mp4      ← derived (swap folder + suffix)
 720p/events/opening/C0214_169_720p.mp4
```

**Flow:**
1. The front end (which only knows the `1080p` path) calls `GET /api/resolutions?video_path=`.
2. The back end derives the candidates for each token in `config.json > resolutions`,
   **checks `os.path.exists`** and returns only those present on disk
   (`{ token, label, path, size }`), in config order.
3. **0 or 1 variant** → downloads the original directly (plain button, no menu).
   **2+** → opens the `.dl-menu` menu (back end label + `fmtBytes(size)`); each item
   triggers `GET /api/video?path=<variant>&download=1`. Closes on outside click or `Esc`.

Config-driven and existence-checked: while the archive has a single resolution, the button
does not change; when the mirrored files are added (4K/720p), the menu appears by itself,
without touching the code. Unrecognized tokens in the first folder segment or paths outside
`VIDEOS_PATH` return an empty list (safe fallback to a single download).

---

## 5. Structure and components (`index.html`)

### Common base (`static/shell.js` + `theme.css`)

Every screen includes `<script src="/static/shell.js" data-page="…">` as the first element of `<body>`. It creates the
side menu (`#vf-side`, with `#nav-list`) and the top bar (`#vf-top`: Quick settings gear, user,
Sign out). A new page does not draw its own header; anything specific to it goes in `#vf-page-tools`.
`data-page="login"` and `?embed=1` apply only the theme.

- Items that are `index.html` tabs have `.nav-item[data-tab]` and point to `/?tab=<id>`; `index` intercepts the
  click and switches tabs without reloading. The others are `.vf-link`.
- Up to `820px` the menu becomes a drawer (**Menu** button, closes with Esc or outside click).
- Accessibility: one `h1` and one main region per screen, visible focus, `aria-current` on the active item, a label on
  every field, "reduce motion" respected.

`index.html` layout: shell top bar, `.stats-btn` in `#vf-page-tools`, content and footer.

### `.filter-bar` — Filter bar (top of `main`)
Not shown on the Videos tab (the Library has its own filters). Search field (`.field.grow`) + collection `<select>`
(`.field.folder`, `#folder-select`, rebuilt per tab in `buildFolderSelect()`).

### Empty state (`.empty`) — Subtitles/Scenes without a query
4 `.stat-card` (subtitles, scenes, videos, folders) + `.chips` with **recent searches**
(`localStorage["vf-recent"]`, deduplicated, up to 8; clicking fills the search) + hint.

### `.card.rcard` — Search result
Row: timestamp column + tag (SUBTITLE/SCENE) | body (path/camera + text with
`<mark>` + actions). Buttons vary: Subtitle → WATCH VIDEO/SRT/TXT/VIDEO/COPY;
Scene → WATCH VIDEO/VIDEO/COPY (no SRT/TXT).

### Library (Videos tab): `static/library.js` + `library.css`
`<section id="library">`, separate from `#content` so the fields do not lose focus. `index` calls
`VFLibrary.init(el, {icon, escHtml, fmtBytes, play, download})` **before** the first `setTab` (the URL carries the
filters) and then `show()`, `hide()`, `relabel()` (language change) and `focusSearch()` (`/` key).

- Filters, sorting and pages come from `/api/library`; options show counts (`facets`). State is kept in the URL.
- **Grid** view (`.lib-card`, muted preview on hover, off with "reduce motion" or without a mouse)
  and **Technical table** (`.lib-table`, scrolls on its own on narrow screens); the choice is kept in `localStorage["vf-lib-view"]`.
- Checking videos opens the change-collection bar; the selection persists across pages.

### `.btn` — Action button/link
Variants: `.btn-primary` (accent), `.btn-secondary` (neutral border),
`.btn-ghost` (no border), `.btn-icon`, `.copied` (clipboard feedback).

### Dialogs and modal
`.dialog-backdrop` + `.dialog` for **About** (`#about-dialog`, static) and
**System data** (`#system-dialog`, filled by `/api/system` with fallback).
`.dialog-backdrop.vm` (`#video-modal`) is the **player modal**: opened by the
WATCH VIDEO button, sets `currentTime = start` on `loadedmetadata`, shows "jumped to
HH:MM:SS" and an "open full page" link → `/video`. Closes with X, outside click and `Esc`.

### Keyboard shortcuts
`/` focuses the search; `1`–`8` switch screens (section 5.1) and `9` opens Add; `Esc` closes modal/dialog/popover.
Ignored when focus is in a field (except `Esc`).

---

## 5.1 Home and search (`/`)

- `?tab=inicio` (default): `static/home.js` + `home.css`, data from `GET /api/home`; the "System data" button lives here
- Search: single field in the top bar (`#vf-q`, created by `shell.js`). In Search it searches as you type; on other screens, Enter opens Search. `/` focuses the field (in the Library, the name filter)
- The URL keeps `q` and `type` (going back from a video restores the results)
- Results grouped by video, ordered by the best excerpt; 3 excerpts visible and "Show more"
- Shortcuts 1–9: Home, Search, All, Videos, Audio, Images, Assistant, Creative area, Add
- Below Search, "Found in fields" (`#field-hits`, `GET /api/fields/search`)

## 5.2 Add (`/upload`) and Admin

- `/upload?src=file|link|folder`: upload a file (in the template itself), from a link (`static/add_link.js`) and from a network folder (`static/add_folder.js`); styles in `add.css`. `/?tab=downloader` and `/admin#inbox` redirect
- **Queue** is its own screen (`/queue`, same template as Admin; `/admin#queue` redirects). Menu: "Admin" only for administrators; "Queue" and "Creative area" according to `access` from `/api/auth/me` (an editor without the Creative area sees "Recipes" in the main menu)
- Admin in three groups (`.adm-nav`): Archive (Collections, Tags, Fields); AI (Models, Metrics, Skills); System (Users, API Keys, Settings)
- Custom fields: `static/fields.js` + `fields.css` (`VFFields.video`, `.manager`, `.showHits`). An AI suggestion is never saved without the person saving it

---

## 6. Video detail page (`/video`)

### URL parameters
- `path` (required): video path encoded with `encodeURIComponent`
- `t` (optional): timestamp in seconds to seek to

### Layout (`web/static/video.css`)
Two columns when the content is 900 px or wider (container query: the menu and an open assistant count):
on the left the player, timeline, name/short info, **Manage** and job progress; on the right the panel with
Transcript, Scenes, Details, Cuts and Comments tabs ("Widen panel" button). Below that it becomes one scrolling column.

### Behavior
- Player captions: `<track kind="captions">` from `/api/subtitle?...&format=vtt`, in the chosen language; on/off in `localStorage["vf-captions"]`
- Speech lines and scenes are buttons (`.sub-row`); the current line gets `aria-current` and the panel follows, without pulling away from someone with mouse or focus on it
- Timeline: `role="slider"`; ← → 5 s, Page Up/Down next/previous line, Home/End
- Details: `GET /api/video/tech` (all tracks) + versions with `/api/metadata` on demand
- Manage (`<dialog>`): SRT, TXT, scenes, video versions, collection, thumbnail, tags and delete
- With more than one language, opens in the video's original language
- Comments (`static/comments.js`, `/api/video/comments`): listed in video order (general ones at the end), one level of replies, resolve, "Create cut from here"; markers on the fourth track of the timeline (open ones only); starting to type pauses the video; Ctrl+Enter sends; focus returns to the button used
- Review: `<select>` in the title (`PUT /api/video/review`), with color **and** text; in the Library it becomes a filter and a badge
- Scene download → `GET /api/scenes/txt?video_path=...`
- Back button: `history.back()` if `document.referrer` has the same origin, otherwise `/`

---

## 7. APIs consumed by the frontend

| Method | Route | Used in |
|--------|------|----------|
| `GET` | `/api/config` | Every page: logo, title, theme |
| `GET/POST/PATCH/DELETE` | `/api/video/comments[/<id>]`, `PUT /api/video/review` | Video page: comments and review status |
| `GET` | `/api/stats` | Header: subtitle/scene counts |
| `GET` | `/api/system` | "System data" dialog (folders, videos, subtitles, scenes, last indexing, disk space) |
| `GET` | `/api/search/all` | Search all tab (speech + scenes, `mode`) |
| `GET` | `/api/languages` | `<select id=content-lang-select>` (content language in the search tabs; `localStorage["vf-content-lang"]`, default = UI language if present in the archive) |
| `GET` | `/api/folders` | Values for the collection filter (Subtitles/Scenes) |
| `GET/POST/PATCH/DELETE` | `/api/collections[/<id>]` | Collection names (`web/static/collections.js`: label, pick list and registry in Admin > Collections) |
| `GET` | `/api/search?q=&folder=&limit=` | Subtitles tab |
| `GET` | `/api/search/scenes?q=&folder=&limit=` | Scenes tab |
| `GET` | `/api/library` | Videos tab (Library): filters, sorting, pages and counts |
| `GET` | `/api/videos` | Video count; Ask, Recipes and Creative area |
| `GET` | `/api/ai/models` | Assistant: model selector (Local/Remote) |
| `POST` | `/api/ask` | Assistant: always `agent:true`, with the `video_path` of the open video; SSE (`meta`/`tool`/`token`/`done`/`error`), `[n]` citations and a link to the filtered Library (`sources` with `type:"library"`; for "which" questions, `videos: [{name,path}]` with the full list) |
| `GET` | `/api/ai/conversations/<id>/stream` | Assistant: reattaches the answer in progress after changing screens (the conversation carries `running`) |
| `GET/DELETE` | `/api/ai/conversations[/<id>]` | Assistant: per-user conversation list |
| `GET/PATCH` | `/api/me/prefs` (`assistant`) | Profile: turns the bubble on/off |
| `POST` | `/api/edits/plan`, `/api/edits/<id>/approve` | Recipes → "Apply to a video": shows the proposed plan, only queues on approval; "My edits" (`GET /api/edits`, refreshes itself while a job is active) with Watch/Download (`/api/edits/<id>/download`) |
| `GET/POST/PATCH/DELETE` | `/api/recipes[/<id>]` | Recipes tab (key `6`): list (mine + shared), editor with 7 fields, versions (`/versions`, `/restore/<v>`), copy (`/duplicate`), share (`/shares`, `/people`), Markdown (`?format=md`) |
| `GET/POST/DELETE` | `/api/downloads[/<id>]`, `/<id>/cancel`, `/<id>/retry` | Downloader tab (key `7`): links, quality, folder; the "My downloads" list refreshes itself (2 s) while an item is active. Last options in `localStorage["vf-dl-form"]` |
| `GET/POST/PATCH/DELETE` | `/api/conversion-profiles[/<id>]`, `/<id>/duplicate` | `web/static/conversion.js`: `VFConv.picker(el, {rawSafe})` (Downloader, Upload, import; last choice in `localStorage["vf-conv"]`) and `VFConv.manager(el)` (`/profile#conversion`) |
| `GET/PUT/DELETE` | `/api/downloads/cookies` | `/admin` > Global settings: uploads/removes `cookies.txt` (the API returns only the domains) |
| `GET` | `/api/transcript?video_path=` | Subtitle modal (index), Subtitle tab (video.html) |
| `GET` | `/api/scenes?video_path=` | Scenes tab (video.html) |
| `GET` | `/api/subtitle?video_path=` | SRT download; `&format=vtt` is the player captions |
| `GET` | `/api/transcript/txt?video_path=` | TXT download |
| `GET` | `/api/scenes/txt?video_path=` | Scene description download |
| `GET` | `/api/video?path=&download=1` | Video download |
| `GET` | `/api/video?path=` | Streaming for `<video>` |
| `GET` | `/api/resolutions?video_path=` | Resolution variants on disk (download menu) |

---

## 8. State management (index.html)

All state lives in module-level variables in the `<script>`:

| Variable | Type | Description |
|----------|------|-----------|
| `activeTab` | string | Active tab (`inicio`/`geral`/`todos`/`videos`/`audios`/`imagens`/`assistente`/`receitas`/`criar`; default `inicio`) |
| `searchMode` | string | `hybrid`/`keyword`/`semantic`, `<select id=mode-select>`, persisted in `localStorage["vf-search-mode"]` |
| `searchType` | string | What to search (speech and scenes, or one of them), `<select id=type-select>` |
| `folderByTab` | object | Collection chosen per tab (the Library keeps its own filters in the URL) |
| `foldersCaptions` | array | Folders from `/api/folders` |
| `allVideos` | array | Cache of all videos |
| `contentLang` | string | Content language of the search, `localStorage["vf-content-lang"]` |
| `statsData` | object | `{ captions, scenes, videos, folders }` (counters) |
| `lastResults` | array | Last rendered results (referenced by `data-idx` in play/copy) |

---

## 9. Extension rules

- **New theme**: add `[data-theme="name"] { --color-bg/surface/text/accent/accent-2 }`
  (only 5 roles; the ramps come from the formula) + include it in `THEMES` in
  `web/static/shell.js` and the `theme.<id>` name in all three languages of `i18n.js`.
- **New text**: goes into `pt`, `en` and `es`; with its own markup use `data-i18n-html`
- **New language**: add an entry to `TRANSLATIONS` and to `LANGS` in
  `web/static/i18n.js` (translating all existing keys). Nothing else to change.
- **New UI string**: add the key to `TRANSLATIONS` (`pt`, `en` **and** `es`) and use
  `t("key")` (JS) or `data-i18n="key"` (static HTML).
- **New icon**: add an entry to `ICONS` and use `icon("name")`.
- **New config.json field**: read it in `fetch("/api/config").then(...)` and apply it. Keep it backward compatible (optional fields).
- **New tab in index.html**: add the item in `static/shell.js` (`tab(id, key)`), handle it in `setTab()`/`render()`, and add a `TAB_DEFS`.
- **New action button**: use the `.btn` class. Add `data-action="..."` and handle it in the `#content` delegation listener.
- **New video fields in the Library**: add them to `/api/library` (`shared/library.py`) and render them in `web/static/library.js`.

## Assistant (`web/static/assistant.js` + `assistant.css`)

A single component (`.vfa`), moved between the drawer (bubble on every screen) and the Ask tab (`VFAssistant.page(el)` /
`leavePage()`). A new screen must include both files after `i18n.js`. State in `localStorage["vf-assistant"]`
(open conversation, open drawer) and the draft in `sessionStorage`. Minimizing (`–`, Esc) keeps the conversation; closing
(`×`) starts another. Ctrl+J opens and closes. Above 1100px the drawer sits beside the content (`body.vfa-docked`); below
600px it takes the whole screen. It does not open together with the jobs panel. Waiting is one line with the words from
`asst.words`; a screen reader hears only "is thinking" and the finished answer.
