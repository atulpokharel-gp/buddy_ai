"""Lightweight entity extractor — pulls URLs, file paths, app names from text."""
from __future__ import annotations
import re
from pathlib import Path

URL_RE = re.compile(r"https?://[^\s\"<>]+", re.I)
WIN_PATH_RE = re.compile(r"(?:[A-Za-z]:\\[^\s\"<>|*?]+)|(?:\\\\[^\s\"<>|*?]+)")
UNIX_PATH_RE = re.compile(r"(?:/[A-Za-z0-9_\-./]+)+")
KNOWN_APPS = {
    "chrome", "firefox", "edge", "vscode", "code", "explorer", "notepad",
    "terminal", "cmd", "powershell", "slack", "discord", "spotify",
    "outlook", "word", "excel", "teams", "zoom", "obs",
}


def extract(text: str) -> dict[str, list[str]]:
    urls = list(set(URL_RE.findall(text)))
    paths = list(set(WIN_PATH_RE.findall(text) + UNIX_PATH_RE.findall(text)))
    lower = text.lower()
    apps = sorted({a for a in KNOWN_APPS if a in lower})
    return {"urls": urls, "paths": paths, "apps": apps}
