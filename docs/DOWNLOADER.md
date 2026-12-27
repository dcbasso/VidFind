# Downloader

Downloads videos from YouTube, Instagram, TikTok, X, Facebook and the other
[sites supported by yt-dlp](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md)
straight into the archive. It lives in the **Downloader** tab of the left menu (key `7`).

```bash
docker compose up -d --build downloader web
```

## How it works

1. `web` validates the links and writes them to the `downloads` table.
2. The `downloader` service downloads one at a time with yt-dlp into `VIDEOS_PATH/.downloads/<id>/`.
3. The finished file goes to `RAW/<folder>` (default `Downloads`), enters the catalog and gets a regular job:
   conversions, subtitles and scenes. The download does not wait for the indexing queue.

On screen, the user chooses the quality of the original (RAW), the [conversion profiles](CONVERSION.md) and the indexing
options (language, translations, subtitles, scenes). The list follows each link until **Ready to search**.

One link downloads one video. Check "Playlist or carousel" to download them all (up to 25).

## Sites that require login

Vimeo requires login, and Instagram and YouTube do for some videos. An administrator can upload a `cookies.txt`
(Netscape format, exported from the browser) in **Admin > Global settings**.

- Cookies give access to the account: use a secondary one.
- They apply to the downloads of **all** users, who can download whatever that account can see.
- They are stored in `/data/downloader-cookies.txt` (permission 0600), and the API only shows the domains.
- If the login error comes back, the cookies have expired: export them again.

## Settings (`.env`)

| Variable | Default | Purpose |
|---|---|---|
| `YTDLP_AUTO_UPDATE` | `true` | Updates yt-dlp from PyPI at startup and every 24 h. With `false`, the image version is used |
| `DOWNLOAD_MAX_FILESIZE` | `10G` | Maximum size per file |

## Security and limits

- The service has its own network: it cannot reach Meilisearch, Ollama or Whisper over the Docker network. Domains that
  point to the local network are refused. This does not cover a redirect made by the site itself: the ports the server
  publishes on the network (7700, 9000, 11434) are still reachable by IP. If they are not used from outside, block them
  in the firewall.
- Only `http(s)` to public domains is accepted, and only sites known to yt-dlp (the generic extractor is off).
- Live streams and DRM content are not downloaded. Each download has a 3 h limit.
- 2 GB of free disk space are required to start.
- Download only content that is yours or that you have permission to use, and respect each site's terms.

## Common problems

| Symptom | What to do |
|---|---|
| Stays "Queued" | The service is not running: `docker compose logs downloader` |
| "The site requires login" | Upload or renew `cookies.txt` |
| A site stopped working | `docker compose restart downloader` updates yt-dlp |
