# Web GUI

![Home](assets/gui/home.png)

Django web interface to search and download from the browser.

## Quick Start

```bash
pip install -r GUI/requirements.txt
python GUI/manage.py migrate
python GUI/manage.py runserver 0.0.0.0:8000
```

Open `http://<host>:8000`. Without a login (`VIBRAVID_USERNAME`/`VIBRAVID_PASSWORD`) and without `ALLOWED_HOSTS`, the GUI only answers on IP addresses and local names (`localhost`, `nas`, `nas.local`, `*.lan`, `*.home.arpa`, `*.internal`): a page on another site cannot reach it through DNS rebinding. To open it on a domain name, add the name to `ALLOWED_HOSTS` or turn the login on. For Docker/NAS use the [Docker](docker.md) and [NAS](nas.md) guides instead of the dev server.

## Features

### Search & download

- **Home** (`/`): pick a site and search.
- **Results** (`/search/`): download, add to the watchlist with the bookmark on the poster, or open the series-detail view (seasons/episodes). **Change scope** goes back to the search with the same text.
- **Anime** (AnimeUnity, AnimeWorld): the seasons and parts of one show are one result, with its seasons numbered like TMDB and **Download all**; on AnimeWorld the dub `(ITA)` is a result of its own. Films and specials stay separate results. New seasons published later show up in the same result and in its watchlist entry. See [Anime folders](configuration.md#anime-folders-animeunity-animeworld).
- **Start download** (`/download/`): queues the movie or episodes. Track selection follows the `config.toml` filters, like the CLI. Tick **Choose tracks manually** (overrides the Quality picker) to pick the video, audio and subtitle tracks before the download starts: in the window that **Download** opens for a movie, or next to Quality on a series page. The tracks your configuration would take are already ticked. For several episodes the list comes from the first one and the others get the same choice; a subtitle an episode lacks is left out.
- **Tracks chosen on the Downloads page**: only StreamingCommunity lists its tracks in advance. With the other providers, when the list cannot be read, or when an episode lacks the chosen video or audio, the download pauses and asks in the **Choose tracks** panel on the Downloads page: select tracks (at least one), press **Download selected tracks**, or **Stop** to cancel. A download waiting for your choice doesn't use a concurrent-download slot. GUI only: not available for watchlist auto-downloads.
- `hidden_services` in `config.toml` (or `VIBRAVID_HIDDEN_SITES`, comma-separated, for Docker) switches services off in the CLI, TUI and GUI alike ([details](configuration.md#default)). `VIBRAVID_DISABLED_SITES` is still read as an alias.

![Search results](assets/gui/results.png)

![Series detail — seasons & episodes](assets/gui/series_detail.png)

### Downloads dashboard

`/downloads/`: live queue and history (polled from `api/get-downloads/`). The **Now** and **Queued** sections appear only while they have something to show. Some providers may show 0% progress while downloading.

| Action | Endpoint |
|--------|----------|
| Stop a running download | `api/kill-download/` |
| Remove one queued download | `api/remove-queued-download/` |
| Clear all queued (active keep running) | `api/clear-queued-downloads/` |
| Stop and clear the queue | `api/kill-and-clear-queue/` |
| Clear history (completed/failed) | `api/clear-history/` |
| Retry a failed GUI download once, with the same request (site, item, season, episodes, folder, quality, audio) | `api/retry-download/` |

### Watchlist & auto-download

`/watchlist/` tracks series and movies and downloads new content automatically.

- **Add** from search results; **remove** items or **clear** the list. Metadata (seasons, poster, TMDB id) loads in the background.
- **Update all**: re-check everything now.
- **Automatic downloads** per item (`watchlist/auto/<id>`): turning it on shows the seasons and quality to follow, and every change is saved at once. For a series, enable it on a season to download newly published episodes.
- **Run now** (`watchlist/auto-run/`): check immediately.
- **Polling interval** (`watchlist/auto-interval/`): 15 min, 30 min, 1 h, 2 h, 4 h (default, 14400 s), 6 h, 12 h or 24 h. Saved as `DEFAULT.watchlist_interval_seconds` in `Conf/config.toml`; it overrides the `WATCHLIST_AUTO_INTERVAL_SECONDS` environment variable, which only sets the initial default.
- **Preferred quality** (up to 1080p, or the `max_quality` set in `config.toml`) per item: an episode counts as done only when a local file of that quality exists, and the watchlist waits until the provider confirms it. Quality discovery works for StreamingCommunity only; other providers use the configured quality.

![Watchlist](assets/gui/watchlist.png)

### Settings

`/settings/` edits `Conf/config.toml` and `Conf/login.toml` in tabs, validates before saving and writes a `.backup` next to the original.

- `ARR.max_concurrent_downloads` applies live; most other settings need a **reload** (`api/reload-config/`) or a restart.
- **Custom CLI options** sets a service's `args` ([details](configuration.md#default-options-for-a-service-args)); removing them leaves `args = ""` in `login.toml`.

![Settings overview](assets/gui/settings.png)

### Bot / remote-control API

`api/bot/*` is a JSON API for bots and scripts (used by the [Telegram bot](telegram.md)):

| Endpoint | Purpose |
|----------|---------|
| `POST api/bot/search/` | `{"query": "...", "site": "__all__" \| "__cat__:<cat>" \| "<site>"}` -> results |
| `POST api/bot/seasons/` | Seasons/episodes of a result |
| `POST api/bot/download/` | Start a download |
| `POST api/bot/sites/` | Available sites/categories |
| `POST api/bot/status/` | Progress of a download |
| `POST api/bot/cancel/` | Stop a download |
| `POST api/bot/logs/` | Recent log lines |

Set `VIBRAVID_BOT_SECRET` to require a matching `X-VibraVid-Token` header. Without it these endpoints are open when the GUI login is off, and need a logged-in session when it is on.

### Language

The GUI is available in English and Italian. The selector at the bottom of the sidebar (under **More** on phones) picks the language for that browser; `gui_language` in `config.toml` (`auto`, `en`, `it`) sets the default, and `auto` follows the browser's language.

Translations live in `GUI/searchapp/i18n/<code>.json`: a flat object that maps the English text to its translation, with `{name}` capturing variable parts (`"{n} seasons": "{n} stagioni"`). A missing entry simply stays in English, so a new language is one file and no code; the selector lists it automatically. Provider content (titles, captions) and log lines are never translated.

### Login

By default the GUI has no login. Set `VIBRAVID_USERNAME` and `VIBRAVID_PASSWORD` to require one on every page (5 failed attempts per address lock the login for 5 minutes). After a wrong password the username stays filled in and the password field gets the focus. Webhooks, the Telegram bot (`VIBRAVID_BOT_SECRET`) and the remote API keep their own tokens; with the login on, a webhook without its `webhook_secret` and a bot without `VIBRAVID_BOT_SECRET` are refused. See [Securing the GUI](docker.md#securing-the-gui).

### Provider status and domain changes

Settings -> *Overview* -> **Providers** checks every site with a URL and marks it Online, Error, Unreachable or **Domain changed**. A site whose address now redirects to another domain shows the new link and a **Use the new link** button. Nothing is replaced until you press it. The choice is saved in `Conf/domain_overrides.json` and applies to the CLI, TUI and GUI. It stays until the published domain list (`domains.json`) moves to a different address, which then takes over again.

### Custom service upload

!!! warning "Disabled by default"
    Installing provider code runs it on the server, so the upload, **Refresh external import** and editing `[HOOKS]`/`imp_service` need `VIBRAVID_ALLOW_SERVICE_UPLOAD=1`.

Settings -> *Providers* -> **Add a provider** installs a site module ZIP (`api/upload-service/`) into `VibraVid/services/<name>` and reloads the registry (`api/registry-status/`). It only appears in the GUI dropdown if it ships `GUI/searchapp/api/<service_name>.py`. **Uploaded providers** lists your uploads, each with a **Remove** button (click twice to confirm); built-in services and `imp_service` sources can't be removed. With Docker, uploads live in the container's writable layer and are lost when it is recreated: re-upload or use an `imp_service` source.

### Updates

A banner appears when a newer release exists (`api/version/check/`, cached 1 h); `api/version/update/` applies it ([Docker one-click](docker.md)). `api/binaries/update/` is the GUI counterpart of `--binary-update`. **Extensions › Binaries** lists FFmpeg, FFprobe, MKVToolNix, Velora and the optional tools with their path and version (`api/dependencies/`, never downloads anything); a missing required one also shows a warning at the top of Settings. Each missing tool has an **Install** button and **Install missing tools** fetches them all, whatever the `installation` level (`api/dependencies/install/`). MKVToolNix has no prebuilt download for Linux and macOS, nor FFmpeg for macOS: there the page shows the package manager command. The Docker image already ships both. `api/imp-service/refresh/` (the **Refresh external import** button) pulls the newest commit of the `imp_service` repositories and reloads the services. `auto_check_update = false` hides the banner.

### ARR stack page

`/arr-stack/`: the ARR processing queue, one of the three tabs of the Library section with the library itself and **Missing from library** (filter by status/source/sync) and sync trigger (`api/arr/trigger-sync/`). A failed row shows why it failed and has a **Retry** button (`api/arr/queue/<id>/retry/`). Setup: [ARR Integration](arr.md).

![ARR queue](assets/gui/arr_stack.png)

## Layout, look and motion

On screens 1024 px and wider the sections sit in a sidebar on the left: Search, Download (with a live counter of running downloads), Watchlist and Library at the top, Settings and Logs at the bottom next to the language selector, Donate and the version. On tablets and phones the same four main sections move to a tab bar at the bottom of the screen; **More** opens a panel with Settings, Logs, language and logout (Escape or a tap outside closes it). Settings tabs have their own address (`/settings/#arr`, `#plug`…), so a tab can be bookmarked or linked.

The style is called "Signal": near-black surfaces, light text, a single orange accent for the main action on each screen and status colours that always come with a text label. Text uses the bundled Inter, and counters and timecodes a monospace font. Buttons and other touch targets are at least 44 px tall on touch screens, every control works with the keyboard and shows a visible focus ring, and no action is hidden behind hover.

All colours, radii, spacing and motion timings are CSS variables on `.cn` in `GUI/searchapp/static/searchapp/cinema.css` (`--cn-hot` accent, `--cn-focus` focus ring, `--cn-ease-out`, `--cn-t`…), documented in `design-system/MASTER.md`. New pages and components should use these tokens instead of fixed colours.

Motion is limited to things that carry meaning: pages cross-fade between sections (View Transitions, Chromium-based browsers), lists and poster grids enter with a short stagger, the More panel and dialogs slide up from the bottom on phones, and running downloads show a moving progress sheen and a small equaliser. With *Reduce motion* enabled in the operating system all of it is switched off.

### End-to-end tests

`Test/e2e` drives the real GUI in Chromium with Playwright, once at desktop size (1440×900) and once as a phone (390×844, touch). Providers, TMDB and the download tracker are replaced with fakes, so the tests never touch the network. Run them with:

```bash
pip install playwright
python -m playwright install chromium
python -m pytest Test/e2e -q
```

Without Playwright installed the folder is skipped.

## CSRF & reverse proxy

Behind a reverse proxy or outside the LAN, Django may reject requests on CSRF checks. Set as needed:

| Variable | Use |
|----------|-----|
| `CSRF_TRUSTED_ORIGINS="http://127.0.0.1:8000 https://yourdomain.com"` | Domains/ports that differ from Django's expected origin |
| `SECURE_PROXY_SSL_HEADER_ENABLED=true` | Proxy terminates TLS: trust the forwarded scheme |
| `TRUST_X_FORWARDED_FOR=true` | Count failed logins per visitor instead of per proxy, so one person's mistakes don't lock everyone out. Only when the proxy sets or appends `X-Forwarded-For` and is the only way to reach the GUI |

Apache must also send `RequestHeader set X-Forwarded-Proto "https"`.

Recommended for proxy deployments:

```
ALLOWED_HOSTS="yourdomain.com"
USE_X_FORWARDED_HOST=true
CSRF_COOKIE_SECURE=true
SESSION_COOKIE_SECURE=true
```
