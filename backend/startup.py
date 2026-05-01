"""Cross-platform startup-on-boot registration."""
from __future__ import annotations
import sys
from pathlib import Path


def add_to_startup(app_path: Path) -> dict:
    """Register LocalBuddy AI to start on boot. Always requires explicit user action."""
    if sys.platform == "win32":
        try:
            import winreg
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                 r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE)
            cmd = f'"{sys.executable}" "{app_path}"'
            winreg.SetValueEx(key, "LocalBuddyAI", 0, winreg.REG_SZ, cmd)
            winreg.CloseKey(key)
            return {"ok": True, "method": "registry", "command": cmd}
        except Exception as e:
            return {"ok": False, "error": str(e)}
    elif sys.platform == "darwin":
        plist = Path.home() / "Library/LaunchAgents/com.localbuddy.ai.plist"
        plist.parent.mkdir(parents=True, exist_ok=True)
        plist.write_text(f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>com.localbuddy.ai</string>
<key>ProgramArguments</key><array>
<string>{sys.executable}</string><string>{app_path}</string>
</array>
<key>RunAtLoad</key><true/>
</dict></plist>""")
        return {"ok": True, "method": "launchagent", "path": str(plist)}
    else:
        autostart = Path.home() / ".config/autostart"
        autostart.mkdir(parents=True, exist_ok=True)
        desktop = autostart / "localbuddy-ai.desktop"
        desktop.write_text(f"""[Desktop Entry]
Type=Application
Name=LocalBuddy AI
Exec={sys.executable} {app_path}
X-GNOME-Autostart-enabled=true
""")
        return {"ok": True, "method": "autostart", "path": str(desktop)}


def remove_from_startup() -> dict:
    if sys.platform == "win32":
        try:
            import winreg
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                 r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE)
            try:
                winreg.DeleteValue(key, "LocalBuddyAI")
            except FileNotFoundError:
                pass
            winreg.CloseKey(key)
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}
    elif sys.platform == "darwin":
        p = Path.home() / "Library/LaunchAgents/com.localbuddy.ai.plist"
        if p.exists():
            p.unlink()
        return {"ok": True}
    else:
        p = Path.home() / ".config/autostart/localbuddy-ai.desktop"
        if p.exists():
            p.unlink()
        return {"ok": True}
