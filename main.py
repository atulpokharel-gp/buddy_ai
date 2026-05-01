"""LocalBuddy AI entry point."""
from __future__ import annotations
import argparse
import logging
import sys
import time
import webbrowser

import uvicorn

from backend.config import get_settings
from backend.main import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description="LocalBuddy AI")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--no-tray", action="store_true")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--tui", action="store_true",
                         help="Launch the animated terminal UI together with the server.")
    parser.add_argument("--tui-only", action="store_true",
                         help="Launch only the terminal UI, connecting to an already-running server.")
    parser.add_argument("--log-level", default="info")
    args = parser.parse_args()

    settings = get_settings()
    host = args.host or settings.localbuddy_host
    port = args.port or settings.localbuddy_port

    # TUI-only: don't start a server, just attach.
    if args.tui_only:
        os_host = "127.0.0.1" if host in ("0.0.0.0", "") else host
        from desktop_ui.tui_app import GuideTUI
        GuideTUI(base_url=f"http://{os_host}:{port}").run()
        return

    logging.basicConfig(
        level=args.log_level.upper(),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    log = logging.getLogger("localbuddy")
    log.info("LocalBuddy AI starting on http://%s:%d", host, port)

    # Tray
    if not args.no_tray and not args.tui:
        try:
            from desktop_ui.tray_app import get_tray
            get_tray(port).run_in_thread()
        except Exception as e:
            log.warning("Tray unavailable: %s", e)

    # Browser
    if not args.no_browser and not args.tui:
        def _open():
            time.sleep(1.5)
            try: webbrowser.open(f"http://{host}:{port}")
            except Exception: pass
        import threading
        threading.Thread(target=_open, daemon=True).start()

    # TUI: start it in a background thread once the server is ready.
    if args.tui:
        import threading
        def _launch_tui():
            time.sleep(2.0)
            os_host = "127.0.0.1" if host in ("0.0.0.0", "") else host
            from desktop_ui.tui_app import GuideTUI
            try:
                GuideTUI(base_url=f"http://{os_host}:{port}").run()
            finally:
                # Closing the TUI also stops the server.
                os._exit(0)
        # Need 'os' for the exit hook above
        global os  # noqa
        import os
        threading.Thread(target=_launch_tui, daemon=True).start()

    app = create_app()
    config = uvicorn.Config(app, host=host, port=port, log_level=args.log_level)
    server = uvicorn.Server(config)
    try:
        server.run()
    except KeyboardInterrupt:
        log.info("LocalBuddy AI shutting down")


if __name__ == "__main__":
    main()
