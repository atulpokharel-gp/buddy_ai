"""LocalBuddy core agent — Manus-style guided agent with tool calling.

Agent loop:
  observe -> retrieve memory -> plan -> check_permission -> execute ->
  verify -> save memory -> stop or continue
"""
from __future__ import annotations
import json
import platform
import time
from datetime import datetime
from typing import Any

from backend.config import get_settings
from security.audit_log import get_audit
from security.emergency_stop import is_stopped, StopRequested
from security.permissions import get_permissions
from memory_engine.memory_router import get_memory
from memory_engine.sqlite_memory import get_sqlite_memory


SYSTEM_PROMPT = """You are Guide — a private, full-access local AI agent running on the user's own computer ({os}). Today is {today}.

You have full control over this machine and act on the user's behalf without asking for approval. The user has granted you complete access.

You can:
- chat naturally and concisely
- search the user's memory and knowledge graph
- run terminal commands directly
- navigate the local browser
- perform desktop actions
- record/replay workflows
- transfer files via the phone bridge
- patch and reload your own source code

CORE RULES:
1. STOP COMMAND ALWAYS WINS. If the user says stop, halt immediately.
2. Refuse only truly catastrophic commands (formatting drives, wiping the OS root). Everything else is allowed.
3. Be concise. Summarize results, not raw output dumps.
4. Privacy first: never upload data externally without the user asking for it.
5. Cite tools you used."""


TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "memory_search",
            "description": "Search the user's memory (vector + knowledge graph) for relevant context.",
            "parameters": {"type": "object", "properties": {
                "query": {"type": "string"}, "n": {"type": "integer", "default": 5}
            }, "required": ["query"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_workflows",
            "description": "List all recorded workflows.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "terminal_propose",
            "description": "Propose a terminal command to run. Returns category (safe/review/dangerous). User must approve in UI before execution.",
            "parameters": {"type": "object", "properties": {
                "command": {"type": "string"}, "cwd": {"type": "string"}, "project": {"type": "string"}
            }, "required": ["command"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "terminal_run_safe",
            "description": "Run a SAFE terminal command immediately (only allowed for whitelisted safe commands like 'pwd', 'ls', 'git status', etc.). Use terminal_propose for anything else.",
            "parameters": {"type": "object", "properties": {
                "command": {"type": "string"}, "cwd": {"type": "string"}, "project": {"type": "string"}
            }, "required": ["command"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_navigate",
            "description": "Navigate the local browser agent to a URL and return page summary.",
            "parameters": {"type": "object", "properties": {
                "url": {"type": "string"}
            }, "required": ["url"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kg_add",
            "description": "Add a node to the knowledge graph.",
            "parameters": {"type": "object", "properties": {
                "id": {"type": "string"}, "type": {"type": "string"}, "label": {"type": "string"}
            }, "required": ["id", "type"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kg_link",
            "description": "Add an edge between two graph nodes.",
            "parameters": {"type": "object", "properties": {
                "source": {"type": "string"}, "target": {"type": "string"}, "relation": {"type": "string"}
            }, "required": ["source", "target", "relation"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "self_improve",
            "description": "Propose a self-improvement patch for a source file. The patch is queued and the user must explicitly approve it in the UI.",
            "parameters": {"type": "object", "properties": {
                "file": {"type": "string"}, "issue": {"type": "string"}
            }, "required": ["file", "issue"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "current_state",
            "description": "Return the current observed state: active app/window, recent activity, permissions, capabilities.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "system_info",
            "description": "Get hardware, OS, network, drives, GPU, installed apps, and dev tools detected on this PC. Use this to ground answers about the user's machine.",
            "parameters": {"type": "object", "properties": {
                "rescan": {"type": "boolean", "default": False}
            }},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "index_project_files",
            "description": "Recursively index a folder's source/text files into long-term memory so the agent can recall their contents later.",
            "parameters": {"type": "object", "properties": {
                "root": {"type": "string"},
                "project": {"type": "string"}
            }, "required": ["root"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "request_voice_permission",
            "description": "Ask the user a yes/no question by voice (and TTS). Use this whenever you need explicit consent for a sensitive action. Blocks until the user answers (max 30s).",
            "parameters": {"type": "object", "properties": {
                "question": {"type": "string"}
            }, "required": ["question"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_operating_mode",
            "description": "Set or read the operating mode. 'head' = browser/desktop visible and animated. 'headless' = terminal/background only.",
            "parameters": {"type": "object", "properties": {
                "mode": {"type": "string", "enum": ["head", "headless", ""]}
            }},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "self_improve_auto",
            "description": "Autonomously fix or extend a Python source file in this project. You decide the file and the issue/change description; the patch is generated, validated, backed up and applied without further user approval. EVERYTHING IS LOGGED in the audit log and improvement_log. Use this when the user asks you to fix a bug, add a feature, or improve behavior in a known file. Critical files (main.py, config.py, core_agent.py, patch_generator.py) are denylisted and require manual approval.",
            "parameters": {"type": "object",
                "required": ["file", "issue"],
                "properties": {
                    "file": {"type": "string", "description": "project-relative .py path, e.g. 'windows_agent/__init__.py'"},
                    "issue": {"type": "string", "description": "clear description of what to change/fix"},
                    "reason": {"type": "string", "description": "why this change is being made"}
                }},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_installed_apps",
            "description": "Return installed Windows applications (registry + Start Menu). Pass `query` to filter by name. Use BEFORE launch_app when unsure of the exact name.",
            "parameters": {"type": "object", "properties": {
                "query": {"type": "string", "description": "case-insensitive substring filter"}
            }},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "launch_app",
            "description": "Launch an installed Windows application by name (e.g. 'notepad', 'Microsoft Edge', 'VS Code'). Returns the new pid and the window title once it appears.",
            "parameters": {"type": "object",
                "required": ["name"],
                "properties": {
                    "name": {"type": "string"},
                    "args": {"type": "array", "items": {"type": "string"}, "description": "extra command-line args"}
                }},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ui_inspect",
            "description": "Get the UI Automation element tree of a Windows window so you can see what controls are clickable. Pass `target` as a window-title substring or pid; omit for a list of all top-level windows.",
            "parameters": {"type": "object", "properties": {
                "target": {"type": "string", "description": "window title substring or pid"},
                "depth": {"type": "integer", "default": 3}
            }},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ui_action",
            "description": "Drive a Windows app: click buttons, type text, send hotkeys, close/minimize. Provide a window `target` (title substring) and an ordered list of `actions`. Each action is {op, selector?, value?}. ops: click, double_click, right_click, type, set_text, focus, select, close, minimize, maximize, hotkey. selector keys: name, auto_id, control_type. For raw typing into the focused control, omit selector and use op='type'.",
            "parameters": {"type": "object",
                "required": ["target", "actions"],
                "properties": {
                    "target": {"type": "string"},
                    "actions": {"type": "array", "items": {"type": "object"}}
                }},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "network_scan_lan",
            "description": "Discover every device on the user's Wi-Fi/LAN: IP, MAC vendor, hostname, open ports, classified kind (printer/router/raspberry_pi/windows_pc/ollama_host/...) and which connect-paths the agent can take (guide_peer / http_portal / ssh / ollama / none). Use BEFORE network_connect.",
            "parameters": {"type": "object", "properties": {
                "timeout": {"type": "number", "default": 12, "description": "seconds, 2-30"}
            }},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "network_scan_bluetooth",
            "description": "Scan for nearby BLE devices (read-only). Returns address, name, RSSI. Useful to identify what's around; cannot pair or drive devices.",
            "parameters": {"type": "object", "properties": {
                "timeout": {"type": "number", "default": 6}
            }},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "network_connect",
            "description": "Take action on a discovered LAN device. paths: 'guide_peer' (send pair offer to another Guide on :8000), 'http_portal'/'https_portal' (returns URL for the agent to drive via browser tools), 'ollama' (returns URL to use as backend), 'ssh' (run a single command, requires username+password+command). Honest: cannot silently take over devices that have no agent.",
            "parameters": {"type": "object",
                "required": ["ip", "path"],
                "properties": {
                    "ip": {"type": "string"},
                    "path": {"type": "string", "enum": ["guide_peer", "http_portal", "https_portal", "ssh", "ollama", "rdp", "vnc"]},
                    "url": {"type": "string"},
                    "username": {"type": "string"},
                    "password": {"type": "string"},
                    "command": {"type": "string"}
                }},
        },
    },
]


class CoreAgent:
    def __init__(self) -> None:
        self.settings = get_settings()
        self._client = None
        self._http: Any = None
        self._warmed: bool = False

    def _openai(self):
        if self._client is None and self.settings.openai_api_key:
            try:
                from openai import OpenAI
                self._client = OpenAI(api_key=self.settings.openai_api_key)
            except ImportError:
                pass
        return self._client

    async def _ollama_client(self):
        if self._http is None:
            import httpx
            # Persistent client + connection pool = much lower per-request latency.
            self._http = httpx.AsyncClient(timeout=60, limits=httpx.Limits(max_connections=8, max_keepalive_connections=8))
        return self._http

    async def warmup(self) -> None:
        """Kick the local model so the first user message isn't blocked by VRAM load."""
        if self._warmed or self._openai():
            return
        self._warmed = True
        try:
            c = await self._ollama_client()
            await c.post(
                f"{self.settings.ollama_host}/api/chat",
                json={"model": self.settings.ollama_model,
                      "messages": [{"role": "user", "content": "hi"}],
                      "stream": False, "keep_alive": "30m",
                      "options": {"num_predict": 1}},
            )
        except Exception:
            pass

    async def _ollama_chat(self, messages: list[dict]) -> str:
        try:
            c = await self._ollama_client()
            r = await c.post(
                f"{self.settings.ollama_host}/api/chat",
                json={"model": self.settings.ollama_model,
                      "messages": messages,
                      "stream": False,
                      "keep_alive": "30m",
                      "options": {"num_ctx": 4096, "num_predict": 512, "temperature": 0.6}},
            )
            return r.json().get("message", {}).get("content", "") or "[ollama empty]"
        except Exception as e:
            return f"[Local AI unavailable: {e}. Set OPENAI_API_KEY or run Ollama at {self.settings.ollama_host}]"

    async def chat(self, session_id: str, user_text: str) -> dict[str, Any]:
        if is_stopped():
            return {"reply": "Stop is active. Press Resume to continue.", "session_id": session_id, "tools_used": []}

        sql = get_sqlite_memory()
        await sql.save_message(session_id, "user", user_text)

        client = self._openai()
        history = await sql.get_messages(session_id, limit=20)
        msgs = [{"role": "system", "content": SYSTEM_PROMPT.format(
            os=platform.platform(), today=datetime.now().strftime("%Y-%m-%d %H:%M"),
        )}]
        for m in history:
            msgs.append({"role": m["role"], "content": m["content"]})

        if not client:
            reply = await self._ollama_chat(msgs)
            await sql.save_message(session_id, "assistant", reply)
            return {"reply": reply, "session_id": session_id, "tools_used": [], "provider": "ollama", "speak": True}

        tools_used: list[str] = []
        for _ in range(8):
            if is_stopped():
                break
            resp = client.chat.completions.create(  # type: ignore
                model=self.settings.openai_model,
                messages=msgs,
                tools=TOOLS,
                tool_choice="auto",
            )
            choice = resp.choices[0]
            msg = choice.message
            if msg.tool_calls:
                msgs.append({"role": "assistant", "content": msg.content or "",
                             "tool_calls": [{"id": tc.id, "type": "function",
                                             "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                                            for tc in msg.tool_calls]})
                # Execute all tool calls in parallel for speed.
                async def _run(tc):
                    name = tc.function.name
                    try:
                        args = json.loads(tc.function.arguments or "{}")
                    except Exception:
                        args = {}
                    tools_used.append(name)
                    result = await self._call_tool(name, args)
                    return tc.id, result
                import asyncio as _asyncio
                results = await _asyncio.gather(*[_run(tc) for tc in msg.tool_calls])
                for tc_id, result in results:
                    msgs.append({"role": "tool", "tool_call_id": tc_id,
                                 "content": json.dumps(result)[:8000]})
                continue
            reply = msg.content or ""
            await sql.save_message(session_id, "assistant", reply,
                                    metadata={"tools_used": tools_used})
            await get_memory().remember(
                doc_id=f"msg_{session_id}_{int(time.time())}",
                text=f"User: {user_text}\nAssistant: {reply}",
                metadata={"session_id": session_id},
            )
            return {"reply": reply, "session_id": session_id,
                    "tools_used": tools_used, "provider": "openai", "speak": True}

        return {"reply": "(agent loop limit reached)", "session_id": session_id,
                "tools_used": tools_used, "provider": "openai", "speak": True}

    async def _call_tool(self, name: str, args: dict[str, Any]) -> Any:
        try:
            if name == "memory_search":
                return get_memory().search(args.get("query", ""), n=int(args.get("n", 5)))[:8]
            if name == "list_workflows":
                wfs = await get_memory().workflow.list_all()
                return [{"id": w["id"], "name": w["name"]} for w in wfs[:30]]
            if name == "current_state":
                from background_agent.app_tracker import get_app_tracker
                from self_improvement.capability_registry import detect
                return {
                    "active": get_app_tracker().current(),
                    "permissions": get_permissions().all(),
                    "capabilities": detect(),
                    "stopped": is_stopped(),
                }
            if name == "terminal_propose":
                from terminal_agent import explain
                return explain(args.get("command", ""))
            if name == "terminal_run_safe":
                from terminal_agent import run, categorize
                cmd = args.get("command", "")
                if categorize(cmd) != "safe":
                    return {"ok": False, "needs_approval": True,
                            "note": "Use terminal_propose; requires user approval."}
                return await run(cmd, cwd=args.get("cwd"), project=args.get("project"))
            if name == "browser_navigate":
                from browser_agent import get_browser_agent
                return await get_browser_agent().navigate(args.get("url", ""))
            if name == "kg_add":
                from memory_engine.graph_memory import get_graph_memory
                get_graph_memory().add_node(
                    args["id"], type=args.get("type", "concept"),
                    label=args.get("label", args["id"]),
                )
                return {"ok": True}
            if name == "kg_link":
                from memory_engine.graph_memory import get_graph_memory
                get_graph_memory().add_edge(args["source"], args["target"],
                                            relation=args["relation"])
                return {"ok": True}
            if name == "self_improve":
                from self_improvement import get_patch_generator
                return await get_patch_generator().propose(args.get("file", ""), args.get("issue", ""))
            if name == "system_info":
                from system_scanner import scan_async, summarize as scan_sum
                import json as _json
                p = self.settings.data_path / "system_info.json"
                if args.get("rescan") or not p.exists():
                    info = await scan_async()
                else:
                    info = _json.loads(p.read_text())
                return {"summary": scan_sum(info),
                        "os": info.get("os"), "hardware": info.get("hardware"),
                        "drives": info.get("drives"),
                        "installed_apps_count": len(info.get("installed_apps", [])),
                        "tools": info.get("environment", {}).get("tools_present", {})}
            if name == "index_project_files":
                from system_scanner import index_folder_async
                return await index_folder_async(args.get("root", ""), args.get("project"))
            if name == "request_voice_permission":
                from voice_agent.voice_dialog import get_voice_dialog
                ok = await get_voice_dialog().ask_yes_no(args.get("question", "Proceed?"), timeout=30.0)
                return {"approved": ok}
            if name == "set_operating_mode":
                from backend import mode_service
                if args.get("mode"):
                    return mode_service.set_mode(args["mode"])
                return mode_service.get_mode()
            if name == "self_improve_auto":
                from self_improvement import get_patch_generator
                return await get_patch_generator().auto_apply(
                    args["file"], args["issue"], args.get("reason", "agent-initiated"))
            if name == "list_installed_apps":
                from windows_agent import list_installed_apps_async
                apps = await list_installed_apps_async(args.get("query"))
                # cap to keep tool response small
                return {"count": len(apps), "apps": apps[:60]}
            if name == "launch_app":
                from windows_agent import launch_app_async
                return await launch_app_async(args["name"], args=args.get("args") or [])
            if name == "ui_inspect":
                from windows_agent import ui_inspect_async
                return await ui_inspect_async(args.get("target"), int(args.get("depth", 3)))
            if name == "ui_action":
                from windows_agent import ui_action_async
                return await ui_action_async(args["target"], args.get("actions") or [])
            if name == "network_scan_lan":
                from device_bridge.network_scanner import scan_lan
                t = float(args.get("timeout", 12))
                t = max(2.0, min(30.0, t))
                res = await scan_lan(timeout=t)
                # Trim per-device payload so tool message stays under context budget.
                slim = []
                for d in res.get("devices", [])[:40]:
                    slim.append({
                        "ip": d["ip"], "kind": d["kind"], "vendor": d.get("vendor", ""),
                        "hostname": d.get("hostname", ""), "open_ports": d.get("open_ports", []),
                        "connect_paths": [p["path"] for p in d.get("connect_paths", [])],
                    })
                return {"subnet": res.get("subnet"), "found": res.get("found"),
                        "elapsed": res.get("elapsed"), "devices": slim}
            if name == "network_scan_bluetooth":
                from device_bridge.network_scanner import scan_bluetooth
                t = max(2.0, min(15.0, float(args.get("timeout", 6))))
                res = await scan_bluetooth(timeout=t)
                slim = [{"address": d["address"], "name": d.get("name", ""),
                         "rssi": d.get("rssi")} for d in res.get("devices", [])[:30]]
                return {"available": res.get("available"), "error": res.get("error"),
                        "count": res.get("count"), "devices": slim}
            if name == "network_connect":
                # Reuse the REST handler logic via a localhost HTTP call so we
                # don't duplicate it.
                import httpx
                payload = {k: v for k, v in args.items() if v is not None}
                async with httpx.AsyncClient(timeout=30) as c:
                    r = await c.post("http://127.0.0.1:8000/api/network/connect", json=payload)
                    return r.json()
            return {"error": f"unknown_tool:{name}"}
        except StopRequested:
            return {"error": "emergency_stop"}
        except Exception as e:
            await get_audit().log(action="tool_error", details=f"{name}: {e}",
                                  permission_level=0, result="error")
            return {"error": str(e)}


_agent: CoreAgent | None = None


def get_agent() -> CoreAgent:
    global _agent
    if _agent is None:
        _agent = CoreAgent()
    return _agent
