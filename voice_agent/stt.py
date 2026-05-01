"""STT/TTS voice services with provider fallbacks."""
from __future__ import annotations
import io
from pathlib import Path
from typing import Optional

from backend.config import get_settings


class VoiceEngine:
    def __init__(self) -> None:
        self.settings = get_settings()
        self._openai = None

    def _client(self):
        if self._openai is None and self.settings.openai_api_key:
            try:
                from openai import OpenAI
                self._openai = OpenAI(api_key=self.settings.openai_api_key)
            except ImportError:
                pass
        return self._openai

    async def transcribe(self, audio_bytes: bytes, mime_type: str = "audio/webm") -> str:
        """Transcribe audio bytes to text."""
        provider = self.settings.stt_provider
        if provider == "openai" and self._client():
            ext = "webm" if "webm" in mime_type else ("wav" if "wav" in mime_type else "mp3")
            buf = io.BytesIO(audio_bytes)
            buf.name = f"audio.{ext}"
            client = self._client()
            try:
                r = client.audio.transcriptions.create(model="whisper-1", file=buf)  # type: ignore
                return getattr(r, "text", "") or ""
            except Exception as e:
                return f"[STT error: {e}]"
        # Fallback: local whisper.cpp / SpeechRecognition not implemented in MVP
        return "[STT unavailable — configure OPENAI_API_KEY or install local whisper]"

    async def synthesize(self, text: str, voice: str = "alloy") -> bytes:
        """Synthesize speech, returning MP3 bytes."""
        if self.settings.tts_provider == "openai" and self._client():
            client = self._client()
            try:
                r = client.audio.speech.create(model="tts-1", voice=voice, input=text)  # type: ignore
                return r.read() if hasattr(r, "read") else bytes(r.content)  # type: ignore
            except Exception:
                pass
        return b""


_ve: VoiceEngine | None = None


def get_voice_engine() -> VoiceEngine:
    global _ve
    if _ve is None:
        _ve = VoiceEngine()
    return _ve
