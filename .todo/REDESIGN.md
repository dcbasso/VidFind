# VidFind redesign: stage plan

Status: **approved on 2026-12-25**. Branch of the new interface: `redesign-dec-2026`.
Reference prototype (private, fictitious data): https://claude.ai/artifact/Wourop49bVbSvE4fFvwj4B

**Accepted on 2026-12-27**: the new interface goes to `main` and the second interface (port 8090) ceases to exist.
The sections below remain as a record.

## Rules for every stage

- Vanilla JS/CSS, no framework or build. No hardcoded color or text; new text in pt, en and es.
- One branch (`redesign-dec-2026-01`, `-02`, …) and one PR per stage, always into `redesign-dec-2026`, tested on the VM (`llms-env`) before merging. `main` only changes at acceptance.
- Database: additive changes only (new tables and columns). Copy of `vidfind.db` before the deploy.
- Every stage ships with on-screen explanation and with `docs/INSTALL.md`, `scripts/install.sh`, `FRONTEND.md` and OpenAPI updated when affected.
- Screen checked at 1440 px and 390 px, in the four themes, and against the "Accessibility" criteria.

## Two interfaces until acceptance

| | Address | Code |
|---|---|---|
| Current | http://192.168.3.147:8080 | `main` |
| New | http://192.168.3.147:8090 | branch `redesign-dec-2026` |

- The new one is a second web container (`web-next`, in `docker-compose.next.yml`), built from a second folder of the repository on the VM. Only web is duplicated.
- Database, videos, subtitles, search, queue and GPU are the same. Whatever is uploaded, edited or **deleted on 8090 also applies to 8080**.
- Same `SECRET_KEY`: one login works for both. Theme and language are kept separately per port.
- Everything goes to `redesign-dec-2026`, including indexer and data. There is a single indexer on the VM, built from this branch; what it changes must work with the current interface.
- The task that fills in the technical data also picks up what is uploaded through 8080 and cleans leftovers of deleted videos.
- If `main` gets fixes, they are brought into `redesign-dec-2026`.

### Acceptance and switch

1. Checklist with everything the current interface does, ticked in the new one.
2. You use 8090 and say it is accepted.
3. Tag `main`, merge `redesign-dec-2026` into `main`, 8080 becomes the new one and `web-next` is removed.
4. If something fails, 8080 goes back through the tag; the database only gained tables and columns, so the old version keeps reading it.

**Pending your testing (noted on 2026-12-26):** stages 5 (assistant), 6 (comments and review) and 7 (Home and single search) have not yet gone through a full test by you. Do it before acceptance.

## Languages

Nothing that exists today is removed.

| What | Where it lives in the new interface | Stage |
|---|---|---|
| Interface language (pt, en, es), remembered in the browser | selector in the top bar and on login, on every page | 2 |
| Language of each audio track and embedded subtitle | technical data (when the file reports it) and filter | 1 and 3 |
| Filter by content language | Library and search | 3 and 7 |
| Change the language of the video's subtitles and scenes | video page | 4 |
| Primary language and additional translations | Add (upload, link and network folder) | 8 |

The assistant answers in the language the question is asked in.

## Accessibility

Target: WCAG 2.1 AA, checked at every stage (not at the end).

### Current state (measured on 2026-12-25: axe-core, partial keyboard and code)

| Problem | Where | Criterion | Severity | Stage |
|---|---|---|---|---|
| Video with no captions in the player, although the SRT exists | current and prototype | 1.2.2 | critical | 4 |
| Speech line (seeks the video) only works with a click | current, video | 2.1.1 | critical | 4 |
| File drop area only works with a click (check if there is another button) | current, upload | 2.1.1 | high | 8 |
| Timeline tracks only work with a click | prototype | 2.1.1 | high | 4 |
| Unlabeled fields: language filter, queue filter, profile email | current | 4.1.2 | high | 2 |
| Unlabeled file field | prototype, Add | 4.1.2 | high | 8 |
| Low-contrast text: slogan (3.8:1); status in the Light theme (3.5:1); minimum 4.5:1 | current / prototype | 1.4.3 | medium | 2 |
| Footer link distinguished only by color | current | 1.4.1 | medium | 2 |
| Field focus is only a border color change | current | 2.4.7 | medium | 2 |
| Pages with no `h1` title; several with no `main` region | current | 1.3.1 | medium | 2 |
| Spoken name of the profile link does not match the visible text | prototype | 2.5.3 | medium | 2 |
| Animations do not respect "reduce motion" | current | good practice | low | 2 |
| Many controls under 24 px (91 of 111 in Admin) | current | good practice (WCAG 2.2) | low | 2 and 8 |
| Admin scrolls sideways on a 320 px screen | current | 1.4.10 | low | 8 |

### Rules for every new screen

- Everything works with the keyboard alone, with visible focus (outline) and a logical order.
- A clickable element is a `button` or `a`, not a `div`.
- Panels (AI, Tasks) and dialogs: focus moves in on open, Esc closes, focus returns to the button.
- Single-letter shortcuts do not fire inside fields and can be turned off (2.1.4).
- Status and colors are always accompanied by text or an icon.
- The assistant's answer and progress are announced by the screen reader.
- Player: captions can be turned on, in the chosen language.

### Done when (each stage)

1. axe-core with no failures on the stage's screens, in the four themes.
2. Main path completed with the keyboard only.
3. No sideways scrolling at 320 px.

Before acceptance: one run with a screen reader (Orca or NVDA). **Not done yet.**

## Stages

### 1. Technical data (no visual change)

Base for filters, table and assistant.

- `shared/media.py`: read container, video, **all** audio tracks and embedded subtitles. Today `probe_video` returns only the first video and first audio. The current format keeps being returned for those already using it.
- Save to the database: filterable fields (resolution, codec, fps, bit rate, number of tracks), one row per audio track and the raw ffprobe JSON.
- Fill it on upload, inbox, download and when promoting a cut.
- Background task to read the existing archive, visible in Tasks, resumable. Does not change files.
- `GET /api/video/tech?video_path=`; deleting a video deletes its technical data.
- **Done when:** a file with 2 audio tracks shows both in the API, and the whole VM archive has technical data or a recorded error.

### 2. Visual base

- Creates the `redesign-dec-2026` branch and brings up the new interface on port 8090.
- Side menu, top bar and text logo, the same on every page (today there are three headers).
- Graphite (default), Lake, Plum and Light themes. Whoever uses an old theme moves to the closest one.
- Buttons, fields, tabs and tables standardized in `theme.css`.
- Current pages start using the base without changing inside.

### 3. Library

- Grid with preview on hover and technical table.
- Filters by collection, tag, resolution (4K, FHD, HD, vertical), audio, codec and status.
- Server-side filtering, with pagination.

### 4. Video page

Done on branch `redesign-dec-2026-05`.

- Player, timeline (speech, scenes, cuts) and side panel.
- **Details** with the complete technical data and the wide-screen view.
- "Manage" gathers download, move, thumbnail, tags and delete.
- Keep what already exists: live progress, languages, resolutions, skills.

### 5. Assistant on any screen

Done before stage 4, on request (branch `redesign-dec-2026-04`): a bubble that can be turned off in Profile, a
conversation that follows navigation, the agent always on with the technical data and a compact wait with trade words.


- Side panel (**AI** button and Ctrl+J) and full page, with the same content.
- Conversations: create, rename, delete, grouped by date. Reuses `ai_conversations`.
- **Read-only** tool in the agent (`shared/agent.py`) to query the technical data: counts and lists come from the database, not from text.
- Knows which video is open.
- **Done when:** "which videos have 2 audio tracks?" returns the same result as the Library filter.

### 6. Comments and review status

Done on branch `redesign-dec-2026-06`: comments at an instant, replies and resolve; markers on the timeline;
"create cut from here"; status on the video, filter and badge in the Library and in the assistant.

- Comment with the video instant, replies and resolve; markers on the timeline; "create cut from here".
- Status: in review, needs changes, approved.
- Logged-in users only. A link for outsiders is left for later.

### 7. Home and single search

Done on branch `redesign-dec-2026-07`: Home, search in the top bar on every screen, results grouped by video;
Subtitles and Scenes became the "Where to search" filter.

- Home: to review, open comments, recently added.
- One search at the top for speech and scenes, with results grouped by video.

### 8. Other screens

Done on branch `redesign-dec-2026-08`, together with 9: Add (file, link and network folder), menu with Assistant
and Create (Recipes inside), Admin in Queue, Archive, AI and System, profile in two columns.

- **Add**: upload, link and network folder together.
- Create (videos, images, elements, recipes), Admin in four groups, profile and login.
- Ask becomes the Assistant; old addresses redirect.

### 9. Custom fields

Done on branch `redesign-dec-2026-08`. There is no ready-made list: the admin creates whatever fields they want in Admin > Fields.

- Fields defined by the admin per collection, searchable.
- AI fill suggestion, always reviewed by a person.

### 10. Theme review

Before acceptance, with the screens ready and in use.

On branch `redesign-dec-2026-10`: the current four stay; Studio, High contrast, Sepia, Paper and Automatic are added.
On-screen names (MDM): Core, Data Hub, Lineage, Staging, Baseline, Validation (high contrast), Legacy and Dictionary.
Your approval is pending.

- Review Graphite, Lake, Plum and Light on every screen: colors, contrast, highlight, states (focus, error, selection).
- Decide the default theme, whether any is removed, added or changed, and whether to follow the system's light/dark.
- Bring to the same standard whatever still has its own style in the old screens (buttons, uppercase labels, tables).
- **Done when:** you approve the themes on 8090 and axe-core reports no failures in any of them.

## Open decisions

If nothing is said, the "Proposal" column applies.

| Question | Proposal |
|---|---|
| Video with several audio tracks: which one to transcribe? | keep as today (ffmpeg picks one); choosing the track is left for later |
| Side or top menu? | side |
| Who changes the review status? | admin and editor |
| List of custom fields | define before stage 9 |

## Fine-tuning after the stages (branch redesign-dec-2026-11)

- [x] Menu: Queue separate from Admin; Admin only for administrators
- [x] Admin chooses whether editors see the queue (default: they do)
- [x] Creative area allowed or blocked per user
- [ ] User testing
