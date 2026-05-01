# LocalBuddy AI (Guide)

> **Voice-first private AI assistant that runs entirely on your computer — knows your machine, controls your devices, and never leaves your local network.**

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-green)](https://fastapi.tiangolo.com)
[![License](https://img.shields.io/badge/License-MIT-yellow)](LICENSE)
[![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey)](#installation)

**Guide** is a background desktop assistant that runs on your own machine at `127.0.0.1:8000`. Wake it with **"hey guide"**, ask it anything by voice or text, and approve sensitive actions by saying **yes** or **no**. It scans your PC, indexes your project files into vector memory, records workflows, controls browsers and the terminal, bridges your phone over LAN, and self-improves — all with explicit permission and a full tamper-evident audit log.

---

## Table of Contents

- [Core Principles](#core-principles)
- [Quick Start](#quick-start)
- [Installation](#installation)
- [Running Modes](#running-modes)
- [Voice System](#voice-system)
- [Features & Functionality](#features--functionality)
  - [System Scanner](#-system-scanner)
  - [Memory Engine](#-memory-engine)
  - [Core Agent Loop](#-core-agent-loop)
  - [Terminal Agent](#-terminal-agent)
  - [Browser Agent](#-browser-agent)
  - [Desktop Agent](#-desktop-agent)
  - [Windows Agent](#-windows-agent)
  - [Background Agent](#-background-agent)
  - [Phone Bridge](#-phone-bridge)
  - [Device Bridge & Peer Network](#-device-bridge--peer-network)
  - [Security & Permissions](#-security--permissions)
  - [Self-Improvement](#-self-improvement)
  - [Dashboard & UI](#-dashboard--ui)
- [Module Reference](#module-reference)
- [API Reference](#api-reference)
- [Configuration](#configuration)
- [Permission Levels](#permission-levels)
- [Hard Rules](#hard-rules)
- [Data Storage](#data-storage)
- [Requirements](#requirements)
- [TODO / Roadmap](#todo--roadmap)

---

## Core Principles

1. **Stop wins always.** Click Stop, say "stop" / "guide stop" / "emergency stop" — all automation halts immediately, no AI required.
2. **Voice-driven permissions.** Sensitive actions ask aloud; you say yes or no, or click the on-screen overlay.
3. **Audit everything.** Every sensitive action logged to `data/audit_logs/audit-YYYY-MM-DD.jsonl` with timestamps and results.
4. **Local-first.** Runs at `127.0.0.1:8000`. Phone bridge, device pairing, and peer-to-peer are LAN-only. No data leaves your machine by default.
5. **Full-access by default / Safe mode optional.** In full-access mode all tools are available (default). Flip `SAFE_MODE=true` to gate each capability level individually with voice + UI approval.

---

## Quick Start

```bat
install.bat
start.bat
```

Open **http://127.0.0.1:8000** — Guide greets you and asks which mode to run in (Head or Headless). That's it.

---

## Installation

### Windows (recommended)

```bat
install.bat
```

This script:
1. Creates a `.venv` virtual environment
2. Installs `requirements.txt` (core packages)
3. Optionally installs `requirements-optional.txt` (voice, Playwright, desktop control)
4. Optionally installs Playwright Chromium browser
5. Creates a `.env` file from `.env.example` if not present

### Manual

```bash
python -m venv .venv
.venv\Scripts\activate       # Windows
# or
source .venv/bin/activate    # macOS / Linux

pip install -r requirements.txt
# for full features:
pip install -r requirements-optional.txt
playwright install chromium
```

### Environment Variables

Create a `.env` file in the project root (copy from `.env.example`):

```env
# AI Provider — choose one
AI_PROVIDER=openai               # or "ollama" for fully offline

# OpenAI (recommended for best tool-calling)
OPENAI_API_KEY=<your-key-here>
OPENAI_MODEL=gpt-4o
OPENAI_MINI_MODEL=gpt-4o-mini

# Ollama (fully offline / free)
OLLAMA_HOST=http://localhost:11434
OLLAMA_MODEL=gemma3:4b

# Voice
STT_PROVIDER=openai              # "openai" (Whisper) or "local" (openai-whisper)
TTS_PROVIDER=openai              # "openai" or "local" (pyttsx3)
VOICE_TTS_VOICE=nova

# Optional alternative providers
# ANTHROPIC_API_KEY=<your-key-here>
# GROQ_API_KEY=<your-key-here>
```

> **Security note:** Never commit your `.env` file. It is listed in `.gitignore`. Replace `<your-key-here>` with your actual API key only in your local copy. Actual keys must never appear in version control.

---

## Running Modes

| Command | Mode | Browser | Tray | Terminal UI | Use Case |
|---------|------|---------|------|-------------|----------|
| `start.bat` | Head | Auto-opens | Yes | No | Normal use, watch automation live |
| `start-headless.bat` | Headless | No | No | No | Server / quiet background |
| `tui.bat` | TUI | No | No | Animated | Terminal-native workflow |
| `python main.py --help` | — | — | — | — | See all CLI flags |

### CLI Flags

```
python main.py
  --host HOST               Server bind address (default from config)
  --port PORT               Server port (default 8000)
  --no-tray                 Skip system tray icon
  --no-browser              Don't auto-open browser on start
  --tui                     Launch animated terminal UI alongside server
  --tui-only                Connect TUI to already-running server
  --log-level LEVEL         debug | info | warning | error | critical
```

---

## Voice System

### Wake Phrases (any of these wakes Guide)

- "hey guide" · "guide" · "ok guide" · "hi guide"

### Emergency Stop Phrases (no AI needed — regex-matched first)

- "stop" · "pause" · "guide stop" · "hey guide stop"
- "emergency stop" · "cancel task" · "disable automation" · "safe mode"

### Example Voice Commands

| You say | What happens |
|---------|--------------|
| "scan my computer" | Runs full system scan |
| "open Chrome and go to GitHub" | Browser agent navigates |
| "run git status in the terminal" | Terminal agent proposes + runs |
| "start recording my workflow" | Workflow recorder starts |
| "switch to headless mode" | Changes operating mode |
| "pair my phone" | Opens phone bridge QR page |
| "what apps are installed?" | Returns installed app list from memory |
| "improve the terminal agent" | Self-improvement wizard opens |

Replies are spoken back automatically (disable in Settings).

---

## Features & Functionality

### System Scanner

**Module:** `system_scanner/`

Scans the host machine and builds a full picture of the environment.

| Function | Description |
|----------|-------------|
| `scanner.scan_async()` | Full async PC scan (hardware, OS, drives, apps, GPU, dev tools) |
| `scanner._hardware()` | CPU model, core count, RAM total/available, architecture |
| `scanner._os_info()` | OS name, version, kernel, hostname, username, uptime |
| `scanner._drives()` | Drive letters/paths, total/used/free space per drive |
| `scanner._installed_apps_windows()` | Start Menu + Registry scan for installed programs |
| `scanner._installed_apps_mac()` | macOS /Applications folder scan |
| `scanner._installed_apps_linux()` | .desktop file scan |
| `scanner._gpu()` | GPU name + VRAM via WMI / nvidia-smi |
| `scanner._network()` | All network interfaces + primary IP |
| `scanner._dev_tools()` | Detects: git, python, node, docker, ollama, ffmpeg, adb, ssh, curl, code |
| `scanner._top_processes()` | Top 20 running processes by CPU usage |
| `file_indexer.index_folder(path)` | Embed all files in a folder into ChromaDB vector store |
| `file_indexer.search_files(query)` | Semantic search over indexed project files |

Results saved to `data/system_info.json`, the knowledge graph, and vector memory automatically.

---

### Memory Engine

**Module:** `memory_engine/`

Three-tier memory: relational (SQLite), semantic (ChromaDB), and graph (NetworkX).

| Class / Function | Description |
|------------------|-------------|
| `MemoryRouter` | Unified API — routes reads/writes to the right store |
| `MemoryRouter.save(text, metadata)` | Save a fact to all three stores |
| `MemoryRouter.search(query, k)` | Semantic search across vector + graph |
| `MemoryRouter.get_context(session_id)` | Retrieve conversation context for a session |
| `SQLiteMemory` | Persistent relational store |
| `SQLiteMemory.add_message(session_id, role, content)` | Append a chat message |
| `SQLiteMemory.get_history(session_id, limit)` | Load conversation history |
| `SQLiteMemory.save_workflow(workflow)` | Persist a recorded workflow |
| `SQLiteMemory.log_improvement(improvement)` | Log a self-improvement attempt |
| `VectorMemory` | ChromaDB wrapper for semantic embedding + retrieval |
| `VectorMemory.add(text, metadata)` | Embed and store a document |
| `VectorMemory.search(query, k)` | Top-k semantic similarity search |
| `VectorMemory.delete(ids)` | Remove documents by ID |
| `GraphMemory` | NetworkX knowledge graph with JSON persistence |
| `GraphMemory.add_entity(name, type, attrs)` | Add a node (person, app, file, device, capability, etc.) |
| `GraphMemory.add_relation(src, dst, rel)` | Add a labelled directed edge |
| `GraphMemory.query(entity)` | Return node attributes + all edges |
| `GraphMemory.find_path(src, dst)` | Shortest path between two entities |
| `GraphMemory.save()` / `load()` | Persist to / restore from `data/graph/knowledge_graph.json` |
| `WorkflowMemory` | Store, retrieve, and replay recorded workflows |
| `entity_extractor.extract(text)` | Pull named entities (people, apps, files, URLs) from text |

---

### Core Agent Loop

**Module:** `backend/core_agent.py`

Manus-style guided automation: observe → retrieve → plan → check → execute → verify → memorise → repeat.

| Class / Function | Description |
|------------------|-------------|
| `CoreAgent` | Main agent class, owns the tool registry and LLM loop |
| `CoreAgent.run(task, session_id)` | Execute an agent task end-to-end |
| `CoreAgent.observe()` | Gather current app state and last voice input |
| `CoreAgent.retrieve(query)` | Semantic + graph memory lookup for context |
| `CoreAgent.plan(obs, context)` | Call LLM with tool schema, get next action |
| `CoreAgent.execute(tool, args)` | Dispatch a tool call |
| `CoreAgent.verify(result)` | Check that the action succeeded |
| `CoreAgent.save_memory(fact)` | Write result to all memory stores |
| `CoreAgent.stop()` | Honour emergency stop flag — aborts current task |
| `get_agent()` | FastAPI dependency — returns singleton CoreAgent |

**Available LLM Tools (function calls the agent can invoke):**

| Tool | Permission Level | Description |
|------|-----------------|-------------|
| `memory_search` | 0 | Query vector + graph memory |
| `system_info` | 0 | Return hardware/OS details |
| `list_installed_apps` | 0 | Return installed app list |
| `list_workflows` | 0 | List saved workflows |
| `set_operating_mode` | 0 | Switch head / headless |
| `request_voice_permission` | 0 | Ask user yes/no by voice |
| `kg_add` | 1 | Add entity to knowledge graph |
| `kg_link` | 1 | Add relation to knowledge graph |
| `index_project_files` | 1 | Embed folder contents into vector store |
| `browser_navigate` | 3 | Navigate to URL + inspect DOM |
| `browser_click` | 3 | Click element on page |
| `browser_fill` | 3 | Fill form field |
| `desktop_click` | 4 | Click screen coordinates |
| `desktop_type` | 4 | Type text at cursor |
| `desktop_hotkey` | 4 | Send keyboard shortcut |
| `launch_app` | 4 | Open application by name |
| `ui_inspect` | 4 | Inspect UI element tree |
| `ui_action` | 4 | Perform Windows UI automation action |
| `terminal_propose` | 5 | Propose shell command (shows policy rating) |
| `terminal_run_safe` | 5 | Run a pre-approved safe command |
| `network_scan_lan` | 8 | Discover LAN devices via mDNS + port scan |
| `network_connect` | 8 | Connect to device (SSH, RDP, HTTP) |
| `self_improve` | 9 | Propose a code patch for a source file |
| `self_improve_auto` | 9 | Auto-apply a patch after backup + approval |

---

### Terminal Agent

**Module:** `terminal_agent/`

Safe shell execution with command policy rating and AI output summarization.

| Function | Description |
|----------|-------------|
| `shell_runner.run(cmd, cwd, timeout)` | Execute a shell command, capture stdout/stderr |
| `shell_runner.run_async(cmd)` | Non-blocking async execution |
| `command_policy.categorize(cmd)` | Returns `safe` / `review` / `dangerous` |
| `command_policy.explain(cmd)` | Human-readable explanation of what the command does |
| `command_policy.is_blocked(cmd)` | True for absolutely blocked commands (rm -rf /, format, etc.) |
| `output_summarizer.summarize(output)` | LLM one-line summary of long terminal output |
| `output_summarizer.extract_errors(output)` | Pull error lines from raw output |

**Policy categories:**
- `safe` — read-only queries (`ls`, `git status`, `python --version`)
- `review` — state-modifying but reversible (`pip install`, `npm install`, `git commit`)
- `dangerous` — destructive or privileged (`rm`, `sudo`, `format`, registry edits)

---

### Browser Agent

**Module:** `browser_agent/`

Playwright-powered browser automation with DOM inspection and HTTP fallback.

| Class / Function | Description |
|------------------|-------------|
| `BrowserAgent` | Manages Playwright browser instance lifecycle |
| `BrowserAgent.start()` / `stop()` | Launch / close Chromium |
| `BrowserAgent.navigate(url)` | Go to a URL, return page title + text |
| `BrowserAgent.inspect(selector)` | Return element details (tag, text, attributes) |
| `BrowserAgent.click(selector)` | Click element by CSS selector or text |
| `BrowserAgent.fill(selector, text)` | Type into input field |
| `BrowserAgent.screenshot()` | Capture full-page screenshot |
| `BrowserAgent.evaluate(js)` | Execute JavaScript on the current page |
| `BrowserAgent.get_links()` | Return all href links on current page |
| `BrowserAgent.http_get(url)` | Fallback HTTP fetch via httpx (no JS rendering) |

---

### Desktop Agent

**Module:** `desktop_agent/`

Mouse, keyboard, and hotkey control via pyautogui.

| Function | Description |
|----------|-------------|
| `desktop_controller.open_app(name)` | Launch application by name (cross-platform) |
| `desktop_controller.click(x, y)` | Left-click screen coordinates |
| `desktop_controller.double_click(x, y)` | Double-click coordinates |
| `desktop_controller.right_click(x, y)` | Right-click coordinates |
| `desktop_controller.type_text(text)` | Type a string at current focus |
| `desktop_controller.hotkey(*keys)` | Send key combination (e.g. ctrl+c) |
| `desktop_controller.screenshot()` | Capture screen via mss |
| `desktop_controller.get_mouse_pos()` | Return current cursor coordinates |
| `desktop_controller.move_to(x, y)` | Move cursor without clicking |
| `desktop_controller.scroll(x, y, amount)` | Scroll at coordinates |

---

### Windows Agent

**Module:** `windows_agent/`

Windows-specific UI automation via pywinauto + UIA COM interfaces.

| Function | Description |
|----------|-------------|
| `list_installed_apps()` | Registry-based installed program enumeration |
| `launch_app(name)` | Find and launch app by display name |
| `ui_inspect(handle)` | Return UIA element tree for a window |
| `ui_action(handle, action, target)` | Click / type / select a UI control by automation ID or name |
| `get_active_window()` | Return title + handle of focused window |
| `list_windows()` | Enumerate all open windows |

---

### Background Agent

**Module:** `background_agent/`

Passive observation: app tracking, input recording, workflow capture, screenshots.

| Class / Function | Description |
|------------------|-------------|
| `BackgroundAgent` | Orchestrator — starts/stops all sub-services |
| `AppTracker` | Polls foreground window every second, logs app switches to SQLite |
| `AppTracker.get_recent_apps(n)` | Return last N apps used |
| `AppTracker.get_app_usage_stats()` | Time-per-app summary |
| `InputRecorder` | Records mouse clicks + keyboard events via pynput |
| `InputRecorder.start()` / `stop()` | Begin / end recording |
| `InputRecorder.get_events()` | Return list of recorded input events |
| `InputRecorder.mask_sensitive()` | Replace typed text in sensitive fields with [MASKED_SENSITIVE_INPUT] |
| `ScreenshotService` | Capture screenshots at workflow step boundaries |
| `ScreenshotService.capture(label)` | Save labelled screenshot to `data/screenshots/` |
| `ScreenshotService.get_latest()` | Return path of most recent screenshot |
| `WorkflowRecorder` | Converts input events + screenshots into replayable workflow JSON |
| `WorkflowRecorder.start_recording(name)` | Begin a named workflow capture |
| `WorkflowRecorder.stop_recording()` | Finalise and save workflow to `data/workflows/` |
| `WorkflowRecorder.replay(workflow_id)` | Replay a saved workflow via desktop agent |

---

### Phone Bridge

**Module:** `phone_bridge/`

No-app-needed phone pairing over LAN using QR codes and WebSockets.

| Class / Function | Description |
|------------------|-------------|
| `PhoneBridge` | Manages token issuance and WebSocket sessions |
| `PhoneBridge.new_token()` | Generate one-time 10-minute pairing token |
| `PhoneBridge.info()` | Return LAN IP + port for QR code generation |
| `PhoneBridge.handle(ws, token)` | WebSocket handler: chat relay, file upload, clipboard sync |
| `PhoneBridge.list_sessions()` | Return active phone sessions |
| `PhoneBridge.get_transfers()` | Files uploaded from phone in this session |

**How it works:**
1. Open the **Phone** tab in the dashboard — QR code shown (one-time token, 10 min TTL)
2. Scan QR with your phone camera — browser opens `/phone?token=...`
3. Chat, upload files (chunked), sync clipboard — all over local WebSocket
4. Files land in `data/phone_sessions/`, transfers logged to SQLite
5. No app to install. Local network only.

---

### Device Bridge & Peer Network

**Module:** `device_bridge/`

Discover, pair, and communicate with devices and other Guide instances on the LAN.

| Class / Function | Description |
|------------------|-------------|
| `DiscoveryManager` | mDNS browser + port scanner for LAN device discovery |
| `DiscoveryManager.scan()` | Discover all devices (mDNS + port scan) |
| `DiscoveryManager.classify(device)` | Label device: Raspberry Pi, Ollama host, printer, router, etc. |
| `DiscoveryManager.get_connections(device)` | Return available connection paths (SSH, HTTP, RDP, Ollama, Guide peer) |
| `NetworkScanner.scan_ports(host)` | Port scan common ports (22, 80, 443, 445, 3389, 8000, 8080, 11434, etc.) |
| `NetworkScanner.scan_bluetooth()` | BLE device discovery via bleak |
| `PeerNetwork` | Peer-to-peer Guide instance network |
| `PeerNetwork.advertise()` | Broadcast this Guide on _guide._tcp.local. via mDNS |
| `PeerNetwork.discover_peers()` | Find other Guide instances on LAN |
| `PeerNetwork.initiate_pairing(peer_ip)` | Start 6-digit code exchange (5 min TTL) |
| `PeerNetwork.confirm_pairing(code)` | Complete pairing, receive bearer token |
| `PeerNetwork.send_command(peer_id, cmd)` | Forward chat / terminal / scan command to peer |
| `PeerNetwork.list_peers()` | Return all paired peers from `data/peers.json` |

---

### Security & Permissions

**Module:** `security/`

Multi-layer security: policy engine, audit log, emergency stop, voice gate, encryption.

| Class / Function | Description |
|------------------|-------------|
| `PermissionManager` | Persistent permission store (`data/permissions.json`) |
| `PermissionManager.grant(level, duration)` | Grant a permission level (logged to audit trail) |
| `PermissionManager.revoke(level)` | Revoke a permission level |
| `PermissionManager.check(level)` | Returns True if level is currently granted |
| `AuditLog` | JSONL audit trail, one file per calendar day |
| `AuditLog.log(actor, action, details, level, approved, result)` | Write one audit entry |
| `AuditLog.tail(n)` | Return last n entries |
| `AuditLog.search(query, date)` | Filter entries by keyword or date |
| `emergency_stop.trigger()` | Set global stop flag (thread-safe) |
| `emergency_stop.clear()` | Resume from stopped state |
| `emergency_stop.is_stopped()` | Poll flag — checked at every agent step |
| `ApprovalGate` | Queues pending sensitive actions for user approval |
| `ApprovalGate.request(action, details)` | Enqueue an approval request, returns a future |
| `ApprovalGate.approve(request_id)` | User approves — future resolves |
| `ApprovalGate.reject(request_id)` | User rejects — future raises |
| `ApprovalGate.pending()` | List all unresolved requests |
| `PolicyEngine` | Evaluates whether an action is allowed given current mode + permissions |
| `PolicyEngine.evaluate(action, context)` | Returns allow / deny / needs_approval |
| `PolicyEngine.is_blocked(cmd)` | Checks against hard-blocked command patterns |
| `VoiceGate` | Speaks approval requests aloud and waits for yes/no |
| `VoiceGate.ask(prompt)` | TTS prompt + STT yes/no — returns bool future |
| `Encryption` | Fernet symmetric encryption for secret fields |
| `Encryption.encrypt(data)` | Encrypt bytes/string |
| `Encryption.decrypt(token)` | Decrypt bytes/string |

**Actions that always require explicit approval (in safe mode):**

Submit form · Delete file · Move large folder · Run terminal command · Install package · Modify source code · Send email · Transfer private files · Connect phone · Access contacts · Access browser profile or credentials · Upload data externally

---

### Self-Improvement

**Module:** `self_improvement/`

AI-generated code patches with approval workflow, backup, and rollback.

| Class / Function | Description |
|------------------|-------------|
| `CapabilityRegistry` | Tracks all agent capabilities and their implementation status |
| `CapabilityRegistry.register(name, module, status)` | Add or update a capability entry |
| `CapabilityRegistry.list_all()` | Return full capability table |
| `CapabilityRegistry.detect_gaps()` | Find capabilities marked as incomplete or missing |
| `PatchGenerator` | Generates, validates, and applies code patches |
| `PatchGenerator.propose(file_path, description)` | Ask LLM to generate improved version of a file |
| `PatchGenerator.validate(patch)` | Python compile() syntax check before presenting to user |
| `PatchGenerator.diff(original, patched)` | Generate unified diff for review UI |
| `PatchGenerator.apply(patch_id)` | Backup original, write patched file, log to SQLite |
| `PatchGenerator.rollback(patch_id)` | Restore file from backup |
| `PatchGenerator.auto_apply(file, description)` | Propose + validate + apply in one step (requires Level 9) |

---

### Dashboard & UI

**Module:** `desktop_ui/`

Web dashboard, system tray, phone portal, and animated TUI.

| Component | Description |
|-----------|-------------|
| `TrayApp` | pystray system tray icon with quick-access menu (Open, Stop, Quit) |
| `GuideTUI` | Textual-based animated terminal UI (chat + status panels) |
| `index.html` / `app.js` | Main web dashboard |
| `phone.html` | Mobile phone portal (chat relay, file upload, clipboard) |
| Dashboard tabs | Chat, Projects, Phone, Devices, Self-Improve, Settings, Audit Log |
| `WSManager` | FastAPI WebSocket broadcaster — pushes live events to all open tabs |
| `WSManager.broadcast(event, data)` | Send event to all connected browser clients |
| `WSManager.send_to(client_id, data)` | Send to a specific connected tab |

---

## Module Reference

```
localbuddy-ai/
├── main.py                    # Entry point, CLI argument parsing, server startup
├── backend/
│   ├── config.py              # Settings (pydantic BaseSettings, .env loader)
│   ├── core_agent.py          # Manus-style agent loop + tool registry
│   ├── health.py              # /api/health endpoint
│   ├── main.py                # FastAPI app factory (create_app)
│   ├── mode_service.py        # Head/headless/TUI mode manager
│   ├── startup.py             # App lifespan: init memory, scanner, voice, mDNS
│   └── websocket_manager.py   # Live event broadcaster
├── security/
│   ├── approval_gate.py       # Async approval queue
│   ├── audit_log.py           # JSONL audit trail
│   ├── emergency_stop.py      # Global thread-safe stop flag
│   ├── encryption.py          # Fernet encryption wrapper
│   ├── permissions.py         # Persistent permission grants
│   ├── policy_engine.py       # Action evaluation (allow/deny/approve)
│   └── voice_gate.py          # Voice yes/no approval
├── memory_engine/
│   ├── memory_router.py       # Unified read/write API
│   ├── sqlite_memory.py       # Relational store (messages, workflows, etc.)
│   ├── vector_memory.py       # ChromaDB semantic store
│   ├── graph_memory.py        # NetworkX knowledge graph
│   ├── workflow_memory.py     # Workflow persistence helpers
│   └── entity_extractor.py    # Named entity extraction from text
├── background_agent/
│   ├── agent_service.py       # Orchestrator for background services
│   ├── app_tracker.py         # Foreground window monitor
│   ├── input_recorder.py      # Mouse + keyboard recorder
│   ├── screenshot_service.py  # Screenshot capture service
│   └── workflow_recorder.py   # Input events to replayable workflow
├── voice_agent/
│   ├── stt.py                 # Speech-to-text (Whisper / local)
│   ├── voice_commands.py      # Command router + stop detection
│   ├── voice_dialog.py        # Multi-turn spoken dialog
│   ├── voice_loop.py          # Continuous mic listen loop
│   └── wake_word.py           # Wake phrase detection
├── terminal_agent/
│   ├── command_policy.py      # safe / review / dangerous classification
│   ├── output_summarizer.py   # LLM-powered output summarisation
│   └── shell_runner.py        # Subprocess execution wrapper
├── browser_agent/
│   └── playwright_controller.py  # Chromium automation + HTTP fallback
├── desktop_agent/
│   └── desktop_controller.py  # pyautogui mouse/keyboard/hotkey
├── windows_agent/
│   └── __init__.py            # pywinauto Windows UIA automation
├── phone_bridge/
│   └── bridge_server.py       # QR token + WebSocket phone handler
├── device_bridge/
│   ├── discovery_manager.py   # mDNS + port scan device discovery
│   ├── network_scanner.py     # TCP port scanner + BLE scanner
│   └── peer_network.py        # Guide-to-Guide peer pairing
├── self_improvement/
│   ├── capability_registry.py # Capability tracking table
│   └── patch_generator.py     # AI patch propose/validate/apply/rollback
├── system_scanner/
│   ├── scanner.py             # Full PC scan (hardware, OS, apps, GPU)
│   └── file_indexer.py        # Project file embedding into ChromaDB
└── desktop_ui/
    ├── tray_app.py            # pystray system tray
    ├── tui_app.py             # Textual terminal UI
    └── static/
        ├── index.html         # Web dashboard
        ├── app.js             # Dashboard frontend logic
        └── phone.html         # Phone portal page
```

---

## API Reference

Full interactive docs at **http://127.0.0.1:8000/api/docs** (Swagger UI)

### Chat & Control

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/chat/message` | Send a message to the agent |
| `GET` | `/api/chat/history` | Load conversation history |
| `POST` | `/api/stop` | Trigger emergency stop |
| `POST` | `/api/resume` | Clear stop flag and resume |
| `GET` | `/api/health` | Server health check |
| `WS` | `/api/ws` | Live event stream (dashboard) |

### Terminal

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/terminal/propose` | Propose a command (returns policy rating) |
| `POST` | `/api/terminal/run` | Execute a proposed command |

### Browser

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/browser/navigate` | Navigate to URL |
| `POST` | `/api/browser/action` | Click, fill, evaluate JS |

### Recording & Workflows

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/recording/start` | Begin workflow recording |
| `POST` | `/api/recording/stop` | End recording, save workflow |
| `GET` | `/api/workflows` | List saved workflows |
| `POST` | `/api/workflows/{id}/replay` | Replay a workflow |

### System & Memory

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/system/scan` | Trigger full PC scan |
| `GET` | `/api/system/info` | Return last scan results |
| `POST` | `/api/memory/index` | Index a folder into vector store |
| `GET` | `/api/memory/search` | Semantic search over memory |

### Devices & Phone

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/devices/discover` | Discover LAN devices |
| `GET` | `/api/devices/peers` | List paired Guide peers |
| `POST` | `/api/devices/pair` | Initiate peer pairing |
| `GET` | `/api/phone/token` | Issue one-time phone token |
| `GET` | `/api/phone/qr` | QR code image for phone pairing |
| `WS` | `/api/phone/ws?token=...` | Phone WebSocket session |

### Self-Improvement

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/improvements/propose` | Propose a patch for a file |
| `GET` | `/api/improvements` | List all improvement proposals |
| `POST` | `/api/improvements/{id}/approve` | Approve and apply a patch |
| `POST` | `/api/improvements/{id}/rollback` | Restore from backup |

### Security & Audit

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/audit/tail` | Last N audit log entries |
| `GET` | `/api/audit/search` | Filter audit log by keyword/date |
| `GET` | `/api/permissions` | Current permission grants |
| `POST` | `/api/permissions/grant` | Grant a permission level |
| `POST` | `/api/permissions/revoke` | Revoke a permission level |
| `GET` | `/api/approvals/pending` | Pending approval requests |
| `POST` | `/api/approvals/{id}/approve` | Approve a pending action |
| `POST` | `/api/approvals/{id}/reject` | Reject a pending action |

---

## Configuration

All settings live in `.env`. Key options:

```env
# AI
AI_PROVIDER=openai             # "openai" | "ollama"
OPENAI_MODEL=gpt-4o
OPENAI_MINI_MODEL=gpt-4o-mini
OLLAMA_HOST=http://localhost:11434
OLLAMA_MODEL=gemma3:4b

# Voice
STT_PROVIDER=openai
TTS_PROVIDER=openai
VOICE_WAKE_WORD_ENABLED=true
VOICE_WAKE_PHRASE=hey guide
VOICE_WAKE_PHRASES=hey guide,guide,ok guide,hi guide
VOICE_TTS_VOICE=nova           # alloy | echo | fable | onyx | nova | shimmer
VOICE_AUTO_SPEAK_REPLIES=true

# Memory
EMBEDDING_PROVIDER=openai      # "openai" | "local" (sentence-transformers)
VECTOR_DB=chromadb
GRAPH_DB=networkx

# Behaviour
SAFE_MODE=false                # true = per-capability gating + voice approval
FULL_ACCESS=true
START_ON_BOOT=false
BACKGROUND_RECORDING=false

# Server
LOCALBUDDY_HOST=0.0.0.0
LOCALBUDDY_PORT=8000

# Data
DATA_DIR=./data
```

---

## Permission Levels

| Level | Name | What it unlocks |
|-------|------|----------------|
| 0 | `chat_only` | Text chat + memory search (always on) |
| 1 | `read_approved_folders` | Index + read project files |
| 2 | `record_workflow` | Record and replay input workflows |
| 3 | `browser_guided_mode` | Browser navigation + DOM inspection |
| 4 | `desktop_control` | Mouse, keyboard, app launcher, Windows UIA |
| 5 | `terminal_execution` | Run shell commands (policy-rated) |
| 6 | `code_modification` | Write to source files |
| 7 | `phone_bridge` | QR phone pairing + file transfer |
| 8 | `device_control_plugins` | LAN device discovery + peer commands |
| 9 | `self_improvement_patch` | AI-generated code patches with rollback |

Grant from the **Settings** tab. Each grant is logged to the audit trail.  
`SAFE_MODE=true` gates levels 4-9 behind voice + UI approval even when granted.

---

## Hard Rules

Enforced in code, cannot be bypassed:

| Rule | Enforcement |
|------|------------|
| No `rm -rf /`, `format`, `mkfs`, `dd if=...of=/dev/...` | Blocked at policy layer — command never executed |
| No fork bombs | Blocked at policy layer |
| No silent password capture | Input recorder masks sensitive fields as [MASKED_SENSITIVE_INPUT] |
| No silent code modification | All patches go through approval queue + diff review |
| No silent phone access | Explicit QR pairing required each session, one-time tokens only |
| No bypass of OS UAC/dialogs | Guide relies on native OS permission dialogs |
| No external data upload | All network actions are LAN-local; no external endpoints called without explicit user action |
| Stop wins always | Emergency stop flag checked at every agent step; no policy can override it |

---

## Data Storage

All data stays local. Nothing is sent to external servers without your action.

```
data/
├── memory.db                        # SQLite: messages, sessions, workflows, app usage,
│                                    #   terminal history, devices, file transfers, improvements
├── system_info.json                 # Latest system scan results
├── mode.json                        # Current operating mode (head / headless)
├── permissions.json                 # Granted permission levels + expiry timestamps
├── peers.json                       # Paired Guide peer instances
├── audit_logs/
│   └── audit-YYYY-MM-DD.jsonl       # Daily tamper-evident action audit trail
├── vector_store/                    # ChromaDB persistent embeddings
│   └── chroma.sqlite3
├── graph/
│   └── knowledge_graph.json         # NetworkX graph (entities + relations)
├── workflows/
│   └── wf_<id>.json                 # Recorded and replayable workflows
├── screenshots/                     # Workflow step screenshots
└── phone_sessions/                  # Files uploaded from paired phones
```

---

## Requirements

### Core (`requirements.txt`)

| Package | Purpose |
|---------|---------|
| `fastapi` | Web framework + REST API |
| `uvicorn[standard]` | ASGI server |
| `pydantic` | Config validation + settings |
| `python-dotenv` | `.env` file loader |
| `websockets` | WebSocket support |
| `httpx` | Async HTTP client (browser fallback) |
| `aiosqlite` | Async SQLite |
| `openai` | OpenAI GPT + Whisper STT + TTS |
| `chromadb` | Local vector database |
| `networkx` | Knowledge graph |
| `psutil` | System info (CPU, RAM, processes) |
| `pystray` | System tray icon |
| `Pillow` | Image processing |
| `qrcode[pil]` | QR code generation for phone pairing |
| `mss` | Fast screenshot capture |
| `pyperclip` | Clipboard read/write |
| `cryptography` | Fernet encryption |
| `zeroconf` | mDNS device discovery |
| `pywinauto` | Windows UI automation |
| `pygetwindow` | Active window tracking (Windows) |
| `comtypes` | COM interfaces (Windows) |

### Optional (`requirements-optional.txt`)

| Package | Purpose |
|---------|---------|
| `playwright` | Full browser automation (Chromium) |
| `pynput` | Mouse + keyboard input recording |
| `pyautogui` | Desktop mouse/keyboard control |
| `openai-whisper` | Local offline speech recognition (no API needed) |
| `SpeechRecognition` | STT fallback |
| `pyttsx3` | Local offline TTS |
| `PyAudio` | Microphone audio I/O |
| `anthropic` | Claude API support |
| `groq` | Groq inference API support |
| `sentence-transformers` | Local embedding model (offline vector store) |
| `bleak` | Bluetooth Low Energy scanning |
| `ssdpy` | SSDP device discovery |

---

## TODO / Roadmap

### Core Agent
- [ ] **OpenWakeWord integration** — replace the stub `wake_word.py` with real on-device wake-word detection (no cloud needed)
- [ ] **Anthropic / Groq LLM routing** — wire `ANTHROPIC_API_KEY` and `GROQ_API_KEY` into the agent LLM router alongside OpenAI/Ollama
- [ ] **Local embeddings fallback** — auto-switch to `sentence-transformers` when `EMBEDDING_PROVIDER=local` so the vector store works without an OpenAI key
- [ ] **Android ADB control** — `capability_registry` detects `adb` but the implementation module is missing; build it out
- [ ] **Error solutions database** — SQLite table `error_solutions` exists but is never populated; hook into terminal output errors and cache solutions
- [ ] **File metadata tracking** — SQLite table `file_metadata` exists but is not actively written; connect to `file_indexer`
- [ ] **Async parallel tool execution** — run non-dependent LLM tool calls concurrently inside the agent loop

### Voice & Audio
- [ ] **Noise cancellation** — add RNNoise or WebRTC VAD before feeding audio to Whisper to improve accuracy in noisy environments
- [ ] **Speaker identification** — optionally restrict voice commands to enrolled voice(s) only
- [ ] **Multi-language wake phrase** — support non-English wake words
- [ ] **Better local TTS** — replace pyttsx3 with Kokoro or Coqui TTS for higher-quality offline voice

### Security & Privacy
- [ ] **Encrypted audit log** — optionally sign/encrypt `audit-YYYY-MM-DD.jsonl` entries to prevent tampering
- [ ] **Session PIN / biometric lock** — optional lock screen before sensitive voice commands execute
- [ ] **Permission expiry UI** — show countdown timer on granted permissions in the Settings tab
- [ ] **Paranoid / air-gapped mode** — block all outbound network calls (including OpenAI) for fully offline deployments

### Memory & Knowledge
- [ ] **Memory pruning + summarisation** — auto-summarise old SQLite conversations to prevent unbounded DB growth
- [ ] **Cross-session context injection** — pull relevant past context from graph memory into each new LLM call
- [ ] **Knowledge graph visualisation** — interactive D3 or Cytoscape graph explorer in the dashboard
- [ ] **Opt-in peer memory sync** — share selected knowledge graph entries to paired Guide peers

### Browser & Desktop Automation
- [ ] **Multi-browser support** — add Firefox and WebKit profiles alongside Chromium in Playwright
- [ ] **Browser extension** — lightweight extension to send active tab URL/content to Guide without launching Playwright
- [ ] **macOS Accessibility API** — native UI automation for macOS (current desktop agent is pyautogui-only on Mac)
- [ ] **Workflow conditional steps** — add if/else and loop branching to the workflow replayer

### Device Bridge
- [ ] **iOS phone bridge testing** — verify clipboard API and file upload on Safari/iOS
- [ ] **Bluetooth pairing** — use `bleak` BLE scan results to initiate guide-to-phone link without QR code
- [ ] **SSH tunnel to peer** — route peer commands through SSH when Guide peer is on a different subnet

### Self-Improvement
- [ ] **Auto test generation** — after applying a patch, generate and run unit tests to verify correctness
- [ ] **Multi-file patches** — extend patch generator from single-file to cross-file refactors
- [ ] **Revert history UI** — dashboard view of all past patches with one-click rollback to any version

### Platform & Distribution
- [ ] **macOS .dmg / Linux .AppImage packaging** — one-click installers beyond `install.bat`
- [ ] **Docker container** — headless mode in a container for server deployments
- [ ] **Auto-update mechanism** — `git pull` + `pip install -r requirements.txt` triggered from the Settings tab
- [ ] **Windows installer (NSIS / Inno Setup)** — proper Windows installer with Start Menu shortcut

### Performance
- [ ] **ChromaDB index tuning** — benchmark and optimise embedding batch sizes for large project folders
- [ ] **Lazy module loading** — only import Playwright, pynput, pyautogui when their permission level is first granted (reduces startup time)
- [ ] **Streaming LLM responses** — pipe streamed tokens to the dashboard chat in real time instead of waiting for the full response
