---
name: run-local
description: Starts VidFind locally with Docker Compose (meilisearch + web) and confirms it is up at http://localhost:8080. Use when the user asks to run, start, restart or view the local project, or after changing templates/config/app.py.
---

# Run VidFind locally

Goal: make the app reachable at **http://localhost:8080**, reusing the already
populated Meilisearch index (`ad-search_*` volumes). The stack is defined in `docker-compose.yml`.

## Prerequisites (check, do not recreate)

1. **`.env` exists** at the project root (gitignored). It holds `VIDEOS_PATH`,
   `MEILI_MASTER_KEY`, `COMPOSE_PROJECT_NAME=ad-search`, etc.
   - If it does not exist: tell the user and stop. Do not invent values or expose
     `MEILI_MASTER_KEY` in any output (always mask it).
2. **Docker** available (`docker compose version`).

## Steps

1. **Start the services** (from the project directory):
   ```bash
   docker compose up -d meilisearch web
   ```
   - **Add `--build`** when `web/app.py`, `web/config.json`, `web/static/**`
     or `web/templates/**` changed: the Dockerfile **copies** the files at build time, so
     without `--build` the container serves old code:
     ```bash
     docker compose up -d --build meilisearch web
     ```
   - Do not start `indexer`, `whisper-worker` or `ollama` just to look at the screen.

2. **Wait until it is healthy** (curl with built-in retry; no `sleep`, which the harness
   blocks in the foreground):
   ```bash
   curl -s --retry 15 --retry-delay 1 --retry-connrefused --retry-all-errors \
     -o /dev/null -w "web HTTP %{http_code}\n" http://localhost:8080/
   ```

3. **Confirm** state and index:
   ```bash
   docker compose ps
   curl -s http://localhost:8080/api/stats
   ```

4. **Report** to the user: URL (`http://localhost:8080`), running containers and the
   index counts (subtitles/scenes/videos). Remind them to press **F5** if the tab was
   already open before the rebuild.

## Visual check (optional)

For a screenshot of the result, use Playwright from the scratchpad
(`node_modules/playwright` + browsers in `~/.cache/ms-playwright`). If
`node_modules` is gone, `npm install playwright` in the scratchpad reinstalls it
(browsers are already cached). Navigate headless to `http://localhost:8080` and capture.

## Quick diagnosis

- **web is down / HTTP 000**: run `docker compose up -d web` again; check
  `docker compose logs --tail=50 web`.
- **`meilisearch` restarting** (low uptime): check `docker compose logs
  meilisearch`; it may be OOM. Confirm `restart:` in the compose file.
- **Change does not show up**: `--build` was missing (the Dockerfile copies at build time).
