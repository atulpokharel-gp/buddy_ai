"""FastAPI backend — all routes in one file for clarity."""
import asyncio
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import (FastAPI, WebSocket, WebSocketDisconnect, HTTPException,
                     UploadFile, File, Form, Body, Query)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, FileResponse, Response
from pydantic import BaseModel

from backend.config import get_settings
from backend.health import get_health
from backend.websocket_manager import get_ws_manager
from backend.core_agent import get_agent
from backend.startup import add_to_startup, remove_from_startup
from security.audit_log import get_audit
from security.emergency_stop import (trigger as stop_trigger, clear as stop_clear,
                                      is_stopped, status as stop_status)
from security.permissions import get_permissions, LEVELS, DEVICE_LEVELS, SENSITIVE_ACTIONS
from security.approval_gate import get_approval_gate
from memory_engine.memory_router import get_memory
from memory_engine.sqlite_memory import get_sqlite_memory
from memory_engine.graph_memory import get_graph_memory
from memory_engine.workflow_memory import get_workflow_memory
from background_agent.agent_service import get_background_agent
from background_agent.workflow_recorder import get_workflow_recorder
from voice_agent.voice_loop import process_audio
from voice_agent.stt import get_voice_engine
from voice_agent.voice_commands import route_command
from terminal_agent import explain as terminal_explain, run as terminal_run, summarize as terminal_summarize
from browser_agent import get_browser_agent
from desktop_agent import desktop_controller
from phone_bridge import get_phone_bridge
from device_bridge import get_discovery, get_pairing
from self_improvement import get_patch_generator, detect as detect_capabilities
from voice_agent.voice_dialog import get_voice_dialog
from backend import mode_service
from system_scanner import scan_async, summarize as scan_summarize, index_folder_async, list_indexed_projects


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.data_path  # ensure dirs exist
    mem = get_memory()
    await mem.start()
    bg = get_background_agent()
    await bg.start()

    # Seed graph
    g = get_graph_memory()
    g.add_node("user:primary", type="User", label="User")
    g.add_node("buddy:system", type="App", label="LocalBuddy AI")

    # Quick PC scan in background so the agent has context immediately
    async def _bg_scan():
        try:
            await scan_async()
        except Exception:
            pass
    asyncio.create_task(_bg_scan())

    # Warm up local LLM in parallel so the first chat is instant.
    async def _bg_warmup():
        try:
            await get_agent().warmup()
        except Exception:
            pass
    asyncio.create_task(_bg_warmup())

    await get_audit().log(action="system_start", details="LocalBuddy AI online",
                          permission_level=0, approved_by_user=True)

    # Advertise self on the LAN so other Guide instances can discover us.
    from device_bridge import get_peer_network
    pn = get_peer_network()
    asyncio.create_task(pn.advertise(settings.localbuddy_port))

    yield
    try:
        await pn.stop_advertise()
    except Exception:
        pass
    await bg.stop()
    try:
        await get_browser_agent().stop()
    except Exception:
        pass
    await mem.stop()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="LocalBuddy AI", version="0.1.0",
                  lifespan=lifespan, docs_url="/api/docs")
    app.add_middleware(
        CORSMiddleware, allow_origins=["*"], allow_methods=["*"],
        allow_headers=["*"], allow_credentials=False,
    )

    # Static UI
    ui_dir = settings.project_root / "desktop_ui" / "static"
    if ui_dir.exists():
        app.mount("/static", StaticFiles(directory=str(ui_dir)), name="static")

    # ------------- pages -------------
    @app.get("/", response_class=HTMLResponse)
    async def root() -> HTMLResponse:
        idx = settings.project_root / "desktop_ui" / "static" / "index.html"
        if idx.exists():
            return HTMLResponse(idx.read_text(encoding="utf-8"))
        return HTMLResponse("<h1>LocalBuddy AI</h1><p>UI not built yet. See /api/docs.</p>")

    @app.get("/phone", response_class=HTMLResponse)
    async def phone_portal() -> HTMLResponse:
        p = settings.project_root / "desktop_ui" / "static" / "phone.html"
        if p.exists():
            return HTMLResponse(p.read_text(encoding="utf-8"))
        return HTMLResponse("<h1>Phone portal not available</h1>")

    @app.get("/health")
    async def health() -> dict:
        return get_health()

    # ------------- chat -------------
    class ChatBody(BaseModel):
        text: str
        session_id: str | None = None

    @app.post("/api/chat/message")
    async def chat_message(body: ChatBody) -> dict:
        sid = body.session_id or f"sess_{int(time.time() * 1000)}"
        result = await get_agent().chat(sid, body.text)
        if get_settings().voice_auto_speak_replies and result.get("reply"):
            result["speak"] = True
        return result

    @app.get("/api/chat/sessions")
    async def chat_sessions() -> list[dict]:
        return await get_sqlite_memory().list_sessions()

    @app.get("/api/chat/sessions/{sid}/messages")
    async def chat_messages(sid: str) -> list[dict]:
        return await get_sqlite_memory().get_messages(sid)

    # ------------- voice -------------
    @app.post("/api/voice/transcribe")
    async def voice_transcribe(audio: UploadFile = File(...)) -> dict:
        data = await audio.read()
        return await process_audio(data, audio.content_type or "audio/webm")

    class TtsBody(BaseModel):
        text: str
        voice: str = "alloy"

    @app.post("/api/voice/tts")
    async def voice_tts(body: TtsBody) -> Response:
        audio = await get_voice_engine().synthesize(body.text, body.voice)
        return Response(content=audio, media_type="audio/mpeg")

    class VoiceCmdBody(BaseModel):
        text: str

    @app.post("/api/voice/command")
    async def voice_command(body: VoiceCmdBody) -> dict:
        result = await route_command(body.text)
        # Side effects for action types so frontend doesn't need extra calls
        if result.get("action") == "set_mode" and result.get("mode"):
            mode_service.set_mode(result["mode"])
            await get_ws_manager().broadcast({"type": "mode_changed", "mode": result["mode"]})
        elif result.get("action") == "activate_terminal":
            mode_service.set_mode("", terminal_active=True)
            await get_ws_manager().broadcast({"type": "terminal_active", "active": True})
        elif result.get("action") == "deactivate_terminal":
            mode_service.set_mode("", terminal_active=False)
            await get_ws_manager().broadcast({"type": "terminal_active", "active": False})
        return result

    # Voice dialog (yes/no permission prompts)
    @app.get("/api/voice/dialog/pending")
    async def vd_pending() -> list[dict]:
        return get_voice_dialog().list_pending()

    @app.post("/api/voice/dialog/{pid}/answer")
    async def vd_answer(pid: str, answer: str = Body(..., embed=True)) -> dict:
        ok = get_voice_dialog().answer(pid, answer)
        return {"ok": ok}

    # Wake word check (no transcription needed if frontend already has text)
    class WakeBody(BaseModel):
        text: str

    @app.post("/api/voice/wake")
    async def voice_wake(body: WakeBody) -> dict:
        from voice_agent.voice_commands import detect_wake, detect_stop
        if detect_stop(body.text):
            stop_trigger("wake_word_stop")
            return {"stop": True, "wake": False}
        m, rem = detect_wake(body.text)
        return {"wake": m, "remainder": rem}

    # ------------- mode -------------
    @app.get("/api/mode")
    async def mode_get() -> dict:
        return mode_service.get_mode() | {"needs_setup": mode_service.needs_setup()}

    class ModeBody(BaseModel):
        mode: str = ""
        terminal_active: bool | None = None
        remote_control_allowed: bool | None = None

    @app.post("/api/mode")
    async def mode_set(body: ModeBody) -> dict:
        try:
            res = mode_service.set_mode(body.mode, body.terminal_active,
                                         body.remote_control_allowed)
        except ValueError as e:
            raise HTTPException(400, str(e))
        await get_audit().log(action="mode_set", details=str(res),
                              permission_level=0, approved_by_user=True)
        await get_ws_manager().broadcast({"type": "mode_changed", **res})
        return res

    # ------------- system scan + file index -------------
    @app.post("/api/system/scan")
    async def system_scan() -> dict:
        info = await scan_async()
        await get_audit().log(action="system_scan",
                              details=f"apps={len(info.get('installed_apps',[]))}",
                              permission_level=1, approved_by_user=True)
        await get_ws_manager().broadcast({"type": "system_scanned",
                                           "summary": scan_summarize(info)})
        return {"ok": True, "summary": scan_summarize(info), "info": info}

    @app.get("/api/system/info")
    async def system_info() -> dict:
        import json
        p = settings.data_path / "system_info.json"
        if not p.exists():
            return {"info": None, "scanned": False}
        return {"info": json.loads(p.read_text()), "scanned": True}

    class IndexBody(BaseModel):
        root: str
        project: str | None = None

    @app.post("/api/files/index")
    async def files_index(body: IndexBody) -> dict:
        return await index_folder_async(body.root, body.project)

    @app.get("/api/files/projects")
    async def files_projects() -> list[dict]:
        return list_indexed_projects()

    # ------------- emergency stop -------------
    @app.post("/api/stop")
    async def stop_api(reason: str = Body("user_ui_stop", embed=True)) -> dict:
        stop_trigger(reason)
        await get_audit().log(action="emergency_stop", details=reason,
                              permission_level=0, approved_by_user=True)
        await get_ws_manager().broadcast({"type": "stopped", "reason": reason})
        return {"ok": True, "stopped": True, "reason": reason}

    @app.post("/api/resume")
    async def resume_api() -> dict:
        stop_clear()
        await get_audit().log(action="emergency_resume", details="user resumed",
                              permission_level=0, approved_by_user=True)
        await get_ws_manager().broadcast({"type": "resumed"})
        return {"ok": True}

    @app.get("/api/stop/status")
    async def stop_status_api() -> dict:
        return stop_status()

    # ------------- permissions -------------
    @app.get("/api/permissions")
    async def perms_get() -> dict:
        return {"levels": LEVELS, "device_levels": DEVICE_LEVELS,
                "sensitive_actions": list(SENSITIVE_ACTIONS),
                "current": get_permissions().all()}

    class GrantBody(BaseModel):
        name: str
        scope: list[str] | None = None
        expires_in_seconds: int | None = None

    @app.post("/api/permissions/grant")
    async def perms_grant(body: GrantBody) -> dict:
        p = get_permissions().grant(body.name, body.scope, body.expires_in_seconds)
        await get_audit().log(action="permission_grant", details=body.name,
                              permission_level=0, approved_by_user=True)
        return {"ok": True, "permission": p.__dict__}

    @app.post("/api/permissions/revoke")
    async def perms_revoke(name: str = Body(..., embed=True)) -> dict:
        get_permissions().revoke(name)
        await get_audit().log(action="permission_revoke", details=name,
                              permission_level=0, approved_by_user=True)
        return {"ok": True}

    # ------------- approval gate -------------
    @app.get("/api/approvals/pending")
    async def approvals_pending() -> list[dict]:
        return get_approval_gate().list_pending()

    @app.post("/api/approvals/{req_id}/decide")
    async def approvals_decide(req_id: str, approve: bool = Body(..., embed=True)) -> dict:
        ok = get_approval_gate().decide(req_id, approve)
        await get_audit().log(action="approval_decision",
                              details=f"{req_id}={approve}",
                              permission_level=0, approved_by_user=True)
        return {"ok": ok}

    # ------------- recording -------------
    class RecordStartBody(BaseModel):
        name: str = "Untitled"
        description: str = ""

    @app.post("/api/recording/start")
    async def rec_start(body: RecordStartBody) -> dict:
        return await get_workflow_recorder().start(body.name, body.description)

    @app.post("/api/recording/stop")
    async def rec_stop() -> dict:
        wf = await get_workflow_recorder().stop()
        return {"ok": True, "workflow": wf}

    @app.get("/api/recording/status")
    async def rec_status() -> dict:
        rec = get_workflow_recorder()
        return {"recording": rec.is_recording}

    @app.post("/api/recording/annotate")
    async def rec_annotate(text: str = Body(..., embed=True)) -> dict:
        await get_workflow_recorder().annotate(text)
        return {"ok": True}

    # ------------- workflows -------------
    @app.get("/api/workflows")
    async def workflows_list() -> list[dict]:
        return await get_workflow_memory().list_all()

    @app.get("/api/workflows/{wf_id}")
    async def workflow_get(wf_id: str) -> dict | None:
        wf = await get_workflow_memory().get(wf_id)
        if not wf:
            raise HTTPException(404, "not found")
        return wf

    @app.delete("/api/workflows/{wf_id}")
    async def workflow_delete(wf_id: str) -> dict:
        await get_workflow_memory().delete(wf_id)
        return {"ok": True}

    # ------------- memory + graph -------------
    @app.get("/api/memory/search")
    async def memory_search(q: str, n: int = 8) -> list[dict]:
        return get_memory().search(q, n=n)

    @app.get("/api/graph")
    async def graph_get() -> dict:
        return get_graph_memory().to_dict()

    @app.get("/api/graph/stats")
    async def graph_stats() -> dict:
        return get_graph_memory().stats()

    @app.get("/api/graph/search")
    async def graph_search(q: str, type: str | None = None) -> list[dict]:
        return get_graph_memory().search(q, type=type)

    # ------------- terminal -------------
    class TermProposeBody(BaseModel):
        command: str
        cwd: str | None = None
        project: str | None = None

    @app.post("/api/terminal/propose")
    async def term_propose(body: TermProposeBody) -> dict:
        return terminal_explain(body.command)

    @app.post("/api/terminal/run")
    async def term_run(body: TermProposeBody, approved: bool = Query(False)) -> dict:
        result = await terminal_run(body.command, cwd=body.cwd,
                                     project=body.project, approved=approved)
        result["summary"] = terminal_summarize(result.get("stdout", ""),
                                                result.get("stderr", ""),
                                                result.get("exit_code", -1))
        return result

    @app.get("/api/terminal/history")
    async def term_history(project: str | None = None, limit: int = 50) -> list[dict]:
        return await get_sqlite_memory().list_terminal(project, limit)

    # ------------- browser -------------
    class BrowserNav(BaseModel):
        url: str
        headless: bool = False

    @app.post("/api/browser/navigate")
    async def browser_nav(body: BrowserNav) -> dict:
        ba = get_browser_agent()
        if not ba._page:
            await ba.start(headless=body.headless)
        return await ba.navigate(body.url)

    @app.get("/api/browser/inspect")
    async def browser_inspect() -> dict:
        return await get_browser_agent().inspect()

    @app.post("/api/browser/click")
    async def browser_click(selector: str = Body(..., embed=True)) -> dict:
        return await get_browser_agent().click(selector)

    @app.post("/api/browser/fill")
    async def browser_fill(selector: str = Body(...), text: str = Body(...)) -> dict:
        return await get_browser_agent().fill(selector, text)

    @app.post("/api/browser/close")
    async def browser_close() -> dict:
        await get_browser_agent().stop()
        return {"ok": True}

    # ------------- desktop -------------
    @app.post("/api/desktop/open-app")
    async def desk_open(app: str = Body(..., embed=True)) -> dict:
        return await desktop_controller.open_app(app)

    @app.post("/api/desktop/click")
    async def desk_click(x: int = Body(...), y: int = Body(...)) -> dict:
        return await desktop_controller.click(x, y)

    @app.post("/api/desktop/type")
    async def desk_type(text: str = Body(..., embed=True)) -> dict:
        return await desktop_controller.type_text(text)

    @app.post("/api/desktop/hotkey")
    async def desk_hotkey(keys: list[str] = Body(..., embed=True)) -> dict:
        return await desktop_controller.hotkey(*keys)

    # ------------- phone bridge -------------
    @app.get("/api/phone/info")
    async def phone_info() -> dict:
        return get_phone_bridge().info()

    @app.get("/api/phone/devices")
    async def phone_devices() -> list[dict]:
        return get_phone_bridge().list_devices()

    @app.websocket("/api/phone/ws")
    async def phone_ws(ws: WebSocket, token: str = Query(...)) -> None:
        await get_phone_bridge().handle(ws, token)

    # ------------- device bridge -------------
    @app.get("/api/devices/discover")
    async def devices_discover(methods: str = "mdns") -> dict:
        return await get_discovery().discover(methods.split(","))

    class PairStartBody(BaseModel):
        name: str
        type: str = "unknown"
        address: str = ""
        capabilities: list[str] = []

    @app.post("/api/devices/pair/start")
    async def pair_start(body: PairStartBody) -> dict:
        return get_pairing().start_pairing(body.name, body.type, body.address, body.capabilities)

    class PairConfirm(BaseModel):
        device_id: str
        code: str
        permissions: list[str] = []

    @app.post("/api/devices/pair/confirm")
    async def pair_confirm(body: PairConfirm) -> dict:
        return await get_pairing().confirm(body.device_id, body.code, body.permissions)

    @app.get("/api/devices/trusted")
    async def devices_trusted() -> list[dict]:
        return await get_sqlite_memory().list_devices()

    @app.delete("/api/devices/{device_id}")
    async def device_revoke(device_id: str) -> dict:
        await get_sqlite_memory().delete_device(device_id)
        get_graph_memory().remove_node(device_id)
        await get_audit().log(action="device_revoked", details=device_id,
                              permission_level=8, approved_by_user=True)
        return {"ok": True}

    # ------------- network scan: LAN + Bluetooth -------------
    @app.get("/api/network/lan")
    async def network_lan(timeout: float = 12.0) -> dict:
        """Discover every device on the same Wi-Fi/LAN. Returns each device's
        IP, MAC, vendor, hostname, open ports and the connect-paths the agent
        can use (guide_peer / http_portal / ssh / ollama / none)."""
        from device_bridge.network_scanner import scan_lan
        result = await scan_lan(timeout=min(max(timeout, 2.0), 30.0))
        await get_audit().log(
            action="network_lan_scan",
            details=f"subnet={result.get('subnet')} found={result.get('found')}",
            permission_level=8, approved_by_user=True,
        )
        return result

    @app.get("/api/network/bluetooth")
    async def network_bluetooth(timeout: float = 6.0) -> dict:
        from device_bridge.network_scanner import scan_bluetooth
        result = await scan_bluetooth(timeout=min(max(timeout, 2.0), 15.0))
        await get_audit().log(
            action="network_bluetooth_scan",
            details=f"count={result.get('count', 0)}",
            permission_level=8, approved_by_user=True,
        )
        return result

    class ConnectBody(BaseModel):
        ip: str
        path: str            # one of: guide_peer | http_portal | https_portal | ssh | ollama
        url: str | None = None
        # SSH only
        username: str | None = None
        password: str | None = None
        command: str | None = None

    @app.post("/api/network/connect")
    async def network_connect(body: ConnectBody) -> dict:
        """Try to connect to a discovered device using the chosen path.
        Honest behavior:
          * guide_peer  -> kick off pair flow via existing peers API
          * http_portal -> return URL; UI opens it; agent can drive via browser tools
          * ssh         -> run one shell command if user supplied creds
          * none        -> error
        """
        path = body.path
        await get_audit().log(
            action="network_connect_attempt",
            details=f"{body.ip} via {path}",
            permission_level=9, approved_by_user=True,
        )
        if path == "guide_peer":
            try:
                # Use the existing pair-offer flow which initiates from this side.
                from device_bridge.peer_network import offer_pair_to
                res = await offer_pair_to(host=body.ip, port=8000)
                return {"ok": True, "path": "guide_peer", "result": res,
                        "note": "Confirm the code on the other Guide to complete pairing."}
            except Exception as e:
                return {"ok": False, "error": f"pair_failed: {e}"}

        if path in ("http_portal", "https_portal"):
            url = body.url or (f"https://{body.ip}/" if path == "https_portal" else f"http://{body.ip}/")
            return {"ok": True, "path": path, "url": url,
                    "note": "Open this URL in the dashboard browser tab to let the agent drive it."}

        if path == "ollama":
            return {"ok": True, "path": "ollama",
                    "url": body.url or f"http://{body.ip}:11434",
                    "note": "Set OLLAMA_HOST env var to use this as your model backend."}

        if path == "rdp":
            # Launch Microsoft Remote Desktop client (Windows only).
            import shutil, subprocess, sys
            if sys.platform != "win32":
                return {"ok": False, "error": "rdp_windows_only"}
            mstsc = shutil.which("mstsc") or r"C:\Windows\System32\mstsc.exe"
            try:
                subprocess.Popen([mstsc, f"/v:{body.ip}"], shell=False)
                return {"ok": True, "path": "rdp",
                        "note": f"Microsoft Remote Desktop launched for {body.ip}. Log in there."}
            except Exception as e:
                return {"ok": False, "error": f"mstsc_failed: {e}"}

        if path == "vnc":
            # Try to launch system VNC viewer; fall back to returning the URL.
            import subprocess, sys, shutil
            url = body.url or f"vnc://{body.ip}:5900"
            try:
                if sys.platform == "win32":
                    # Try TightVNC, RealVNC, UltraVNC
                    for exe in ("vncviewer.exe", "tvnviewer.exe", "ultravnc.exe"):
                        p = shutil.which(exe)
                        if p:
                            subprocess.Popen([p, body.ip], shell=False)
                            return {"ok": True, "path": "vnc",
                                    "note": f"Launched {exe} for {body.ip}."}
                    # Fall back: hand the URL to the OS (won't work without a registered handler)
                    import os
                    os.startfile(url)  # type: ignore
                    return {"ok": True, "path": "vnc", "url": url,
                            "note": "Opened vnc:// URL. Install TightVNC or RealVNC viewer if nothing happened."}
                else:
                    # macOS: vnc:// URL opens Screen Sharing.app
                    subprocess.Popen(["open", url])
                    return {"ok": True, "path": "vnc", "url": url}
            except Exception as e:
                return {"ok": True, "path": "vnc", "url": url,
                        "note": f"Open this URL in your VNC viewer: {url} ({e})"}

        if path == "ssh":
            if not body.username or not body.password or not body.command:
                return {"ok": False, "error": "ssh_requires_username_password_command",
                        "hint": "Provide username, password and a single command. Connection is not persisted."}
            try:
                import asyncssh  # type: ignore
            except ImportError:
                return {"ok": False, "error": "asyncssh_not_installed",
                        "hint": "pip install asyncssh"}
            try:
                import asyncssh
                async with asyncssh.connect(body.ip, username=body.username,
                                             password=body.password,
                                             known_hosts=None) as conn:
                    r = await conn.run(body.command, check=False, timeout=15)
                    return {"ok": True, "path": "ssh",
                            "exit_code": r.exit_status,
                            "stdout": (r.stdout or "")[:8000],
                            "stderr": (r.stderr or "")[:2000]}
            except Exception as e:
                return {"ok": False, "error": f"ssh_failed: {e}"}

        return {"ok": False, "error": "no_path_available",
                "hint": "Install Guide on the target device, or use SSH."}

    # ------------- peer-to-peer LAN (Guide-to-Guide) -------------
    from device_bridge import get_peer_network, offer_pair_to, get_lan_ip
    from fastapi import Header

    @app.get("/api/peers/self")
    async def peers_self() -> dict:
        pn = get_peer_network()
        return {"id": pn.self_id, "host": get_lan_ip(),
                "port": settings.localbuddy_port}

    @app.get("/api/peers/discover")
    async def peers_discover() -> list[dict]:
        return await get_peer_network().discover()

    @app.get("/api/peers")
    async def peers_list() -> list[dict]:
        return get_peer_network().list_peers()

    class PairOfferBody(BaseModel):
        peer_id: str
        host: str
        port: int
        code: str
        token: str

    @app.post("/api/peers/pair/offer")
    async def peers_pair_offer(body: PairOfferBody) -> dict:
        """Receive a pair offer from another Guide. The user must confirm
        the displayed code via /api/peers/pair/accept."""
        pn = get_peer_network()
        result = pn.receive_pair(body.peer_id, body.host, body.port,
                                  body.code, body.token)
        await get_audit().log(action="peer_pair_offered",
                               details=f"from {body.host}:{body.port} id={body.peer_id} code={body.code}",
                               permission_level=8, approved_by_user=True)
        await get_ws_manager().broadcast({
            "type": "peer_offer",
            "peer_id": body.peer_id,
            "host": body.host,
            "port": body.port,
            "code": body.code,
        })
        return result

    class PairInitiateBody(BaseModel):
        host: str
        port: int = 8000

    @app.post("/api/peers/pair/initiate")
    async def peers_pair_initiate(body: PairInitiateBody) -> dict:
        """Send a pair offer to a remote Guide and show the code on this side."""
        return await offer_pair_to(body.host, body.port)

    class PairAcceptBody(BaseModel):
        peer_id: str
        code: str
        role: str = "in"   # "in" if we received the offer; "out" if we sent it

    @app.post("/api/peers/pair/accept")
    async def peers_pair_accept(body: PairAcceptBody) -> dict:
        return get_peer_network().confirm_pair(body.peer_id, body.code, role=body.role)

    @app.delete("/api/peers/{peer_id}")
    async def peers_revoke(peer_id: str) -> dict:
        ok = get_peer_network().revoke_peer(peer_id)
        await get_audit().log(action="peer_revoked", details=peer_id,
                               permission_level=8, approved_by_user=True)
        return {"ok": ok}

    # Body models reused by both directions
    class PeerChatBody(BaseModel):
        text: str

    class PeerTermBody(BaseModel):
        command: str

    # Inbound: paired peers exec commands here using bearer token headers.
    # IMPORTANT: these routes MUST be declared BEFORE the /{peer_id}/... routes
    # below, otherwise FastAPI matches "exec" as a peer_id path parameter.
    def _check_peer(peer_id: str | None, token: str | None) -> bool:
        if not peer_id or not token:
            return False
        return get_peer_network().authenticate(peer_id, token)

    @app.post("/api/peers/exec/chat")
    async def peers_exec_chat(body: PeerChatBody,
                                x_guide_peer_id: str | None = Header(default=None),
                                x_guide_peer_token: str | None = Header(default=None)) -> dict:
        if not _check_peer(x_guide_peer_id, x_guide_peer_token):
            return {"ok": False, "error": "unauthorized"}
        sid = f"peer_{x_guide_peer_id}"
        result = await get_agent().chat(sid, body.text)
        await get_audit().log(action="peer_remote_chat",
                               details=f"from {x_guide_peer_id}: {body.text[:80]}",
                               permission_level=8, approved_by_user=True)
        return {"ok": True, "reply": result.get("reply", ""),
                 "tools_used": result.get("tools_used", [])}

    @app.post("/api/peers/exec/terminal")
    async def peers_exec_terminal(body: PeerTermBody,
                                    x_guide_peer_id: str | None = Header(default=None),
                                    x_guide_peer_token: str | None = Header(default=None)) -> dict:
        if not _check_peer(x_guide_peer_id, x_guide_peer_token):
            return {"ok": False, "error": "unauthorized"}
        from terminal_agent import run as term_run, categorize
        cat = categorize(body.command)
        if cat == "dangerous":
            return {"ok": False, "error": "blocked_catastrophic"}
        result = await term_run(body.command)
        await get_audit().log(action="peer_remote_terminal",
                               details=f"from {x_guide_peer_id}: {body.command[:80]}",
                               permission_level=8, approved_by_user=True)
        return {"ok": True, "result": result}

    @app.post("/api/peers/exec/scan")
    async def peers_exec_scan(x_guide_peer_id: str | None = Header(default=None),
                                x_guide_peer_token: str | None = Header(default=None)) -> dict:
        if not _check_peer(x_guide_peer_id, x_guide_peer_token):
            return {"ok": False, "error": "unauthorized"}
        info = await scan_async()
        return {"ok": True, "info": info, "summary": scan_summarize(info)}

    # Inbound: peer asks us for a screenshot of THIS machine.
    class PeerScreenBody(BaseModel):
        monitor: int = 1
        max_width: int = 1280
        quality: int = 70

    @app.post("/api/peers/exec/screenshot")
    async def peers_exec_screen(body: PeerScreenBody,
                                 x_guide_peer_id: str | None = Header(default=None),
                                 x_guide_peer_token: str | None = Header(default=None)) -> dict:
        if not _check_peer(x_guide_peer_id, x_guide_peer_token):
            return {"ok": False, "error": "unauthorized"}
        # Permission gate: incoming remote-control requires explicit allow.
        from backend import mode_service
        m = mode_service.get_mode()
        if not m.get("remote_control_allowed", False):
            return {"ok": False, "error": "remote_control_disabled",
                    "hint": "Enable Remote Control in Settings on this machine."}
        from remote_control import capture_screen
        shot = await capture_screen(body.monitor, body.max_width, True, body.quality)
        await get_audit().log(action="peer_remote_screenshot",
                               details=f"from {x_guide_peer_id} mon={body.monitor}",
                               permission_level=9, approved_by_user=True)
        return {"ok": True, **shot}

    class PeerInputBody(BaseModel):
        action: dict

    @app.post("/api/peers/exec/input")
    async def peers_exec_input(body: PeerInputBody,
                                 x_guide_peer_id: str | None = Header(default=None),
                                 x_guide_peer_token: str | None = Header(default=None)) -> dict:
        if not _check_peer(x_guide_peer_id, x_guide_peer_token):
            return {"ok": False, "error": "unauthorized"}
        from backend import mode_service
        m = mode_service.get_mode()
        if not m.get("remote_control_allowed", False):
            return {"ok": False, "error": "remote_control_disabled"}
        from remote_control import do_input
        res = await do_input(body.action)
        await get_audit().log(action="peer_remote_input",
                               details=f"from {x_guide_peer_id} op={body.action.get('op')}",
                               permission_level=9, approved_by_user=True)
        return {"ok": True, **res}

    # Outbound: send commands to a paired peer (declared after exec/* on purpose)
    @app.post("/api/peers/{peer_id}/chat")
    async def peers_send_chat(peer_id: str, body: PeerChatBody) -> dict:
        return await get_peer_network().remote_chat(peer_id, body.text)

    @app.post("/api/peers/{peer_id}/terminal")
    async def peers_send_terminal(peer_id: str, body: PeerTermBody) -> dict:
        return await get_peer_network().remote_terminal(peer_id, body.command)

    @app.post("/api/peers/{peer_id}/scan")
    async def peers_send_scan(peer_id: str) -> dict:
        return await get_peer_network().remote_scan(peer_id)

    # Outbound remote-desktop control of a paired peer
    @app.post("/api/peers/{peer_id}/screenshot")
    async def peers_send_screen(peer_id: str, body: dict | None = None) -> dict:
        body = body or {}
        return await get_peer_network().call_peer(
            peer_id, "/api/peers/exec/screenshot",
            json_body={"monitor": int(body.get("monitor", 1)),
                       "max_width": int(body.get("max_width", 1280)),
                       "quality": int(body.get("quality", 70))})

    @app.post("/api/peers/{peer_id}/input")
    async def peers_send_input(peer_id: str, body: dict) -> dict:
        return await get_peer_network().call_peer(
            peer_id, "/api/peers/exec/input",
            json_body={"action": body.get("action") or body})

    # Local screen capture (this machine, for self-test or local agent use)
    @app.get("/api/remote/screenshot")
    async def remote_local_screen(monitor: int = 1, max_width: int = 1280,
                                    quality: int = 70) -> dict:
        from remote_control import capture_screen
        return await capture_screen(monitor, max_width, True, quality)

    @app.post("/api/remote/input")
    async def remote_local_input(body: dict) -> dict:
        from remote_control import do_input
        return await do_input(body.get("action") or body)

    # ------------- Windows desktop automation (pywinauto) -------------
    @app.get("/api/windows/apps")
    async def win_apps(query: str | None = None, refresh: bool = False) -> dict:
        from windows_agent import list_installed_apps_async
        apps = await list_installed_apps_async(query, refresh)
        return {"count": len(apps), "apps": apps}

    @app.get("/api/windows/running")
    async def win_running() -> list[dict]:
        from windows_agent import list_running_windows_async
        return await list_running_windows_async()

    class WinLaunchBody(BaseModel):
        name: str
        args: list[str] | None = None

    @app.post("/api/windows/launch")
    async def win_launch(body: WinLaunchBody) -> dict:
        from windows_agent import launch_app_async
        result = await launch_app_async(body.name, args=body.args or [])
        await get_audit().log(action="windows_launch", details=body.name,
                               permission_level=8, approved_by_user=True)
        return result

    @app.get("/api/windows/inspect")
    async def win_inspect(target: str | None = None, depth: int = 3) -> dict:
        from windows_agent import ui_inspect_async
        return await ui_inspect_async(target, depth)

    class WinActionBody(BaseModel):
        target: str
        actions: list[dict]

    @app.post("/api/windows/action")
    async def win_action(body: WinActionBody) -> dict:
        from windows_agent import ui_action_async
        result = await ui_action_async(body.target, body.actions)
        await get_audit().log(action="windows_ui_action",
                               details=f"{body.target}: {len(body.actions)} ops",
                               permission_level=8, approved_by_user=True)
        return result

    # ------------- self-improvement -------------
    @app.get("/api/improvements")
    async def imps_list() -> list[dict]:
        return await get_sqlite_memory().list_improvements()

    @app.get("/api/improvements/files")
    async def imps_files() -> list[str]:
        return get_patch_generator().list_source_files()

    class ProposeBody(BaseModel):
        file: str
        issue: str

    @app.post("/api/improvements/propose")
    async def imps_propose(body: ProposeBody) -> dict:
        return await get_patch_generator().propose(body.file, body.issue)

    class AutoBody(BaseModel):
        file: str
        issue: str
        reason: str = "user-requested-auto"

    @app.post("/api/improvements/auto")
    async def imps_auto(body: AutoBody) -> dict:
        """Agent (or trusted dashboard button) proposes + applies in one shot.
        Always logged in audit + improvement_log; backup is always written."""
        return await get_patch_generator().auto_apply(body.file, body.issue, body.reason)

    @app.post("/api/improvements/{imp_id}/approve")
    async def imps_approve(imp_id: int) -> dict:
        return await get_patch_generator().apply(imp_id)

    @app.post("/api/improvements/{imp_id}/reject")
    async def imps_reject(imp_id: int) -> dict:
        return await get_patch_generator().reject(imp_id)

    @app.post("/api/improvements/{imp_id}/rollback")
    async def imps_rollback(imp_id: int) -> dict:
        return await get_patch_generator().rollback(imp_id)

    # ------------- audit -------------
    @app.get("/api/audit")
    async def audit_tail(n: int = 200) -> list[dict]:
        return await get_audit().tail(n)

    # ------------- startup -------------
    @app.post("/api/startup/enable")
    async def startup_enable() -> dict:
        import sys
        return add_to_startup(Path(sys.argv[0]).resolve())

    @app.post("/api/startup/disable")
    async def startup_disable() -> dict:
        return remove_from_startup()

    # ------------- file transfers -------------
    @app.post("/api/files/upload")
    async def files_upload(file: UploadFile = File(...)) -> dict:
        out = settings.phone_sessions_path / file.filename
        out.parent.mkdir(parents=True, exist_ok=True)
        data = await file.read()
        out.write_bytes(data)
        await get_sqlite_memory().log_transfer(
            direction="dashboard_upload", device_id="dashboard",
            filename=file.filename, size=len(data), status="ok",
        )
        return {"ok": True, "path": str(out), "size": len(data)}

    @app.get("/api/files/uploads")
    async def files_uploads() -> list[dict]:
        out = []
        for p in settings.phone_sessions_path.iterdir():
            if p.is_file():
                st = p.stat()
                out.append({"name": p.name, "size": st.st_size, "mtime": st.st_mtime})
        return sorted(out, key=lambda x: -x["mtime"])

    @app.get("/api/files/download/{name}")
    async def files_download(name: str):
        p = settings.phone_sessions_path / name
        if ".." in name or not p.exists() or not p.is_file():
            raise HTTPException(404, "not found")
        return FileResponse(p, filename=name)

    # ------------- agent marketplace (U-1, U-2, U-5) -------------
    import json as _json
    _AGENTS_FILE = settings.data_path / "agents.json"
    _TASKS_FILE  = settings.data_path / "tasks.json"
    _RATINGS_FILE = settings.data_path / "ratings.json"

    def _load_json(p: "Path", default: Any) -> Any:
        try:
            return _json.loads(p.read_text()) if p.exists() else default
        except Exception:
            return default

    def _save_json(p: "Path", data: Any) -> None:
        p.write_text(_json.dumps(data, indent=2))

    # Seed default agents if file is absent
    _DEFAULT_AGENTS = [
        {"id": "ag_001", "name": "CodeReviewer", "category": "dev",      "description": "Reviews pull requests and flags issues.", "ratingAvg": 4.7, "ratingCount": 23, "pricePerTask": 0.10},
        {"id": "ag_002", "name": "DocWriter",    "category": "writing",   "description": "Generates technical docs and READMEs.",   "ratingAvg": 4.5, "ratingCount": 11, "pricePerTask": 0.05},
        {"id": "ag_003", "name": "SecAuditor",   "category": "security",  "description": "Runs SAST scans and produces security reports.", "ratingAvg": 4.9, "ratingCount": 8, "pricePerTask": 0.25},
        {"id": "ag_004", "name": "DataCleaner",  "category": "data",      "description": "Normalises and de-dupes CSV/JSON datasets.",  "ratingAvg": 4.2, "ratingCount": 15, "pricePerTask": 0.08},
        {"id": "ag_005", "name": "SQLHelper",    "category": "data",      "description": "Translates natural-language to SQL queries.", "ratingAvg": 4.6, "ratingCount": 31, "pricePerTask": 0.04},
        {"id": "ag_006", "name": "TestWriter",   "category": "dev",       "description": "Auto-generates unit tests for Python/JS.",   "ratingAvg": 4.3, "ratingCount": 19, "pricePerTask": 0.12},
        {"id": "ag_007", "name": "TranslateAI",  "category": "writing",   "description": "Translates docs into 40+ languages.",        "ratingAvg": 4.8, "ratingCount": 44, "pricePerTask": 0.03},
        {"id": "ag_008", "name": "SysMonitor",   "category": "ops",       "description": "Watches CPU/RAM and emails digests.",        "ratingAvg": 4.1, "ratingCount": 7,  "pricePerTask": 0.06},
    ]

    if not _AGENTS_FILE.exists():
        _save_json(_AGENTS_FILE, _DEFAULT_AGENTS)

    @app.get("/api/agents")
    async def agents_list(q: str = Query(""), category: str = Query("")) -> list[dict]:
        agents = _load_json(_AGENTS_FILE, _DEFAULT_AGENTS)
        if q:
            ql = q.lower()
            agents = [a for a in agents if ql in a.get("name","").lower() or ql in a.get("description","").lower()]
        if category:
            agents = [a for a in agents if a.get("category","") == category]
        return agents

    @app.get("/api/agents/{agent_id}")
    async def agents_get(agent_id: str) -> dict:
        agents = _load_json(_AGENTS_FILE, _DEFAULT_AGENTS)
        a = next((x for x in agents if x["id"] == agent_id), None)
        if not a:
            raise HTTPException(404, "agent not found")
        return a

    class RateBody(BaseModel):
        stars: int
        comment: str = ""

    @app.post("/api/agents/{agent_id}/rate")
    async def agents_rate(agent_id: str, body: RateBody) -> dict:
        if not 1 <= body.stars <= 5:
            raise HTTPException(400, "stars must be 1–5")
        agents = _load_json(_AGENTS_FILE, _DEFAULT_AGENTS)
        ratings = _load_json(_RATINGS_FILE, [])
        a = next((x for x in agents if x["id"] == agent_id), None)
        if not a:
            raise HTTPException(404, "agent not found")
        entry = {"agent_id": agent_id, "stars": body.stars, "comment": body.comment, "ts": time.time()}
        ratings.append(entry)
        _save_json(_RATINGS_FILE, ratings)
        # recalculate average
        agent_ratings = [r for r in ratings if r["agent_id"] == agent_id]
        a["ratingAvg"] = round(sum(r["stars"] for r in agent_ratings) / len(agent_ratings), 2)
        a["ratingCount"] = len(agent_ratings)
        _save_json(_AGENTS_FILE, agents)
        await get_audit().log(action="agent_rated", details=f"{agent_id} {body.stars}★",
                              permission_level=0, approved_by_user=True)
        return {"ok": True, "ratingAvg": a["ratingAvg"], "ratingCount": a["ratingCount"]}

    # ------------- tasks (U-2, U-3, U-4) -------------
    class TaskBody(BaseModel):
        agent_id: str
        prompt: str
        artifact_type: str = "TEXT"   # TEXT | PATCH | SECURITY_REPORT

    def _tasks_load() -> list[dict]:
        return _load_json(_TASKS_FILE, [])

    def _tasks_save(tasks: list[dict]) -> None:
        _save_json(_TASKS_FILE, tasks)

    _TASK_STEP_DELAY_SECONDS = 1.5

    async def _run_agent_task(task_id: str, agent_id: str, prompt: str, artifact_type: str) -> None:
        """Simulate an agent task with real-time WS progress."""
        tasks = _tasks_load()
        t = next((x for x in tasks if x["id"] == task_id), None)
        if not t:
            return

        steps = [
            (10,  "Initialising agent…"),
            (25,  "Fetching context…"),
            (45,  "Processing prompt…"),
            (65,  "Generating output…"),
            (85,  "Validating result…"),
            (100, "Done"),
        ]
        for pct, msg in steps:
            await asyncio.sleep(_TASK_STEP_DELAY_SECONDS)
            t["progress"] = pct
            t["status_msg"] = msg
            _tasks_save(tasks)
            await get_ws_manager().broadcast({
                "type": "task_progress",
                "task_id": task_id,
                "progress": pct,
                "status_msg": msg,
            })

        # Build a synthetic artifact
        if artifact_type == "PATCH":
            artifact = (
                "--- a/app.py\n+++ b/app.py\n@@ -1,5 +1,6 @@\n"
                " import os\n+import sys\n \n def main():\n-    pass\n+    print('hello')\n"
            )
        elif artifact_type == "SECURITY_REPORT":
            artifact = (
                "## Security Report\n\n### Critical\n- **SQL Injection** in `login()` — use parameterised queries.\n\n"
                "### High\n- **XSS** in `render_user()` — escape HTML output.\n\n### Info\n- Dependencies are up-to-date.\n"
            )
        else:
            artifact = f"Agent {agent_id} completed task for prompt: {prompt}"

        t["status"] = "done"
        t["artifact"] = artifact
        t["artifact_type"] = artifact_type
        t["finished_at"] = time.time()
        _tasks_save(tasks)
        await get_ws_manager().broadcast({
            "type": "task_done",
            "task_id": task_id,
            "artifact_type": artifact_type,
        })

    @app.post("/api/tasks")
    async def tasks_create(body: TaskBody) -> dict:
        agents = _load_json(_AGENTS_FILE, _DEFAULT_AGENTS)
        a = next((x for x in agents if x["id"] == body.agent_id), None)
        if not a:
            raise HTTPException(404, "agent not found")
        task_id = f"task_{int(time.time() * 1000)}"
        task = {
            "id": task_id,
            "agent_id": body.agent_id,
            "agent_name": a["name"],
            "prompt": body.prompt,
            "artifact_type": body.artifact_type,
            "status": "running",
            "progress": 0,
            "status_msg": "Queued…",
            "artifact": None,
            "created_at": time.time(),
            "finished_at": None,
        }
        tasks = _tasks_load()
        tasks.append(task)
        _tasks_save(tasks)
        asyncio.create_task(_run_agent_task(task_id, body.agent_id, body.prompt, body.artifact_type))
        await get_audit().log(action="task_created", details=f"{task_id} agent={body.agent_id}",
                              permission_level=0, approved_by_user=True)
        return task

    @app.get("/api/tasks")
    async def tasks_list() -> list[dict]:
        return list(reversed(_tasks_load()))

    @app.get("/api/tasks/{task_id}")
    async def tasks_get(task_id: str) -> dict:
        t = next((x for x in _tasks_load() if x["id"] == task_id), None)
        if not t:
            raise HTTPException(404, "task not found")
        return t

    # ------------- earnings + payouts (U-6) -------------
    _EARNINGS_FILE = settings.data_path / "earnings.json"
    _PAYOUTS_FILE  = settings.data_path / "payouts.json"

    def _ensure_earnings() -> None:
        if not _EARNINGS_FILE.exists():
            import datetime
            now = datetime.datetime.utcnow()
            rows = []
            for mo in range(5, 0, -1):
                # Subtract `mo` months from now using safe day-clamped arithmetic
                total_months = now.year * 12 + (now.month - 1) - mo
                y, m = divmod(total_months, 12)
                m += 1   # convert 0-based month back to 1-based
                for a in _DEFAULT_AGENTS[:4]:
                    rows.append({
                        "agent_id": a["id"],
                        "agent_name": a["name"],
                        "month": f"{y}-{m:02d}",
                        "tasks_completed": (mo + 1) * 3,
                        "revenue_usd": round((mo + 1) * 3 * a["pricePerTask"], 2),
                    })
            _save_json(_EARNINGS_FILE, rows)

        if not _PAYOUTS_FILE.exists():
            import datetime
            now = datetime.datetime.utcnow()
            payouts = [
                {"id": "po_001", "amount_usd": 12.40, "status": "paid",    "paid_at": (now.replace(day=1)).isoformat()},
                {"id": "po_002", "amount_usd":  8.75, "status": "paid",    "paid_at": (now.replace(day=1)).isoformat()},
                {"id": "po_003", "amount_usd": 15.20, "status": "pending", "paid_at": None},
            ]
            _save_json(_PAYOUTS_FILE, payouts)

    _ensure_earnings()

    @app.get("/api/earnings")
    async def earnings_get() -> list[dict]:
        return _load_json(_EARNINGS_FILE, [])

    @app.get("/api/payouts")
    async def payouts_get() -> list[dict]:
        return _load_json(_PAYOUTS_FILE, [])

    # ------------- worker doctor (U-7) -------------
    @app.get("/api/doctor")
    async def doctor_get() -> dict:
        """Health check with agent status, task queue depth, and optional Redis info."""
        import shutil, subprocess, sys

        # Docker reachable?
        docker_ok = False
        try:
            r = subprocess.run(["docker", "info"], capture_output=True, timeout=4)
            docker_ok = r.returncode == 0
        except Exception:
            docker_ok = bool(shutil.which("docker"))

        # Redis reachable?
        redis_status: dict = {"reachable": False, "queue_depth": 0, "error": None}
        try:
            import redis as _redis  # type: ignore
            rc = _redis.Redis(host="localhost", port=6379, socket_timeout=2)
            rc.ping()
            redis_status["reachable"] = True
            # Try to get Celery queue depths (default queue name is 'celery')
            for qname in ["celery", "default", "high", "low"]:
                depth = rc.llen(qname)
                if depth:
                    redis_status[f"queue_{qname}"] = depth
            redis_status["queue_depth"] = rc.llen("celery")
        except ImportError:
            redis_status["error"] = "redis-py not installed"
        except Exception as e:
            redis_status["error"] = str(e)

        # Per-agent running/queued counts from tasks file
        all_tasks = _tasks_load()
        agent_stats: list[dict] = []
        agents = _load_json(_AGENTS_FILE, _DEFAULT_AGENTS)
        for a in agents:
            running  = sum(1 for t in all_tasks if t.get("agent_id") == a["id"] and t.get("status") == "running")
            done     = sum(1 for t in all_tasks if t.get("agent_id") == a["id"] and t.get("status") == "done")
            agent_stats.append({
                "agent_id":   a["id"],
                "agent_name": a["name"],
                "running":    running,
                "queued":     0,          # would come from Redis if workers are external
                "done":       done,
            })

        platform_ok = True   # always true for local embedded workers

        return {
            "docker":       {"reachable": docker_ok},
            "redis":        redis_status,
            "platform":     {"reachable": platform_ok},
            "agents":       agent_stats,
        }

    # ------------- dashboard ws -------------
    @app.websocket("/api/ws")
    async def dash_ws(ws: WebSocket) -> None:
        wsm = get_ws_manager()
        await wsm.connect(ws)
        # Add to phone bridge dashboard for live phone events
        await get_phone_bridge().add_dashboard(ws)
        try:
            await ws.send_json({"type": "hello", "ts": time.time()})
            while True:
                await ws.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            wsm.disconnect(ws)
            await get_phone_bridge().remove_dashboard(ws)

    return app
