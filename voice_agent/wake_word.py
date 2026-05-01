"""Wake-word stub. Local wake word (OpenWakeWord) requires extra deps.

Browsers can do simple wake-word detection client-side; this module
provides the stub interface for future native integration.
"""
from __future__ import annotations


class WakeWord:
    def __init__(self, phrase: str = "hey buddy") -> None:
        self.phrase = phrase
        self.active = False

    def start(self) -> None:
        self.active = True

    def stop(self) -> None:
        self.active = False
