"""Voice loop — push-to-talk processing."""
from __future__ import annotations
from .stt import get_voice_engine
from .voice_commands import route_command


async def process_audio(audio_bytes: bytes, mime_type: str = "audio/webm") -> dict:
    text = await get_voice_engine().transcribe(audio_bytes, mime_type)
    routed = await route_command(text)
    routed["transcript"] = text
    return routed
