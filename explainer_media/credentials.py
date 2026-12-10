"""Provider API keys. The OS keyring holds them; an environment variable overrides it.

Keys never leave this module except to the provider they belong to. Callers get a masked hint.
"""

import os

SERVICE = "explainer-media"
ENV = {"elevenlabs": "ELEVENLABS_API_KEY"}


def _keyring():
    try:
        import keyring
        return keyring
    except ImportError:
        return None


def get_key(provider: str) -> str | None:
    env = ENV.get(provider)
    if env and os.environ.get(env):
        return os.environ[env]
    ring = _keyring()
    if ring is None:
        return None
    try:
        return ring.get_password(SERVICE, provider) or None
    except Exception:
        return None


def key_source(provider: str) -> str | None:
    env = ENV.get(provider)
    if env and os.environ.get(env):
        return "environment"
    return "keyring" if get_key(provider) else None


def set_key(provider: str, value: str) -> None:
    ring = _keyring()
    if ring is None:
        raise ValueError("the keyring package is not installed; set the key in an environment variable instead")
    ring.set_password(SERVICE, provider, value)


def delete_key(provider: str) -> None:
    ring = _keyring()
    if ring is None:
        return
    try:
        ring.delete_password(SERVICE, provider)
    except Exception:
        pass


def hint(value: str | None) -> str | None:
    if not value:
        return None
    return f"…{value[-4:]}" if len(value) > 8 else "…"
