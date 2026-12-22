# F.R.E.J.A. — personal AI assistant

Freja is a self-hosted personal assistant with a browser HUD. It talks and listens, sees
through your webcam or a shared screen, remembers things about you, and can act on your
behalf through tools: Google Calendar, a Playwright browser agent, Windows automation
(UI Automation), pfSense firewall management & monitoring, Familjeliv, RoburformaAI,
Telegram, project workspaces and coding helpers.

It runs as **one local server**. `server.py` serves both the HUD and the FastAPI backend on
`http://localhost:8888`. The language model runs either on your own `llama.cpp` /
Ollama server, on Google Gemini, or on both with automatic failover.

> Freja's replies are in English by default. Swedish can be selected in **Settings** (the
> `freja_reply_language` setting). All code, logs and docs are in English.

---

## Contents

- [Quick start](#quick-start)
- [How it fits together](#how-it-fits-together)
- [Configuration](#configuration)
- [Language model providers](#language-model-providers)
- [Tools](#tools)
- [Security model](#security-model)
- [Development](#development)
- [Troubleshooting](#troubleshooting)

---

## Quick start

Requirements: **Python 3.10+** and **Git**.

### Windows

```bash
git clone https://github.com/anderssjoeberg75/Freja-AI-assistant.git
```

```bash
cd Freja-AI-assistant
```

```bash
python -m venv venv
```

```bash
venv\Scripts\python -m pip install -r requirements.txt
```

```bash
venv\Scripts\python -m playwright install chromium
```

Then double-click **`start-freja.bat`**. It starts `server.py` (unless Freja already answers
on the port) and opens the HUD in your browser. To start Freja at logon, run
`scripts/setup_autostart.ps1`.

### Linux

```bash
git clone https://github.com/anderssjoeberg75/Freja-AI-assistant.git && cd Freja-AI-assistant
```

```bash
python3 -m venv venv && . venv/bin/activate && pip install -r requirements.txt
```

```bash
playwright install --with-deps chromium
```

```bash
python server.py
```

Open `http://localhost:8888`.

### First run

1. Open **Settings** (gear icon) and pick an LLM provider. With the default (`ollama`),
   point `freja_ollama_base_url` at your `llama-server` / Ollama instance. For Gemini, add
   a Gemini API key.
2. The first start creates `keys.db` (SQLite) and `.freja_secret.key` (the encryption key
   for stored secrets). **Back up both together**: secrets in `keys.db` cannot be read
   without the key.
3. Remote clients (phone, another PC, Telegram) authenticate with the master access token
   shown in Settings, or with a user account (JWT).

### Updating

Use **Fetch latest code from GitHub** in the HUD (or ask Freja to "update yourself"), or run
`git pull` and restart. Only ever run **one** Freja instance: stop the old `server.py`
before starting a new one.

---

## How it fits together

```
Browser HUD (client/)  ──HTTP──▶  server.py :8888 ──▶ FastAPI backend (backend/)
   voice, camera, UI                                   ├─ routes/      REST API
                                                       ├─ services/    LLM, tools, integrations
                                                       ├─ middleware/  auth, IP allow-list
                                                       └─ keys.db      settings, history, encrypted keys
                                                              │
                              LLM server (llama.cpp / Ollama) ┴ or Google Gemini
```

| Path | What it is |
| --- | --- |
| `server.py` | Single entry point: serves the HUD and mounts the API. Waits for the port after a self-restart. |
| `client/` | Vanilla HTML/CSS/JS HUD: `app.js` (controller), `gemini.js` (chat + tool loop), `speech.js` (TTS/STT, barge-in), `markdown.js` (safe rendering), `js/face-auth.js`, `js/hand-control.js`, `js/ui-*.js`. |
| `backend/routes/` | API routes: auth, chat, LLM proxy (`gemini_proxy.py`), tools, settings, calendar, Telegram, learning, projects, web agent, optics, TTS proxies. |
| `backend/services/` | `llm_client.py` (provider choice + failover), `gemini_client.py`, `ollama_client.py`, `tool_registry/` (all tools), `pfsense_service.py`, `pfsense_monitor.py`, `unifi_service.py`, `unifi_monitor.py`, `desktop_service.py`, `web_agent_service.py`, `telegram_service.py`, `codex_service.py`, `codex_sandbox_runner.py`, `update_service.py`, ... |
| `backend/database.py`, `models.py`, `migrations/` | SQLite by default; SQLAlchemy models and Alembic migrations. `scripts/migrate_db.py` copies data to PostgreSQL. |
| `run_client.py` | Optional standalone HUD + `/api/` proxy (port 5000) for running the HUD on a different machine than the backend. |
| `tests/` | Pytest suite (some tests use Node to exercise client JS). |

---

## Configuration

Almost everything is configured in the HUD's **Settings** and stored in `keys.db`
(secrets are Fernet-encrypted and masked in the UI). Commonly used keys:

| Key | Purpose |
| --- | --- |
| `freja_llm_provider` | `ollama` (default), `auto`, `auto_gemini` or `gemini`. |
| `freja_ollama_base_url`, `freja_ollama_model`, `freja_ollama_num_ctx`, `freja_ollama_keep_alive` | Local LLM server settings. |
| `freja_gemini_apikey`, `freja_gemini_model` | Google Gemini (defaults to `gemini-3.5-flash-lite`). |
| `freja_pfsense_host`, `freja_pfsense_api_key`, `freja_pfsense_verify_ssl`, `freja_pfsense_safe_mode` | pfSense REST API v2 connection and safe-mode dry-run guard (`true` by default; no host or key is shipped). |
| `freja_unifi_host`, `freja_unifi_api_key`, `freja_unifi_username`, `freja_unifi_password`, `freja_unifi_site`, `freja_unifi_safe_mode` | UniFi Network Controller (`https://localhost:8443` default, Integration API `X-API-KEY` or Classic API login, safe-mode `true` by default). |
| `freja_reply_language` | `en` (default) or `sv`. |
| `freja_allowed_ips` | Comma-separated IPs allowed to call the API (loopback always allowed). |
| `freja_allowed_origins` | Extra browser origins trusted for CORS and OAuth redirects. |
| `freja_telegram_bot_token`, `freja_telegram_chat_id`, `freja_telegram_user_id` | Telegram bot. In a group chat the sender must match `freja_telegram_user_id`. |
| `freja_google_calendar_client_id` / `_client_secret` | Google Calendar OAuth (PKCE). |
| `freja_roburformaai_api_key` | RoburformaAI health/training data (no key is shipped). |
| `freja_familjeliv_mcp_url`, `freja_familjeliv_api_key` | Familjeliv family organiser: the server's MCP address (`https://<server>/mcp`) and an API key created there under Hushåll → Kopplingar (API). Nothing is shipped. |
| `freja_omniroute_api_key` | OmniRoute coding gateway (optional). |
| `freja_tool_<name>_allowed` | "Allow always" flags for individual tools. |

Environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `FREJA_PORT` | `8888` | Server port. |
| `FREJA_ALLOW_LOCALHOST_BYPASS` | off (`start-freja.bat` turns it on) | Lets a browser on the same machine use the API without logging in. Cross-site and DNS-rebinding requests never get the bypass. |
| `FREJA_DB_FILE` | `keys.db` | SQLite file. |
| `FREJA_ENCRYPTION_KEY` | read from `.freja_secret.key` | Encryption key for stored secrets. |
| `FREJA_TRUSTED_PROXIES` | — | Reverse proxies whose `X-Forwarded-For` is honoured. |
| `FREJA_ALLOW_REGISTRATION` | off | Allow self-service account registration. |
| `JWT_SECRET`, `JWT_EXPIRATION_MINUTES` | generated / 10080 (7 days) | JWT signing. |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | — | Alternative to the Settings keys. |
| `FREJA_CODEX_SANDBOX`, `FREJA_CODEX_DOCKER_IMAGE` | `auto`, `python:3.12-alpine` | Sandbox for AI-generated code (see below). |

---

## Language model providers

| `freja_llm_provider` | Behaviour |
| --- | --- |
| `ollama` (default) | Only the local server. No Google key needed. |
| `auto` | Local server first, Gemini as fallback. |
| `auto_gemini` | Gemini first, local server as fallback. |
| `gemini` | Only Gemini. |

The backend detects whether the local server speaks the Ollama API or the OpenAI-compatible
`llama-server` API and translates images and tool calls for it. Failover never re-runs a
turn whose tools have already executed, so a provider error cannot cause duplicate
side effects (posts, calendar events, commits).

**Performance tip:** `num_ctx` decides how much VRAM the model needs. If replies take tens
of seconds, the model is probably running on the CPU: check `curl -s
http://<llm-host>:11434/api/ps` (`size_vram` should equal `size`) and see
`scripts/diagnose-ollama.sh`.

---

## Tools

Freja calls tools through the backend tool registry. Every tool has a permission key; the
HUD asks before running a tool unless you chose **Allow always**. The backend is the
authority: a tool runs only when its permission is set on the server or the user approved
that exact call (one-time grants are bound to the approving user and consumed atomically).

| Area | Tools |
| --- | --- |
| Calendar | `manage_google_calendar` (list / create / edit / delete) |
| Web | `google_search`, `get_weather`, `run_web_agent` (Playwright browser agent with an SSRF guard), `learn_topic`, `get_learned_knowledge` |
| Desktop | `run_windows_command` / `run_linux_command`, `capture_screen`, `desktop_state`, `desktop_action`, `run_desktop_agent`, `run_powershell` / `run_shell`, `manage_files` (see [Desktop control](#desktop-control)) |
| Media | `take_selfie`, `send_video_message` |
| Health | `roburformaai_query`, `roburformaai_log_workout`, `roburformaai_log_body_metrics` |
| Family | `familjeliv_query` (calendar, shopping list, meal plan, notes, recipes, members), `familjeliv_update` (add/delete events, add/check off shopping items, set dinner, write notes). Not allowed by default: the HUD asks until you choose **Allow always**. A read-only Familjeliv key makes `familjeliv_update` fail with a clear error. |
| Network / Firewall | `pfsense_query` (`system_status`, `firewall_rules`, `aliases`, `dhcp_leases`, `analyze_logs`, `audit_rules`, `wireguard`, `nat_outbound`, `traffic_shaper`, `dns_overrides`, `api_capabilities`, `api_get`), `pfsense_manage` (`create_rule`, `update_rule`, `delete_rule`, `create_alias`, `update_alias`, `delete_alias`, `apply_changes`, `api_request`), `unifi_query` (`system_status`, `devices`, `clients`, `wlans`, `networks`, `alerts`, `api_get`), `unifi_manage` (`adopt_device`, `restart_device`, `upgrade_device`, `locate_device`, `block_client`, `unblock_client`, `reconnect_client`, `set_wlan_enabled`, `api_request`) (see [pfSense firewall & network](#pfsense-firewall--network)) |
| Projects & code | `manage_projects`, `read_project_file`, `antigravity_coding_help`, `codex_audit_codebase`, `codex_run_and_fix`, `codex_git_ops`, `execute_codex_code`, `system_update` |

`git push` and `run_windows_command`'s `run_cmd` action have their own permission and are
always confirmed separately.

### pfSense firewall & network

Freja integrates with [pfSense-pkg-RESTAPI](https://github.com/pfrest/pfSense-pkg-RESTAPI) v2:

- **`pfsense_query`**: Inspects system health, interfaces, firewall rules, aliases, DHCP leases, WireGuard tunnels/peers, outbound NAT, traffic logs (`analyze_logs`), rule security audits (`audit_rules`), and any `/api/v2/...` GET endpoint (`api_get`).
- **`pfsense_manage`**: Creates, updates and deletes firewall rules and aliases, applies pending changes, or executes any `/api/v2/...` mutation via `api_request`. Freja always presents findings or the planned change and asks for confirmation before executing with `confirm=true`. `api_request` can do anything the API key can (including running commands on the firewall), so every such call needs a fresh approval in the HUD; "Allow always" does not cover it, and it cannot run from Telegram. The same applies to `unifi_manage` `api_request`.
- **1-minute background monitor (`pfsense_monitor.py`)**: Polls firewall logs and rules every 60 seconds while `server.py` is running, deduplicates findings (port scans, high-rate block bursts, repeated probes against sensitive ports like SSH/RDP/SMB/WireGuard, and high-risk WAN rules), and pushes proactive alerts with suggested actions to the HUD via `/api/client/heartbeat`.
- **UniFi Network Controller (`unifi_service.py`, `unifi_monitor.py`)**: Supports both Integration API v1 (`X-API-KEY` on `/integration/v1/...`) and Classic REST API (`POST /api/login` on `/api/s/{site}/...`). `unifi_query` inspects devices, clients, WLANs, VLANs, and alarms; `unifi_manage` adopts/restarts/upgrades/locates devices, blocks/reconnects clients, toggles SSIDs, or runs any `api_request` (ask-first + `confirm=true`). A 1-minute background monitor (`unifi_monitor.py`) checks for offline devices, pending adoptions, firmware updates, high CPU/RAM load, and unarchived alarms, pushing proactive alerts with suggested fixes to the HUD.

### Desktop control

Freja can operate desktop programs the way [Windows-Use](https://github.com/CursorTouch/Windows-Use)
does: through the operating system's accessibility API rather than a vision model, so it also
works with the local model. The tools act on the computer Freja's backend runs on, on Windows
or Linux.

- **Windows:** UI Automation. `pip install -r requirements.txt` pulls in `uiautomation`; restart Freja.
- **Linux (X11):** AT-SPI for the element list, `xdotool` and `wmctrl` for mouse, keyboard and
  windows. On Ubuntu/Debian:

  ```bash
  sudo apt install xdotool wmctrl x11-utils python3-gi gir1.2-atspi-2.0
  ```

  AT-SPI is reached through the system's PyGObject, so create Freja's venv with
  `python3 -m venv --system-site-packages venv` (without it, Freja still lists windows and
  acts on `[x, y]` points from a screenshot). Freja must run inside your graphical session
  (`DISPLAY` set), not as a headless system service. **Wayland is not supported**: it does not
  let one program read or drive another's windows. Choose "Ubuntu on Xorg" (the gear icon on
  the login screen) instead.

| Tool | What it does |
| --- | --- |
| `desktop_state` | Reads the active window, the open windows and a numbered list of interactive elements (buttons, fields, links, menu/list items, taskbar) with their screen position. Optionally attaches a screenshot. |
| `desktop_action` | One step: `click` (left/right/middle, double, hover), `type` (clear, Enter, caret), `scroll`, `move`, `drag`, `shortcut`, `wait`, `multi_select`, `multi_edit`, `launch_app` (Start menu name), `switch_app`, `resize_app`, `virtual_desktop` (create/next/previous/close). Targets are element numbers from `desktop_state` or `[x, y]`. |
| `run_desktop_agent` | A whole task in desktop apps: Freja reads the screen, picks one action, performs it and repeats (at most 30 steps, 10 minutes). Screen content is treated as untrusted data; she stops and asks instead of logging in, paying, sending or deleting anything the task did not ask for. |
| `run_powershell` | Windows: one PowerShell command in the home folder. Every call must be approved; **Allow always** is never offered. |
| `run_shell` | Linux: one bash command in the home folder (no profile/rc files; a timeout stops its whole process group). Every call must be approved, like `run_powershell`. |
| `run_linux_command` | Linux counterpart of `run_windows_command`: `open_app` (an application-menu entry by name, never a path; confirmed per call), `open_url`, `open_folder` (`xdg-open`), `run_cmd` (read-only allowlist: `ping` (always with a count), `ip` (no changes), `hostname`, `whoami`, `id`, `uptime`, `uname`, `free`, `df`, `lsblk`, `ps`, `ss`, `nproc`, `lscpu`, `date`, read-only `git`; own permission). |
| `manage_files` | read, write, append, list, exists, info, mkdir, delete, move, copy, limited to your home folder. Hidden folders, AppData, secret-looking files and Freja's own project folder are refused, and delete removes only files and empty folders. Reading and changing are separate permissions. |

All these tools are off by default, and points outside the screen are refused. The GUI tools
cannot be used to reach a shell behind the confirmation of `run_powershell`/`run_shell`:

- **Windows:** `Ctrl+Alt+Del`, `Win+L`, `Win+R`, `Win+X` and `Ctrl+Shift+Esc` are blocked, and
  so are typing into console windows, launching terminals and typing command lines.
- **Linux:** blocked are lock/log-out (`Super+L`, `Ctrl+Alt+L`, `Ctrl+Alt+Del`), killing X
  (`Ctrl+Alt+Backspace`), switching to a text console (`Ctrl+Alt+F1`-`F12`), magic SysRq, and
  terminal/run shortcuts (`Ctrl+Alt+T`, `Alt+F2`, `Super+R`). So is keyboard input into
  terminal windows, Enter after typing into a launcher, run dialog or file manager, typed
  command lines (`sudo ...`, `bash ...`, `curl ... | sh`, `./x.sh`), and launching terminals or
  menu entries whose program is a shell or interpreter.
- **manage_files on Linux:** refuses to write `.sh`, `.desktop`, AppImage, systemd-unit and
  package files, anything under `~/bin`, `autostart` or `systemd`, and changes to existing
  executables. Copies lose the executable bit.

Renaming virtual desktops is not supported on Windows (no shortcut for it). On Linux,
"create/close" change the workspace count via `wmctrl`, which desktops with dynamic workspaces
(GNOME) may ignore.

### Codex sandbox

`execute_codex_code` and related tools run AI-generated code according to
`FREJA_CODEX_SANDBOX`:

- `auto` (default): a throwaway Docker container (no network, read-only filesystem, limits)
  when Docker is available; otherwise only allow-listed Python runs locally.
- `docker`: always Docker; fails without it.
- `local`: runs on the host with weaker isolation (isolated via `codex_sandbox_runner.py` with `python -I -S` and a PEP 578 audit hook blocking subprocesses, sockets, ctypes and writes outside the sandbox). Not recommended.

Secret files (`keys.db`, `.freja_secret.key`, `.env`, private keys, ...) can never be read
or rewritten by the coding tools, and every execution is recorded in `codex_audit_log`.

---

## Security model

- **Authentication & grants.** Every API call needs a JWT or the master `X-Freja-Token`, except the opt-in localhost bypass (which also rejects non-`empty` `Sec-Fetch-Dest` requests such as `<img>`/`<iframe>`). One-time tool grants are bound to the approving user and an argument digest (`_args_digest`), and `desktop_action` (`type`/`shortcut`) and `run_powershell` require per-call confirmation.
- **Web agent & learning scraper.** Navigation, redirects, WebSockets and service workers are checked against private, metadata, NAT64 (`64:ff9b::/96`, `64:ff9b:1::/48`) and 6to4 addresses, with DNS answers re-checked to resist rebinding.
- **Markdown & files.** `markdown.js` restricts inline images to `/media/<dir>/<file>` paths. `manage_files` rejects trailing dots/spaces, 8.3 `~` short names, non-allowlisted encodings and autorun suffixes.
- **Brute force.** Failed logins lock the client IP out for a while; `X-Forwarded-For` is
  only trusted from `FREJA_TRUSTED_PROXIES` and is read from the right.
- **Origins.** CORS and OAuth redirects only trust loopback, private-network and `.local`
  hosts plus `freja_allowed_origins`. OAuth flows are bound to the client that started them.
- **Secrets.** Stored encrypted; `GET /api/keys` masks every secret and only the access
  token can be unmasked. No API keys are shipped in the source. Error responses are generic;
  details go to the server log.
- **Prompt injection.** Memory, learned knowledge and web content are passed to the model as
  untrusted data. Client-supplied system instructions are size-limited and always followed
  by a server-side policy block.
- **Web agent.** Navigation, redirects, WebSockets and service workers are checked against
  private and metadata addresses, with DNS answers re-checked to resist rebinding.
- **Face Lock.** When enabled, the HUD is inert while locked (voice and keyboard included).
  Manual unlock requires the access token.

Report security problems as a GitHub issue (without exploit details) or privately to the
repository owner.

---

## Development

```bash
pip install -r requirements.txt
```

```bash
python -m pytest -q
```

- Code, comments, logs and docs are written in **English**. Swedish appears only where it is
  data: voice keywords the user says, and stored values the app matches on.
- Two agents (Codex and Antigravity) collaborate on this repo; see
  [`.agents/COLLABORATION.md`](.agents/COLLABORATION.md) and the task board
  [`.agents/BOARD.md`](.agents/BOARD.md).
- `graphify-out/` holds a knowledge graph of the codebase; run `graphify update .` after
  changing code.
- Git hooks: `scripts/install-hooks.sh`.
- Database migrations live in `migrations/` (Alembic). To move from SQLite to PostgreSQL:

  ```bash
  python -m scripts.migrate_db --target "postgresql://user:password@host:5432/freja"
  ```

  The script refuses to run when source and target are the same database, reads the source
  before touching the target, and resets the PostgreSQL id sequences afterwards.

---

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| HUD shows "This site can't be reached" after an update | Wait a few seconds: the HUD reloads once the new server reports a new boot id. If it doesn't, check that only one `server.py` is running. |
| AI provider light is red | Hover it for the reason (server unreachable, model missing, no key, key rejected). |
| Very slow replies on the local model | The model is on the CPU or `num_ctx` is too large; see [Language model providers](#language-model-providers). |
| Every token / JWT is suddenly rejected | `keys.db` was moved without `.freja_secret.key`, or `FREJA_ENCRYPTION_KEY` changed. Freja logs this loudly and regenerates the access token; set up the affected integrations again. |
| Telegram bot ignores messages | Check `freja_telegram_chat_id`; in a group, also set `freja_telegram_user_id`. |
| Camera does not start | Check the browser's camera permission for the HUD origin. |

---

## License

See [LICENSE](LICENSE).
