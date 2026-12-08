# 🌌 F.R.E.J.A. // Fully Responsive Electronic Judicial Assistant

> **Holographic Neural Interface powered by Local Llama (`llama.cpp`), Google Gemini, OmniRoute, MediaPipe Vision, Web Audio & Web Speech APIs**

Welcome to **F.R.E.J.A. (Freja)** – a futuristic, cyberpunk-inspired personal AI assistant equipped with full-duplex voice controls (with instant Barge-In interrupt), a 3D Living Dust Orb visualizer, MediaPipe hand-gesture pointer control, 3D biometric face recognition, live screen/window sharing, an autonomous visual Playwright browser agent, persistent project workspaces, long-term neural memory, and coding assistance via Antigravity + OmniRoute.

F.R.E.J.A. is built using pure modern web standards (Vanilla HTML5, CSS3, ES6 JavaScript) served alongside a unified **FastAPI** backend on port `8888` (`http://localhost:8888`) with an event-driven architecture (`FrejaEventBus`) for maximum performance, maintainability, and zero-friction local operation.

---

## 📥 Installation

F.R.E.J.A. requires **Python 3.10+** and **Git** installed on your system. Follow the steps below for your operating system to set up the environment and install all dependencies.

### 🪟 Windows Setup

1. **Clone the Repository:**
   Open PowerShell or Command Prompt and run:
   ```bash
   git clone https://github.com/anderssjoeberg75/Freja-AI-assistant.git
   cd Freja-AI-assistant
   ```

2. **Create a Virtual Environment:**
   * **PowerShell**:
     ```powershell
     python -m venv venv
     # If script execution is disabled, run: Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope Process
     .\venv\Scripts\Activate.ps1
     ```
   * **Command Prompt**:
     ```cmd
     python -m venv venv
     .\venv\Scripts\activate.bat
     ```

3. **Install Dependencies:**
   ```cmd
   python -m pip install --upgrade pip
   python -m pip install -r requirements.txt
   ```

4. **Install Playwright Browsers:**
   ```cmd
   playwright install chromium
   ```

---

### 🐧 Linux Setup (Ubuntu/Debian)

1. **Install System Prerequisites:**
   Open your terminal and ensure Python, pip, virtual environment tools, and Git are installed:
   ```bash
   sudo apt update
   sudo apt install python3 python3-pip python3-venv git -y
   ```

2. **Clone the Repository:**
   ```bash
   git clone https://github.com/anderssjoeberg75/Freja-AI-assistant.git
   cd Freja-AI-assistant
   ```

3. **Create and Activate Virtual Environment:**
   ```bash
   python3 -m venv venv
   source venv/bin/activate
   ```

4. **Install Dependencies:**
   ```bash
   pip install --upgrade pip
   pip install -r requirements.txt
   ```

5. **Install Playwright Browsers & System Dependencies:**
   ```bash
   playwright install chromium
   playwright install-deps chromium
   ```

### ⚙️ Autostart Backend on Ubuntu (systemd Service)

To run the F.R.E.J.A. Backend automatically in the background on system boot (e.g. on an Ubuntu VPS/server):

1. **Create a systemd Service File:**
   ```bash
   sudo nano /etc/systemd/system/freja-backend.service
   ```

2. **Add the following configuration:**
   > [!IMPORTANT]
   > Run `whoami` to get your exact username, and `pwd` inside the project folder to get your exact path.
   > Make sure to replace `YOUR_USERNAME` and `/path/to/Freja-AI-assistant` with your actual values below.

   ```ini
   [Unit]
   Description=F.R.E.J.A. Neural Backend Service
   After=network.target

   [Service]
   Type=simple
   User=YOUR_USERNAME
   WorkingDirectory=/path/to/Freja-AI-assistant
   ExecStart=/path/to/Freja-AI-assistant/venv/bin/python server.py
   Restart=always
   RestartSec=5

   [Install]
   WantedBy=multi-user.target
   ```

3. **Enable and Start the Service:**
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable --now freja-backend
   ```

4. **Verify Service Status & Logs:**
   ```bash
   sudo systemctl status freja-backend
   sudo journalctl -u freja-backend -f
   ```

> [!TIP]
> **Troubleshooting Systemd Exit Errors:**
> - `status=217/USER`: The `User=` setting in the service file is set to a user that doesn't exist on Ubuntu. Check with `whoami`.
> - `status=203/EXEC`: Systemd cannot find the python executable at `ExecStart`. Run `ls -l $(pwd)/venv/bin/python` to verify the exact path to your python binary in your virtual environment. If using system python instead of venv, use `/usr/bin/python3`.

---

## 🌐 Unified Client & Backend Architecture

F.R.E.J.A. runs as a **Unified Single-Server Application** on port **`8888`** (`server.py`), while still supporting an optional standalone client proxy (`run_client.py` on port `5000`) if desired:
- **Unified HUD & Control Center (`http://localhost:8888/`)**: Served directly by `server.py`. Hosts the complete holographic AI interface (Living Dust Orb, voice & barge-in controls, Neural Optics scanner, hand-gesture pointer, biometric Face ID, Visual Web Agent, Project Workspaces, and Neural Memory Vault) **and** the unified **System & Interface Control Center** modal (`#modal-settings` — AI provider selection, Llama/Gemini configuration, ElevenLabs voice synthesis, security settings, tool permission toggles, and live backend logs).
- **Zero-Login Instant Startup**: Starts directly into the neural HUD without login barriers; loopback (`localhost` / `127.0.0.1`) is trusted automatically while remote LAN/WAN requests are protected by the encrypted `X-Freja-Token` middleware and optional IP allowlist.
- **Legacy Redirects**: Visiting `/admin` automatically redirects to `/`, and static assets resolve at both root (`/app.js`) and `/client/app.js` for backward compatibility.

---

## 🚀 Running the Project

### 1. Quick Start (Unified Mode on Port 8888 — Recommended)
On Windows, simply run `start-freja.bat` (or launch `server.py` directly):
```bash
python server.py
```
Then open **`http://localhost:8888/`** in your browser. Both the HUD and all `/api/*` endpoints run together on port `8888`.

### 2. Optional Standalone Client Proxy (`run_client.py`)

Leave the backend running from step 1 and follow these steps in a **second** terminal:

1. **Go to the project folder:**
   ```bash
   cd Freja-AI-assistant
   ```

2. **Activate the same virtual environment** you created during installation:
   ```powershell
   # Windows (PowerShell)
   .\venv\Scripts\Activate.ps1
   ```
   ```bash
   # Linux / macOS
   source venv/bin/activate
   ```

3. **Start the client:**
   ```bash
   python run_client.py
   ```

4. **Open the HUD.** Your browser opens automatically at **`http://localhost:5000/`**. If it doesn't, open that address yourself.

5. **Stop the client** at any time by pressing `Ctrl+C` in this terminal.

> [!TIP]
> Don't want to activate the venv? Call its Python directly instead of step 3:
> ```bash
> .\venv\Scripts\python.exe run_client.py   # Windows
> ./venv/bin/python run_client.py           # Linux / macOS
> ```

> [!NOTE]
> **What `run_client.py` does:** starts a small static web server for the `client/` folder on port `5000` and proxies every `/api/` request to the backend.

**Alternative — Bundled Mode (no second terminal):** with the backend running, just open **`http://localhost:8000/client/`** in your browser.

#### Client Environment Variables

| Variable | Default | Description |
| --- | --- | --- |
| `CLIENT_PORT` | `5000` | Port the standalone client server listens on. |
| `BACKEND_URL` | `http://localhost:8000` | Backend target that `/api/` requests are proxied to. |

```powershell
# Windows (PowerShell) – client on port 5500 against a remote backend
$env:CLIENT_PORT = "5500"; $env:BACKEND_URL = "http://192.168.1.50:8000"; python run_client.py
```
```bash
# Linux
CLIENT_PORT=5500 BACKEND_URL=http://192.168.1.50:8000 python3 run_client.py
```

> [!NOTE]
> The client binds to `0.0.0.0`, so other machines on your network can reach the HUD at `http://<your-ip>:5000/`. The browser auto-open is best-effort and is silently skipped on headless machines.

### 3. Connect the Client to the Backend

The first time you open the HUD, tell it where the backend is and give it the access token. You only need to do this once:

1. **Open Settings** — click the **gear icon** (⚙️) at the top of the HUD to open **Interface Settings**.

2. **Find your access token** — look in the terminal where the backend is running (from step 1). On startup it prints a line like:
   ```
   Active Access Token: <your-token>
   ```
   Copy that value. (On the very first run the backend generates one automatically.)

3. **Enter the Backend API URL** — in the **Backend API URL** field, type your backend address, e.g. `http://localhost:8000`.
   > Leave it empty if you opened the HUD in **Bundled Mode** (`http://localhost:8000/client/`) — it then uses the current address automatically.

4. **Paste the access token** — put the value from step 2 into the **Freja Access Token** field (click the 👁 icon to reveal it while typing).
   > Client and backend on the **same machine via `localhost`** work even without a token; a token is **required for remote access**.

5. **Save** — click **SAVE CONFIGURATION**. The HUD is now connected and can talk to the backend.

6. **(Optional) Open the Admin Portal** — use the **Open the Backend Admin Portal** link in Settings to manage server-side API keys and integrations (Gemini, Garmin, Strava, Withings, Instagram, …).

---

## 🔁 Autostart on Boot

Both the backend (`server.py`) and the client (`run_client.py`) are long-running processes, so each needs its own autostart entry. The backend must be running before the client is useful, but the client tolerates a backend that is not up yet — it simply returns `502 Bad Gateway` on `/api/` calls until the backend answers.

> [!IMPORTANT]
> Always use **absolute paths** in autostart configuration, and point at the virtual environment's Python (`venv\Scripts\python.exe` / `venv/bin/python`) — not the bare `python` on `PATH`, which may resolve differently or not at all in a service context.

### 🪟 Windows Autostart

#### Option A: Startup folder (simplest, requires the user to be logged in)

This runs Freja when *you* log in, in your own desktop session — which is what you want for the Client HUD, since it opens a browser window and reports the **Client Activity Heartbeat**.

1. Create `start-freja.bat` in the project root:
   ```bat
   @echo off
   cd /d "C:\path\to\Freja-AI-assistant"
   start "FREJA Backend" /min "%CD%\venv\Scripts\python.exe" server.py
   timeout /t 5 /nobreak >nul
   start "FREJA Client" /min "%CD%\venv\Scripts\python.exe" run_client.py
   ```
   The `timeout` gives the backend a few seconds head start before the client (and the browser it opens) connects.

2. Press `Win + R`, type `shell:startup`, and press Enter. This opens your per-user Startup folder.

3. Place a shortcut to `start-freja.bat` in that folder (right-click the `.bat` → **Copy**, then right-click inside the Startup folder → **Paste shortcut**).

4. Reboot, or double-click the shortcut to test. Two minimized console windows should appear and the HUD should open in your browser.

Swap `python.exe` for `pythonw.exe` if you want no console windows at all — you then lose the live console log output.

#### Option B: Task Scheduler (runs before/without login, survives crashes)

Run PowerShell **as Administrator** from the project directory:

```powershell
$root   = "C:\path\to\Freja-AI-assistant"
$python = "$root\venv\Scripts\python.exe"

# Backend – starts at boot, no login needed
$action  = New-ScheduledTaskAction -Execute $python -Argument "server.py" -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -AtStartup
$settings = New-ScheduledTaskSettingsSet -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName "FREJA Backend" -Action $action -Trigger $trigger -Settings $settings -User "SYSTEM" -RunLevel Highest

# Client – starts at logon, in your desktop session so the browser can open
$action  = New-ScheduledTaskAction -Execute $python -Argument "run_client.py" -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -AtLogOn
Register-ScheduledTask -TaskName "FREJA Client" -Action $action -Trigger $trigger -Settings $settings
```

Verify and control the tasks:
```powershell
Get-ScheduledTask -TaskName "FREJA *"
Start-ScheduledTask -TaskName "FREJA Backend"     # test without rebooting
Get-ScheduledTaskInfo -TaskName "FREJA Backend"   # LastRunTime / LastTaskResult
Unregister-ScheduledTask -TaskName "FREJA Client" -Confirm:$false   # remove
```

> [!TIP]
> **Windows troubleshooting:**
> - Task result `0x1`: usually a wrong `-WorkingDirectory` or a missing `venv`. Run the exact `ExecStart` command manually to see the traceback.
> - The **Windows OS Automation** (`run_windows_command`) and **Client Activity Heartbeat** features need the process in an interactive desktop session. Do not run the client as `SYSTEM`.
> - Port `5000` may be occupied by another app; set `CLIENT_PORT` (see the table above) or free the port with `Get-NetTCPConnection -LocalPort 5000`.

### 🐧 Linux Autostart (systemd)

The backend service is documented above under **Autostart Backend on Ubuntu (systemd Service)**. Add the client with a second unit.

1. **Create the service file:**
   ```bash
   sudo nano /etc/systemd/system/freja-client.service
   ```

2. **Add the following configuration** (replace `YOUR_USERNAME` from `whoami` and the path from `pwd`):
   ```ini
   [Unit]
   Description=F.R.E.J.A. Client HUD Server
   After=network.target freja-backend.service
   Wants=freja-backend.service

   [Service]
   Type=simple
   User=YOUR_USERNAME
   WorkingDirectory=/path/to/Freja-AI-assistant
   ExecStart=/path/to/Freja-AI-assistant/venv/bin/python run_client.py
   Environment=CLIENT_PORT=5000
   Environment=BACKEND_URL=http://localhost:8000
   Restart=always
   RestartSec=5

   [Install]
   WantedBy=multi-user.target
   ```

3. **Enable and start both services:**
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable --now freja-backend freja-client
   ```

4. **Verify status and follow logs:**
   ```bash
   systemctl status freja-backend freja-client
   sudo journalctl -u freja-client -f
   ```

5. **Stop or disable:**
   ```bash
   sudo systemctl stop freja-client
   sudo systemctl disable freja-client
   ```

> [!TIP]
> **Linux troubleshooting:**
> - `Address already in use`: another process holds port 5000. Check with `sudo ss -ltnp | grep 5000` and change `CLIENT_PORT` in the unit file.
> - On a headless server the client's browser auto-open silently does nothing — open `http://<server-ip>:5000/` from your own machine instead.
> - Running Freja on a desktop Linux session where you *want* the browser to open? Use a **user** service instead: put the same unit in `~/.config/systemd/user/freja-client.service` (drop the `User=` line), then run `systemctl --user enable --now freja-client`.

---

## 🔑 API Keys Configuration

To unlock F.R.E.J.A.'s full cognitive capabilities, configure your credentials inside the Settings modal:

1. **Google Gemini API Key** (Required for intelligence):
   - Establishes connection to the `gemini-2.5-flash` model.
   - *If no key is configured, F.R.E.J.A. will automatically operate in a restricted Offline Mock Mode.*
2. **Mem0 API Key** (Optional):
   - Integrates long-term semantic memory synchronized with the Mem0.ai cloud platform.
   - *If no key is provided, the engine gracefully falls back to a browser-based **Virtual Local Sandbox** (storing facts locally inside LocalStorage).*
3. **ElevenLabs API Key** (Optional):
   - Synthesizes highly realistic, lifelike human neural voices.
   - *If no key is provided, the assistant uses your computer's built-in native speech synthesis voice.*

---

## 🧠 AI Providers — Self-Hosted Llama (`llama.cpp`), Google Gemini & OmniRoute

F.R.E.J.A. defaults to running on your self-hosted **Llama** server (`llama.cpp` / `llama-server` or Ollama on `http://192.168.107.15:11434`, model `gemma4:12b`), on Google's **Gemini API**, or on both with automatic failover. Everything is configured live in the HUD's **System & Interface Control Center** (`⚙️` icon in the top-right header) under *AI Provider & LLM Models*.

### Choosing the provider

| Setting | UI Label | Meaning |
| --- | --- | --- |
| `ollama` *(Default)* | **Llama only (192.168.107.15)** | Pinned to the local Llama server. **No Google API key required** — works 100% locally on your LAN, including multimodal vision frames and tool calling. |
| `auto` | **Auto — Llama first, Gemini as fallback** | Uses the local Llama server first and falls back to Gemini only if the local server is unreachable. |
| `auto_gemini` | **Auto — Gemini first, Llama as fallback** | Uses Google Gemini first and falls back to the local Llama server if Gemini fails or hits quota limits. |
| `gemini` | **Google Gemini only** | Pinned to the Google Gemini API. |

The backend (`backend/services/ollama_client.py` and `backend/routes/gemini_proxy.py`) automatically detects whether `http://192.168.107.15:11434` is serving the native Ollama API (`/api/chat`, `/api/tags`) or `llama.cpp`'s OpenAI-compatible API (`/v1/chat/completions`, `/v1/models`), and translates multimodal webcam/screen images and tool-calling loops seamlessly.

### 🚀 OmniRoute + Antigravity Coding Gateway (`192.168.107.15:20128`)

For programming, debugging, and codebase engineering tasks, F.R.E.J.A. is integrated with **OmniRoute** (`v3.8.53`, running as a persistent `systemd` service `omniroute.service` on `http://192.168.107.15:20128`) and **Antigravity**:
- **`antigravity_coding_help` Tool**: Whenever you ask Freja for coding help, refactoring, or debugging, she invokes `antigravity_coding_help` (`backend/services/codex_service.py`), which routes the request through OmniRoute's intelligent model combos (`best-coding` $\rightarrow$ `auto` $\rightarrow$ `unlimited-local` on `llama-local/gemma4:12b`) with local Llama fallback.
- **Stacked Token Compression (RTK + Caveman)**: OmniRoute applies Rust Token Killer (RTK) + Caveman prompt compression (`60–85%` token reduction) before upstream dispatch and automatically rotates providers if any rate limit or token quota is reached.

### Llama server settings

| Key | Default | Purpose |
| --- | --- | --- |
| `freja_ollama_base_url` | `http://192.168.107.15:11434` | Where the Llama (`llama-server` / Ollama) instance listens. |
| `freja_ollama_model` | `gemma4:12b` | Active local model name (populated dynamically from `/v1/models` or `/api/tags`). |
| `freja_ollama_num_ctx` | `12288` | Context window (prompt + reply) per request. |
| `freja_ollama_keep_alive` | `30m` | How long the server keeps the model loaded in VRAM. |

**About `num_ctx`:** it decides how much VRAM the model needs, so it is the number that
determines whether the model still fits on the GPU. Measured on this project's server:
`qwen2.5:14b` at Q4 with `num_ctx=12288` occupies **11.09 GB and stays at 100 % GPU
offload** on a 12 GB card — it fits, but with little room to spare. If `/api/ps` ever shows
`size_vram` well below `size` (partial offload), lower this before anything else.

**About `keep_alive`:** Ollama's own default is 5 minutes. Freja's traffic is bursty — a
morning check-in, then a few chat turns — so with the default, most requests arrive after
the model has been evicted and pay a full reload (measured at **10.7 s** for `qwen2.5:14b`).

### Making sure Ollama actually uses the GPU

This is the single biggest factor in how fast Freja answers, and it fails silently: Ollama
picks its compute backend at startup, logs one line about it, and otherwise behaves
normally — just 15–20× slower.

Check it from anywhere on the network:

```bash
curl -s http://192.168.107.15:11434/api/ps
```

`size_vram` is the number that matters. **`"size_vram": 0` means the model is running
entirely on the CPU.** Both columns below were measured on this project's server with
`qwen2.5:14b`, before and after the GPU was restored — same model, same prompt, same
request:

| | CPU (`size_vram: 0`) | GPU (`size_vram: 11.09 GB`) | Factor |
| --- | --- | --- | --- |
| Generation | 2.0 tokens/s | **35.5 tokens/s** | 18× |
| Prompt reading | 23 tokens/s | **1084 tokens/s** | 47× |
| Reply behind a 1226-token system prompt | **64.5 s** | **1.9 s** | 35× |

Note the middle row: on the CPU, every ~100 tokens of system prompt adds **~4 seconds** to
every single answer. On the GPU the same 100 tokens cost under a tenth of a second, which
is the difference between an assistant that can be told about its own configuration and one
that cannot afford the tokens.

If `size_vram` is 0, run the diagnostic on the Ollama host — it reads local state only and
changes nothing:

```bash
bash scripts/diagnose-ollama.sh
```

It reports the driver state, whether the GPU is visible as a device, any environment
override pinning the CPU, and the decisive line from Ollama's own startup log. The usual
causes are: the NVIDIA driver is missing or broke after a kernel update, Ollama was
installed *before* the driver (re-run `curl -fsSL https://ollama.com/install.sh | sh` to
make it pick up CUDA), or a leftover `OLLAMA_LLM_LIBRARY=cpu` / `CUDA_VISIBLE_DEVICES=` in
the systemd unit.

#### The failure this project actually hit

`nvidia-smi` reported:

```
Failed to initialize NVML: Driver/library version mismatch
NVML library version: 580.173
```

A newer driver (595) had been installed and then removed back to 580, but the **595 kernel
module was still the one loaded in the running kernel** while userspace was already back on
580.173. Ollama's NVML call failed, and it silently fell back to the CPU — no error
anywhere except that one line. A reboot loaded the matching module and everything above
went from 64.5 s to 1.9 s.

Two things are worth checking *before* rebooting out of that state:

```bash
cat /proc/driver/nvidia/version
```

That prints the version of the module actually loaded — compare it with the NVML version in
the error. Then make sure the kernel you are about to boot has a matching module package
installed (`dpkg -l | grep linux-modules-nvidia`): a kernel whose module package shows `rc`
(removed, config only) will come up with **no** NVIDIA module at all, which is worse than
the mismatch. Install it first if needed:

```bash
apt install linux-modules-nvidia-580-open-$(uname -r)
```

### Recommended server environment (12 GB card)

Set these on the Ollama host with `sudo systemctl edit ollama`, then
`sudo systemctl restart ollama`:

```ini
[Service]
Environment="OLLAMA_FLASH_ATTENTION=1"
Environment="OLLAMA_KV_CACHE_TYPE=q8_0"
Environment="OLLAMA_NUM_PARALLEL=1"
Environment="OLLAMA_MAX_LOADED_MODELS=1"
```

`OLLAMA_FLASH_ATTENTION` and `OLLAMA_KV_CACHE_TYPE=q8_0` roughly halve the KV cache, which
is what buys back the headroom for a large `num_ctx`. `OLLAMA_NUM_PARALLEL=1` matters more
than it looks: with several parallel slots, Ollama multiplies the context allocation, and a
model that fits on its own suddenly does not.

### 🛡️ Access Restriction Keys (Optional)

These two keys are set in the **Backend Admin Portal** and are only needed when Freja is reachable
from beyond your own machine. Both are comma-separated, and both always allow loopback:

| Key | Purpose |
| --- | --- |
| `freja_allowed_ips` | Only these IP addresses may call the API. Loopback is always allowed. |
| `freja_allowed_origins` | Extra origins the Google Calendar OAuth callback may redirect back to, e.g. `https://hud.example:8443`. |

> [!NOTE]
> The Google Calendar callback only redirects to an origin it trusts, so a crafted consent link
> cannot bounce your authorization code to someone else's server. Loopback (the usual HUD on
> `:5000` talking to the backend on `:8000`) and the backend's own origin work with no setup.
> **Only** if you serve the HUD from a *non-loopback* origin — a LAN hostname or a remote box
> configured via `freja_backend_url` — add that origin to `freja_allowed_origins`, otherwise the
> callback is refused with an error naming the key.

---

## ⚡ Core Features

* 🌀 **Living Dust Orb 3D Core (`<dust-orb>`)**: An interactive WebGL/Three.js particle visualizer in the center of the HUD that reacts to your voice, assistant speech, and theme color. Click (or pinch with hand control) on the orb to toggle microphone listening, or drag to rotate it in 3D.
* 🗣️ **Full-Duplex Voice Controls with Instant "Barge-In" Interrupt**: Speak naturally after activating the microphone. With **Voice Barge-In (Interrupt)** (`#chk-barge-in`) enabled, you can interrupt F.R.E.J.A. mid-sentence simply by speaking (or saying *"Stopp"*, *"Vänta"*, *"Tyst"*, *"Freja"*, or pressing `Esc`) — she immediately silences ElevenLabs/browser speech playback and listens to your new instruction. Microphone capture uses hardware echo cancellation, noise suppression, and auto-gain without speaker feedback.
* 🖐️ **MediaPipe Hand Gesture Pointer Control (`client/js/hand-control.js`)**: Control the entire HUD hands-free via your webcam using the locally bundled MediaPipe `HandLandmarker` model (`client/models/hand_landmarker.task`):
  * **Direct Pointer Mode (Center-Box Scaling) & Trackpad Mode**: Maps the middle region of the camera frame to 100% of the screen via your index fingertip (`landmark 8`) with Lerp smoothing, or switch to relative palm trackpad mode (`#select-hand-mode`).
  * **Magnetic "Snap-to-Button" with Hysteresis (`50px` snap / `100px` release)**: Automatically locks the cursor onto nearby buttons, switches, and inputs within `50px` and holds the lock until your hand moves more than `100px` away, preventing finger movement during a pinch from missing targets.
  * **Separate Gestures for Clicking vs. Window Dragging**: **Pinch** (thumb + index tip) performs a clean click on the locked control, while a **Closed Fist** (all 4 fingers folded toward the wrist) grabs and drags HUD panels or modals anchored on the stable wrist landmark (`landmark 0`).
  * **Live Cyan Hand Skeleton & FPS Overlay (`#hand-skeleton-canvas`)**: Renders all 21 hand landmarks, skeleton connections, active center-box boundary, gesture state (`TRACKING`, `SNAP LOCK`, `PINCH CLICK`, `FIST DRAG`), and live FPS directly over the camera preview, alongside a 3-step personal calibration wizard (`#btn-hand-calibrate`).
* 🖥️ **Neural Optics Multi-Camera & Live Screen Sharing (`client/camera.js`, `backend/routes/optics.py`)**:
  * **Multi-Camera Hardware Selection**: Enforces `{ deviceId: { exact: deviceId } }` with automatic driver release delays and DOM option signature caching so switching between multiple connected webcams works reliably.
  * **Live Screen / Window Sharing (`🖥️ Share Screen / Window (Live)`)**: Select screen sharing directly in the **Camera Input** dropdown to stream any monitor or application window (`1024x576`) into F.R.E.J.A.'s vision pipeline, or let F.R.E.J.A. invoke the `capture_screen` tool (`/api/optics/screen-snapshot`) to inspect your desktop on demand.
* 👁️ **Biometric 3D Face Recognition & Face Lock (`client/js/face-auth.js`)**:
  * Uses the locally bundled MediaPipe `FaceLandmarker` model (`client/models/face_landmarker.task`) to extract a pose- and scale-invariant 3D facial geometry vector (normalized by nose tip and inter-ocular distance) and verify your identity via cosine similarity (`/api/optics/face-reference`).
  * Enroll your face with one click (**Enroll Face**) and optionally enable **Biometric Face Lock** (`#chk-face-lock`) to automatically lock the HUD when you step away and unlock it the instant your face returns to the camera view.
* 🌐 **Visual Playwright Web Browser Agent (`backend/services/web_agent_service.py`, `#modal-web-agent`)**:
  * Open the **Visual Web Agent** window (globe icon in the header or via the `run_web_agent` voice/chat tool) to launch a live Playwright Chromium/Edge browser session inside the HUD.
  * View real-time JPEG screenshots of the browser viewport, **click directly on the screenshot** to send mouse clicks at exact `(x, y)` coordinates, type into fields, scroll, or give F.R.E.J.A. an autonomous multi-step web task.
* 📁 **Project Workspaces (`backend/services/project_service.py`, `#modal-projects`)**:
  * Organize your work into persistent project workspaces (`projects/<name>/notes/`, `browser/`, `artifacts/`, `chat_history.jsonl`) via the header workspace button (`[📁 default]`) or voice commands (`manage_projects` tool: *"Skapa projektet..."*, *"Byt till projektet..."*).
* 🪟 **Draggable HUD Panels & Modals (`client/js/window-drag.js`)**: Drag any HUD panel or modal dialog by its header, with automatic viewport boundary clamping, persistent panel positions in `localStorage`, and double-click to reset.
* 🧠 **Neural Memory Vault**: Remembers personal details, names, cities, and habits across sessions. Open the Vault modal (brain icon in the header) to view, add, or purge engram cards manually.
* 🏃 **Health & Fitness Dashboards**: Synchronize Garmin Fit metrics, Strava activity logs, Withings measurements, and Google Calendar events into an AI-powered Personal Trainer dashboard.
* 🛟 **Syncs Fail Loudly, Never Destructively**: A sync that cannot reach its provider reports an error instead of quietly substituting demo data, and never reports success for a run that did not happen. Strava's "overwrite" re-sync replaces history in a single transaction, so an expired token or a rate limit leaves the existing activities untouched rather than wiping them. The Google Calendar cleanup pass only prunes events inside the window it actually fetched, so PT sessions booked further ahead are not deleted locally while still live in Google.
* 🕳️ **A Missing Reading Stays Missing**: A day the watch recorded nothing is stored as NULL, never as `0` and never as a copy of the previous day. Health averages divide by the number of days that actually carry a reading, so a week with unworn days no longer reports a resting heart rate well below the real one, and the HUD shows `–` rather than inventing a value.
* 📆 **Catch-Up Sync After a Long Break**: A Garmin sync fetches at most 30 days per run to stay clear of rate limits, but the days a longer gap leaves uncovered are queued rather than dropped — each later sync drains another chunk, oldest first, until the history is whole. Previously the last-sync marker jumped to now regardless, so anything the cap trimmed became a permanent hole.
* 🌐 **Only Your Own Machine and LAN May Read the API**: CORS is no longer `*`. Loopback and private/LAN origins are trusted — that is what a self-hosted HUD on `:5000` talking to a backend on `:8000` actually is — and any public origin must be opted into via `freja_allowed_origins`. One shared policy in [origins.py](backend/origins.py) answers this for CORS, for the headers on auth failures, and for OAuth redirect targets, so the three cannot drift apart.
* 🔑 **The Access Token Goes Only to Your Backend**: The client's fetch wrapper decides where the master credential is sent by comparing URL *origins*, not string prefixes, so a protocol-relative or look-alike host (`//other/api/x`, `your.ip.evil.com`, a different port) never receives it.
* 🧑‍🏫 **PT Profile & Onboarding**: Fill in your training goal, target event/date, fitness level, weekly availability, location and health baselines directly in the HUD's Personal Trainer panel — the coach's assumptions become visible and editable, saved via `PUT /api/trainer/profile`.
* 🎯 **Guided Onboarding**: The PT panel's **ONBOARDING** button hands the whole profile over to Freja. She first analyses 90 days of Garmin, Strava and Withings data (`POST /api/trainer/onboarding/start`) and derives everything the devices already know — real weekly volume, typical and longest sessions per activity, heart-rate ranges, resting HR / sleep / HRV baselines, body composition — then interviews you about only what the data *cannot* show: your actual goal, your real schedule, gym access, preferred activities, and pain not yet logged. Each question comes pre-filled with her own data-based answer, so accepting her reading takes one click. `POST /api/trainer/onboarding/complete` merges your answers with the measurements (your intent wins for goals and limits; the measured baselines win over any guess) and writes every field of the training profile.
* 📅 **Progression Built on a Month of Real Training**: Plan generation reads the last 30 days of *completed* training (Strava, with Garmin filling in sessions Strava never saw), and passes the coach per-week volume, per-activity typical and longest durations, plus hard minute ceilings: no single session may exceed the longest recent one by more than 20%, and weekly volume may not rise more than 10%. This is what stops a plan from jumping from a habitual 20-minute jog to an hour-long run — if the goal genuinely needs more, the coach lays out the build-up over several weeks instead.
* 🗣️ **Freja Knows Your Program in Ordinary Chat**: The PT panel no longer carries its own chat box — it was a second, weaker chat with a separate history and no tool access. Every chat turn injects the live program — active plan, this week's booked sessions with today's marked, active injuries and your real training load — into her system prompt from `GET /api/trainer/context`. She answers "hur ser dagens träningspass ut" from the actual schedule rather than depending on a tool call landing, and can no longer improvise a session that is nowhere in the plan.
* 🏋️ **Strength Progression**: Strength sessions carry a structured `exercises` block (name, sets, reps, target weight/RPE). Log completed loads in the HUD (`/api/trainer/strength/log`); the coach reads the latest load per exercise and applies progressive overload week to week.
* 📉 **Self-Updating Health Baselines**: The resting-HR, sleep and HRV baselines used for trend alerts recompute automatically from a rolling 28-day window after each Garmin sync (self-limited to a weekly cadence), so the deviation alerts stay accurate with zero manual upkeep. A manual `POST /api/trainer/baselines/refresh` is also available.
* 📈 **Trend & Adherence Charts**: The PT panel plots resting HR and HRV over a selectable 14/28/90-day window as dependency-free inline SVG sparklines — each with a dashed reference line for your stored baseline — plus a planned-vs-completed adherence bar. Served in one request by `GET /api/trainer/trends`. Days a device recorded nothing render as gaps, never as a dip to zero.
* 🩹 **Injury & Pain Log**: Track niggles over time (date, body area, severity 1–10, note) instead of a single free-text limitations field, via `/api/trainer/injuries`. Active entries are fed into plan generation, the daily check-in and the recovery optimizer, so affected sessions are automatically eased or swapped; resolving an entry keeps it as history but drops it out of the coach's prompts.
* ☀️ **Daily Check-in with Visible Briefing**: The PT panel's **CHECK IN** button (`POST /api/trainer/checkin`) *first* pulls the freshest data from Garmin, Strava and Withings — all three sync concurrently with a small recent-days window, capped so a stalled provider can't hold up the briefing, and every failure or missing credential is non-fatal (the check-in still briefs from whatever is stored). It then reads last night's Garmin/Withings snapshot, checks whether yesterday's session was completed on Strava, weighs in today's calendar and the weather, and asks the coach for a short Swedish morning briefing. If recovery warrants it and a session is booked today, F.R.E.J.A. re-times that session in the calendar automatically. The coach's briefing — previously generated but never shown — now renders as a card at the top of the **Briefing / Feedback** panel (formerly "Previous Recommendations"), with context badges for today's session, yesterday's completion, whether the session was auto-adjusted, and recent adherence, plus a data-freshness line reporting what each wearable sync did.
* 📤 **Plan Export (ICS / PDF)**: Take a saved plan out of Freja with `GET /api/trainer/plans/export?plan_id=…&format=ics|pdf`. The `.ics` file imports into any calendar app; the PDF is a printable summary. Both are generated by [plan_export.py](backend/services/plan_export.py) with no third-party dependency, and both schedule the plan exactly as the calendar booking does.
* 📸 **Instagram Social Publishing**: Link an Instagram Business/Creator account via Meta OAuth, then have F.R.E.J.A. publish photos or reels/videos, read the latest feed, and fetch or reply to post comments — all through the official Instagram Graph API.
* 🎨 **Accent Themes**: Swap between multiple cyberpunk neon color themes in real-time.
* 🎛️ **Terminal Console Log**: Displays diagnostic startup indicators, network transaction payloads, and audio/webcam links in a live feed terminal at the bottom-right.
* 📡 **Remote GitHub Updates**: Tell F.R.E.J.A. to "uppdatera dig" (or send it via Telegram) to pull the latest changes from GitHub and automatically restart.
* 🛠️ **Codex Self-Analysis**: Request a codebase review ("analysera din kod") to trigger codebase auditing, display summary findings, and generate a downloadable Markdown report.
* 🔒 **Encrypted & Masked Credentials**: Sensitive credentials (API keys, passwords, and tokens) are encrypted at rest in SQLite and masked (`••••••••`) when populated on the UI, preventing local plain-text leakage in browser `localStorage`.
* 💻 **Windows OS Automation**: Control the host computer natively (launch apps, open folders, launch URLs, run safe cmd/PowerShell commands) using the `run_windows_command` tool.
* 📡 **Client Activity Heartbeat**: Detects if the browser HUD client is active. You can ask the Telegram bot which computer the client is currently running on.

---

## 📂 Codebase Architecture

The application separates the client frontend from focused backend modules:

```
├── client/                     # Frontend Static Files (served at / and /client)
│   ├── index.html              # Unified HUD layout, panels, and control modals
│   ├── google_callback.html    # Cross-origin Google Calendar OAuth redirect handler
│   ├── style.css               # Glassmorphism grids, animations, and theme variables
│   ├── app.js                  # Browser-side UI orchestration and DOM bindings
│   ├── gemini.js               # AI client (Llama / Gemini proxy) & multimodal frame capture
│   ├── memory.js               # Mem0 integration and local memory fallback
│   ├── speech.js               # STT/TTS engine with full-duplex Barge-In interrupt
│   ├── camera.js               # Multi-camera & live Screen/Window sharing module
│   ├── diagnostics.js          # HUD diagnostics indicators
│   ├── sound.js                # Procedural Web Audio synthesizer & mic echo cancellation
│   ├── theme.js                # System theme switcher (Cyan, Amber, Crimson, Emerald + Light Mode)
│   ├── visualizer.js           # Living Dust Orb 3D & Arc Reactor visualizers
│   ├── models/                 # Locally bundled MediaPipe vision models
│   │   ├── hand_landmarker.task # 21-point 3D Hand Landmarker model
│   │   └── face_landmarker.task # 478-point 3D Face Landmarker model
│   └── js/                     # Modular UI & interaction controllers
│       ├── event-bus.js        # Decoupled Pub/Sub event bus & state manager
│       ├── ui-init.js          # UI initialization
│       ├── ui-events.js        # Event listener bindings & unified settings controller
│       ├── ui-tools.js         # Tool call & terminal log rendering
│       ├── ui-dashboards.js    # Dashboards & integrations controller
│       ├── window-drag.js      # Draggable HUD panels & modals with viewport clamping
│       ├── hand-control.js     # MediaPipe hand pointer, magnetic snap & closed-fist drag
│       ├── face-auth.js        # Biometric 3D face recognition & HUD Face Lock
│       └── workspace-web-panels.js # Visual Web Agent & Project Workspaces UI controller
├── server.py                   # Unified FastAPI server (serves HUD + API on port 8888)
├── start-freja.bat             # One-click Windows launcher & autostart script
├── backend/                    # Python Backend Application
│   ├── config.py               # Runtime paths and environment configuration (default port 8888)
│   ├── database.py             # SQLite schema initialization, encryption & tool permissions
│   ├── middleware/             # Backend middleware (CORS, Auth with localhost bypass)
│   ├── routes/                 # Domain-specific HTTP handlers (LLM, Optics, Web Agent, Projects, etc.)
│   └── services/               # LLM/Llama/OmniRoute clients, Web Agent, Project Manager & Tool Registry
└── tests/                      # Automated pytest regression suite
```

Backend routes are registered centrally but implemented in focused domain modules. This keeps the server entry point small and makes route behavior independently testable.

**Tool registry** — every AI tool is defined once in [tool_registry.py](backend/services/tool_registry.py) via an `@registry.register(...)` decorator that carries its Gemini declaration, permission key and executor together. The Gemini `functionDeclarations`, the permission-key map and the dispatch table are all *derived* from that single registry, so the three can no longer drift out of sync by hand. A tool's argument schema may be an explicit Gemini `parameters` dict or a Pydantic `args_schema` (auto-converted for Gemini via `clean_schema()`), and dispatch centralises arg hygiene — dropping empty values so defaults apply and returning a short, retryable validation error for bad input.

**Permission gateway** — the HUD's tool gateway in [ui-tools.js](client/js/ui-tools.js) reads the callable tool set from `GET /api/tools/metadata`, which the backend derives from the same registry. It used to keep its own hand-written whitelist of tool → permission key and refuse anything absent from it, so a tool added to the registry but forgotten in the client was unreachable from the web UI even though the backend could run it (this is what made `get_trainer_workouts` and the Instagram tools fail). The client map now holds display labels only; permission enforcement stays server-side in `is_tool_execution_authorized`.

**HUD proxy timeouts** — [run_client.py](run_client.py) proxies `/api/` to the backend, so its timeout silently caps how long any HUD request may take. Ordinary reads keep a short 30s limit (a dead backend should be noticed fast), while model-backed paths — onboarding, plan generation, the check-in, the optimizer, chat and tool execution — get 300s, comfortably longer than the backend's own `GEMINI_TIMEOUT_SECONDS`. A flat 30s used to cut Gemini off mid-generation and report "Bad Gateway", which pointed at the wrong component entirely; onboarding, which analyses 90 days of data first, could never finish. Proxy failures now answer with a FastAPI-shaped `{"detail": …}` body so the HUD shows the real reason instead of a bare status code.

**Plan booking anchor** — a plan's `day` field is a Swedish weekday name that booking turns into an absolute offset from the start date (Måndag = 0), so the start date must *be* a Monday. Generating a plan used to auto-book it from today, shifting every session by today's weekday — a Wednesday generation put "Måndag" on Wednesday. Auto-booking now anchors on `_current_week_monday()` and skips sessions that would land before today; an explicitly requested start date (`POST /api/trainer/plans/book`) is still honoured in full.

**Plan export** — [plan_export.py](backend/services/plan_export.py) turns a stored plan into an `.ics` calendar or a printable PDF without pulling in a PDF or calendar library: the ICS writer handles RFC 5545 escaping and 75-octet line folding, and the PDF is assembled object by object with its own xref table. The Swedish weekday→offset map lives there and is imported by the calendar booking, so an exported plan and a booked plan always land on the same dates.

**Shared HTTP client** — outbound calls reuse a single process-wide `httpx.AsyncClient` from [http_client.py](backend/services/http_client.py) (`async with shared_client() as client:`) instead of building a fresh connection pool per request, so keep-alive is preserved. It is disposed once on shutdown.

**Truncation handling** — the HUD's Gemini loop inspects `finishReason`; a `MAX_TOKENS` stop now appends a visible "response truncated" notice instead of silently cutting the answer off mid-sentence.

### 🌍 Language Convention

**All source text is English. Freja's reply language is one setting.**

Comments, docstrings, log lines, exception messages, HTTP error details, Gemini tool descriptions, and every piece of UI copy in the HUD and admin panel are written in English. Which language Freja *answers* in is the `freja_reply_language` setting (Settings → *Freja's reply language*; English by default, Swedish selectable). Every surface reads it: the HUD via [gemini.js](client/gemini.js), and the backend prompts via [reply_language.py](backend/services/reply_language.py) — never via a hard-coded "answer in …" sentence. Those prompts live in [gemini.js](client/gemini.js) (HUD), [telegram_service.py](backend/services/telegram_service.py) (Telegram bot), [trainer.py](backend/routes/trainer.py) (coach), [learning_service.py](backend/services/learning_service.py), and [codex_service.py](backend/services/codex_service.py) (audit report). Each is English prose containing an explicit "answer in Swedish" instruction.

Some Swedish is deliberately kept because translating it would change behavior. It is commented in place; the categories are:

| Category | Example | Why it stays |
| --- | --- | --- |
| Text Freja speaks or writes to the user | `speech.speak("Nedladdningen ... är klar")` | It *is* Freja's Swedish answer. |
| Keywords matched against user speech | `includes("avbryt")`, vision keywords in [app.js](client/app.js) | The user speaks Swedish; translating breaks voice control. |
| Values persisted in the database | `Löpning`, `Styrketräning`, `Övertränad` | Shown in the HUD and matched by pace/recovery logic. Changing them needs a data migration. |
| Weekday names in generated plans | `Måndag` … `Söndag` | `book_plan_to_calendar` parses them back into dates. |

When adding code, follow the same rule: write it in English, and if you need Freja to say something in Swedish, put that instruction in the prompt rather than in the code.

### Running Tests

Run backend regression tests with:

```bash
pytest -v tests
```

---

## 🔒 Codex Sandbox (AI Code Execution)

F.R.E.J.A.'s Codex tools can run AI-generated Python code and shell commands. How isolated that execution is depends on the `FREJA_CODEX_SANDBOX` environment variable:

* **`auto`** (default): Runs code inside a throwaway Docker container (no network, read-only root filesystem, capped memory/CPU/processes) if Docker is installed. Without Docker, only Python runs locally (imports limited to an allowlist of computation/text modules); shell commands are refused.
* **`docker`**: Always requires Docker; execution fails if the Docker daemon is unavailable.
* **`local`**: Runs Python and shell commands directly on the host. Isolation then relies solely on AST/blocklist validation plus POSIX resource limits — **notably weaker**, and on Windows the resource limits are unavailable entirely. Installing Docker is strongly recommended.

`codex_run_and_fix` only accepts `pytest ...`, `python -m pytest ...` or `python <file.py>` (paths inside the project, a fixed set of safe pytest flags), and runs it without a shell. The OmniRoute coding fallback needs `freja_omniroute_api_key` in Settings or the `OMNIROUTE_API_KEY` environment variable; there is no built-in key.

The container image defaults to `python:3.12-alpine` and can be overridden with `FREJA_CODEX_DOCKER_IMAGE`. Every Codex execution (code, git operations, auto-fixes) is recorded in the `codex_audit_log` table in the SQLite database. The `codex_run_and_fix` tool always writes a `.codex_backup` copy of the target file before letting the AI rewrite it, and `git push` always requires a fresh confirmation in the UI — it can never be permanently allowed.

---

## 🛠️ Troubleshooting & Tips

* **Webcam Streams Fail / Overconstrained Error**:
  - We have implemented soft constraints using `ideal` specifications to eliminate the browser `OverconstrainedError`. If your camera does not initialize, check your browser's address bar to ensure camera permissions have been granted.
* **Microphone Disconnects or Pauses**:
  - Some browsers suspend microphonic listeners if the tab remains inactive in the background. Simply click the microphone button on the HUD to reconnect the interface.
* **Ollama answers are extremely slow (tens of seconds)**:
  - Check `curl -s http://<ollama-host>:11434/api/ps`. If `size_vram` is `0`, the model is running on the CPU, which costs 15–20×. Run `bash scripts/diagnose-ollama.sh` on that machine — see [AI Providers](#-ai-providers--google-gemini-and-self-hosted-ollama).
* **The AI PROVIDER card shows a red light**:
  - Hover it: the tooltip carries the reason from the backend's own probe (server unreachable, model not installed on the server, no API key, key rejected). The same reason is in Freja's system prompt, so you can also just ask her.
* **The chat replies "Gemini API key is not configured" although you run Ollama only**:
  - Fixed in `backend/routes/gemini_proxy.py`; make sure the backend is up to date via **PULL FROM GITHUB & RESTART** in the portal.
