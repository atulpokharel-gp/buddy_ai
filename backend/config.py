"""LocalBuddy AI configuration."""
from __future__ import annotations
from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    # AI
    ai_provider: str = "openai"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o"
    openai_mini_model: str = "gpt-4o-mini"
    local_llm_provider: str = "ollama"
    ollama_host: str = "http://localhost:11434"
    ollama_model: str = "gemma3:4b"

    # Voice
    stt_provider: str = "openai"
    tts_provider: str = "openai"
    voice_wake_word_enabled: bool = True
    voice_wake_phrase: str = "hey guide"
    voice_wake_phrases: str = "hey guide,guide,ok guide,hi guide"
    voice_tts_voice: str = "nova"
    voice_auto_speak_replies: bool = True

    # Memory
    embedding_provider: str = "openai"
    vector_db: str = "chromadb"
    graph_db: str = "networkx"

    # Behavior
    start_on_boot: bool = False
    background_recording: bool = False
    # Full-access mode: safe_mode disabled by default. The agent has full
    # control; only the user-driven STOP button can halt it.
    safe_mode: bool = False
    full_access: bool = True

    # Operating mode (head=animated browser/desktop visible, headless=terminal-only)
    operating_mode: str = ""   # "head" | "headless" | "" (ask user)
    terminal_active: bool = False  # whether agent is active in terminal

    # Server
    localbuddy_host: str = "0.0.0.0"
    localbuddy_port: int = 8000

    # Data
    data_dir: str = "./data"

    @property
    def project_root(self) -> Path:
        return Path(__file__).resolve().parent.parent

    @property
    def data_path(self) -> Path:
        p = self.project_root / "data"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def db_path(self) -> Path:
        return self.data_path / "memory.db"

    @property
    def audit_log_path(self) -> Path:
        p = self.data_path / "audit_logs"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def workflows_path(self) -> Path:
        p = self.data_path / "workflows"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def screenshots_path(self) -> Path:
        p = self.data_path / "screenshots"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def vector_store_path(self) -> Path:
        p = self.data_path / "vector_store"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def phone_sessions_path(self) -> Path:
        p = self.data_path / "phone_sessions"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def plugins_path(self) -> Path:
        p = self.project_root / "plugins"
        p.mkdir(parents=True, exist_ok=True)
        return p


@lru_cache()
def get_settings() -> Settings:
    return Settings()
