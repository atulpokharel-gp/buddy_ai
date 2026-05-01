"""Guide TUI — animated terminal interface.

Run after the Guide server is up:
  python -m desktop_ui.tui_app                 (connects to local server)
  python -m desktop_ui.tui_app --host x.x.x.x  (connects to peer)
  python main.py --tui                         (start server + TUI together)

Requires: textual, httpx, websockets (already pinned).
"""
from __future__ import annotations
import asyncio
import json
import os
import sys
from datetime import datetime
from itertools import cycle

import httpx
import websockets
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, Container
from textual.reactive import reactive
from textual.widgets import Header, Footer, Static, Input, RichLog, Label
from rich.text import Text
from rich.align import Align
from rich.panel import Panel


# ---------- ASCII orb frames (animated) ----------
ORB_FRAMES = [
r"""        .o*°*o.
      o*       *o
    .*           *.
    *    GUIDE    *
    .*           *.
      o*       *o
        '°*o*°'""",
r"""        .o°*°o.
      o*  ·  ·*o
    .*  ·   ·  *.
    *  · GUIDE ·*
    .*  ·   ·  *.
      o*  ·  ·*o
        '°o*o°'""",
r"""        .*°*°*.
      *·       ·*
    *·   ()   ·*
    *   GUIDE   *
    *·   ()   ·*
      *·       ·*
        '°*°*°'""",
r"""        .o*~*o.
      o~  ●  ~o
    .~   ◉    ~.
    ~  GUIDE  ~
    .~   ◉    ~.
      o~  ●  ~o
        '~o~o~'""",
]

ACCENT = "magenta"
DIM = "grey50"
OK = "green"
WARN = "yellow"
ERR = "red"


class OrbWidget(Static):
    """Animated orb."""
    state = reactive("idle")  # idle | thinking | listening | error

    def on_mount(self) -> None:
        self._frames = cycle(ORB_FRAMES)
        self.set_interval(0.25, self._tick)

    def _tick(self) -> None:
        frame = next(self._frames)
        color = {
            "idle": "magenta",
            "thinking": "yellow",
            "listening": "cyan",
            "error": "red",
            "ok": "green",
        }.get(self.state, "magenta")
        text = Text(frame, style=f"bold {color}")
        self.update(Align.center(text, vertical="middle"))


class StatusBar(Static):
    info = reactive({})

    def render(self):
        i = self.info or {}
        ok = i.get("ok", False)
        provider = i.get("ai_provider", "?")
        cpu = i.get("system", {}).get("cpu_percent", 0)
        mem = i.get("system", {}).get("memory_percent", 0)
        stop = i.get("stop", {}).get("stopped", False)
        peer_id = i.get("_peer_id", "")
        peers = i.get("_peers", 0)
        bits = []
        bits.append(f"[bold {OK if ok else ERR}]●[/] guide")
        bits.append(f"[{DIM}]provider:[/] {provider}")
        bits.append(f"[{DIM}]cpu:[/] {cpu:.0f}%")
        bits.append(f"[{DIM}]mem:[/] {mem:.0f}%")
        if stop:
            bits.append(f"[{ERR}]STOPPED[/]")
        else:
            bits.append(f"[{OK}]READY[/]")
        bits.append(f"[{DIM}]peers:[/] {peers}")
        if peer_id:
            bits.append(f"[{DIM}]id:[/] {peer_id[-10:]}")
        return "  ".join(bits)


class GuideTUI(App):
    CSS = """
    Screen { background: #0a0a14; }
    Header { background: #1a1230; color: #c4b5fd; }
    Footer { background: #1a1230; color: #c4b5fd; }
    #left { width: 38%; border: round magenta; padding: 0 1; }
    #right { width: 1fr; }
    #orb { height: 11; }
    #status { height: 1; padding: 0 1; }
    #log { border: round #444; }
    #chat { border: round #444; height: 1fr; }
    #peers { height: 8; border: round cyan; padding: 0 1; }
    #info { height: 1fr; border: round #444; padding: 0 1; }
    Input { background: #1a1230; border: round magenta; }
    """

    BINDINGS = [
        ("ctrl+c", "quit", "Quit"),
        ("ctrl+s", "stop", "Emergency Stop"),
        ("ctrl+r", "resume", "Resume"),
        ("f5", "scan", "Scan PC"),
        ("f6", "discover", "Discover peers"),
    ]

    def __init__(self, base_url: str = "http://127.0.0.1:8000") -> None:
        super().__init__()
        self.base_url = base_url.rstrip("/")
        self.session_id: str | None = None
        self._http: httpx.AsyncClient | None = None
        self._ws_task: asyncio.Task | None = None

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal():
            with Vertical(id="left"):
                yield OrbWidget(id="orb")
                yield StatusBar(id="status")
                yield Static(id="info", expand=True)
                yield Static(id="peers", expand=True)
            with Vertical(id="right"):
                yield RichLog(id="chat", highlight=True, markup=True, wrap=True)
                yield RichLog(id="log", highlight=True, markup=True, wrap=True, max_lines=200)
                yield Input(placeholder="Talk to Guide… (Enter to send)  · /scan /discover /pair host port /peers /stop /resume", id="prompt")
        yield Footer()

    async def on_mount(self) -> None:
        self._http = httpx.AsyncClient(timeout=60)
        self.query_one("#chat", RichLog).write(f"[bold {ACCENT}]GUIDE[/] connected to [bold]{self.base_url}[/]")
        self.set_interval(3.0, self.refresh_status)
        self.set_interval(8.0, self.refresh_peers)
        self.set_interval(8.0, self.refresh_info)
        await self.refresh_status()
        await self.refresh_info()
        await self.refresh_peers()
        self._ws_task = asyncio.create_task(self._ws_listen())

    async def on_unmount(self) -> None:
        if self._ws_task:
            self._ws_task.cancel()
        if self._http:
            await self._http.aclose()

    # ----- API helpers -----
    async def api_get(self, path: str) -> dict | list:
        try:
            r = await self._http.get(self.base_url + path)
            return r.json()
        except Exception as e:
            return {"error": str(e)}

    async def api_post(self, path: str, body: dict | None = None) -> dict:
        try:
            r = await self._http.post(self.base_url + path, json=body or {})
            return r.json()
        except Exception as e:
            return {"error": str(e)}

    # ----- refreshers -----
    async def refresh_status(self) -> None:
        data = await self.api_get("/health")
        if isinstance(data, dict):
            try:
                self_info = await self.api_get("/api/peers/self")
                data["_peer_id"] = (self_info or {}).get("id", "") if isinstance(self_info, dict) else ""
                peers = await self.api_get("/api/peers")
                data["_peers"] = len(peers) if isinstance(peers, list) else 0
            except Exception:
                pass
            self.query_one("#status", StatusBar).info = data
            stopped = (data.get("stop") or {}).get("stopped", False)
            self.query_one("#orb", OrbWidget).state = "error" if stopped else "idle"

    async def refresh_info(self) -> None:
        sys_info = await self.api_get("/api/system/info")
        if not isinstance(sys_info, dict) or not sys_info:
            self.query_one("#info", Static).update(f"[{DIM}]No system info yet. Press F5 to scan.[/]")
            return
        os_ = (sys_info.get("os") or {})
        host = (sys_info.get("host") or {})
        cpu = (sys_info.get("cpu") or {})
        mem = (sys_info.get("memory") or {})
        gpu = (sys_info.get("gpu") or [])
        net = (sys_info.get("network") or {})
        lines = [
            f"[bold {ACCENT}]This machine[/]",
            f"  host    : {host.get('hostname', '?')}",
            f"  os      : {os_.get('system', '?')} {os_.get('release', '')}",
            f"  cpu     : {cpu.get('logical_cores', '?')} cores",
            f"  ram     : {mem.get('total_gb', '?')} GB",
        ]
        if gpu:
            g = gpu[0]
            lines.append(f"  gpu     : {g.get('name', '?')}")
        if net:
            lines.append(f"  ip      : {net.get('private_ip', '?')}")
        self.query_one("#info", Static).update("\n".join(lines))

    async def refresh_peers(self) -> None:
        peers = await self.api_get("/api/peers")
        if not isinstance(peers, list) or not peers:
            self.query_one("#peers", Static).update(f"[{DIM}]No paired peers. F6 to discover, /pair <host> [port] to invite.[/]")
            return
        lines = [f"[bold cyan]Paired peers[/]"]
        for p in peers:
            lines.append(f"  · {p.get('peer_id','?')[-12:]}  {p.get('host')}:{p.get('port')}")
        self.query_one("#peers", Static).update("\n".join(lines))

    # ----- WS listen -----
    async def _ws_listen(self) -> None:
        url = self.base_url.replace("http", "ws") + "/api/ws"
        try:
            async with websockets.connect(url) as ws:
                self._log(f"[{OK}]ws connected[/]")
                async for raw in ws:
                    try:
                        m = json.loads(raw)
                    except Exception:
                        continue
                    t = m.get("type", "")
                    if t == "stopped":
                        self._log(f"[{ERR}]STOPPED:[/] {m.get('reason','')}")
                    elif t == "resumed":
                        self._log(f"[{OK}]Resumed[/]")
                    elif t == "system_scanned":
                        await self.refresh_info()
                        self._log(f"[{OK}]system scanned[/]")
                    elif t == "mode_changed":
                        self._log(f"[{ACCENT}]mode:[/] {m.get('mode','?')}")
                    elif t == "peer_offer":
                        self._log(f"[bold yellow]Peer offer[/] from {m.get('host')}:{m.get('port')} code=[bold]{m.get('code')}[/] id={m.get('peer_id','')[-10:]}")
                        self._log(f"  → /accept {m.get('peer_id')} {m.get('code')}")
                    elif t == "file_received":
                        self._log(f"[{OK}]file received:[/] {m.get('path','')}")
        except Exception as e:
            self._log(f"[{ERR}]ws error:[/] {e}")
            await asyncio.sleep(3)
            self._ws_task = asyncio.create_task(self._ws_listen())

    def _log(self, msg: str) -> None:
        try:
            self.query_one("#log", RichLog).write(f"[{DIM}]{datetime.now():%H:%M:%S}[/] {msg}")
        except Exception:
            pass

    def _chat_log(self, role: str, text: str) -> None:
        c = self.query_one("#chat", RichLog)
        if role == "user":
            c.write(f"[bold cyan]you[/] {text}")
        elif role == "assistant":
            c.write(f"[bold magenta]guide[/] {text}\n")
        else:
            c.write(f"[{DIM}]{role}[/] {text}")

    # ----- input handling -----
    async def on_input_submitted(self, event: Input.Submitted) -> None:
        text = (event.value or "").strip()
        event.input.value = ""
        if not text:
            return
        if text.startswith("/"):
            await self._handle_command(text)
            return
        self._chat_log("user", text)
        self.query_one("#orb", OrbWidget).state = "thinking"
        try:
            r = await self.api_post("/api/chat/message",
                                     {"text": text, "session_id": self.session_id})
            if isinstance(r, dict):
                self.session_id = r.get("session_id") or self.session_id
                self._chat_log("assistant", r.get("reply", "(no reply)"))
        finally:
            self.query_one("#orb", OrbWidget).state = "idle"

    async def _handle_command(self, line: str) -> None:
        parts = line.strip().split()
        cmd = parts[0].lstrip("/").lower()
        args = parts[1:]
        if cmd in ("quit", "exit"):
            self.exit()
        elif cmd == "stop":
            await self.api_post("/api/stop", {"reason": "tui"})
            self._log("stop sent")
        elif cmd == "resume":
            await self.api_post("/api/resume")
            self._log("resume sent")
        elif cmd == "scan":
            self._log("scanning…")
            r = await self.api_post("/api/system/scan")
            self._log(f"scan: {(r or {}).get('summary', 'done')[:140]}")
            await self.refresh_info()
        elif cmd == "discover":
            self._log("discovering peers…")
            peers = await self.api_get("/api/peers/discover")
            if isinstance(peers, list) and peers:
                for p in peers:
                    self._log(f"  found {p.get('host','?')}: id={p.get('id','')[-10:]}")
            else:
                self._log("  no peers found on LAN")
        elif cmd == "pair" and args:
            host = args[0]
            port = int(args[1]) if len(args) > 1 else 8000
            r = await self.api_post("/api/peers/pair/initiate", {"host": host, "port": port})
            self._log(f"pair offer sent: code=[bold]{(r or {}).get('code','?')}[/]")
            self._log(f"  on remote, run: /accept {(r or {}).get('peer_id','?')} <code>")
        elif cmd == "accept" and len(args) >= 2:
            peer_id, code = args[0], args[1]
            r = await self.api_post("/api/peers/pair/accept",
                                     {"peer_id": peer_id, "code": code, "role": "in"})
            self._log(f"accept: {r}")
            await self.refresh_peers()
        elif cmd == "peers":
            await self.refresh_peers()
        elif cmd == "remote" and len(args) >= 2:
            peer_id = args[0]
            text = " ".join(args[1:])
            self._log(f"→ remote {peer_id[-10:]}: {text}")
            r = await self.api_post(f"/api/peers/{peer_id}/chat", {"text": text})
            self._log(f"← {(r or {}).get('data', r)}")
        elif cmd == "rterm" and len(args) >= 2:
            peer_id = args[0]
            cmdline = " ".join(args[1:])
            r = await self.api_post(f"/api/peers/{peer_id}/terminal", {"command": cmdline})
            self._log(f"rterm: {r}")
        elif cmd == "help":
            self._log("[bold]commands[/]: /scan /discover /pair host [port] /accept id code /peers /remote id text /rterm id cmd /stop /resume /quit")
        else:
            self._log(f"unknown command: /{cmd}  (try /help)")

    # ----- key actions -----
    async def action_stop(self) -> None:
        await self.api_post("/api/stop", {"reason": "tui_keybind"})
        self._log("stop")

    async def action_resume(self) -> None:
        await self.api_post("/api/resume")
        self._log("resume")

    async def action_scan(self) -> None:
        self._log("scanning…")
        r = await self.api_post("/api/system/scan")
        self._log(f"scan: {(r or {}).get('summary', 'done')[:140]}")
        await self.refresh_info()

    async def action_discover(self) -> None:
        self._log("discovering peers…")
        peers = await self.api_get("/api/peers/discover")
        if isinstance(peers, list) and peers:
            for p in peers:
                self._log(f"  found {p.get('host','?')}:{p.get('port','?')} id={p.get('id','')[-10:]}")
        else:
            self._log("  no peers found")


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=os.environ.get("GUIDE_HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("GUIDE_PORT", "8000")))
    args = ap.parse_args()
    base = f"http://{args.host}:{args.port}"
    GuideTUI(base_url=base).run()


if __name__ == "__main__":
    main()
