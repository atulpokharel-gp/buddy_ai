"""Encryption helpers — Fernet-based local secret storage."""
from __future__ import annotations
from pathlib import Path

try:
    from cryptography.fernet import Fernet
    HAS_CRYPTO = True
except ImportError:
    HAS_CRYPTO = False
    Fernet = None  # type: ignore

from backend.config import get_settings


def _key_path() -> Path:
    return get_settings().data_path / ".master.key"


def _load_or_create_key() -> bytes:
    p = _key_path()
    if p.exists():
        return p.read_bytes()
    if not HAS_CRYPTO:
        raise RuntimeError("cryptography package not installed")
    key = Fernet.generate_key()
    p.write_bytes(key)
    try:
        # Best effort to restrict permissions
        import os
        os.chmod(p, 0o600)
    except Exception:
        pass
    return key


def encrypt(plaintext: str) -> str:
    if not HAS_CRYPTO:
        return "PLAIN:" + plaintext  # fallback, not for production
    f = Fernet(_load_or_create_key())
    return f.encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt(token: str) -> str:
    if token.startswith("PLAIN:"):
        return token[6:]
    if not HAS_CRYPTO:
        raise RuntimeError("cryptography not installed")
    f = Fernet(_load_or_create_key())
    return f.decrypt(token.encode("ascii")).decode("utf-8")
