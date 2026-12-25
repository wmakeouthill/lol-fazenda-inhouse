"""Utilities for session metadata propagated by Electron gRPC clients."""

from typing import Any


CUSTOM_SESSION_ID_METADATA_KEY = "x-custom-session-id"
LOL_LOGIN_METADATA_KEY = "x-lol-login"  # o LoL acabou de entrar na conta neste PC (E293)


def get_custom_session_id(context: Any) -> str:
    """Extract the Electron custom session id from gRPC metadata."""
    return _metadata_value(context, CUSTOM_SESSION_ID_METADATA_KEY)


def lol_just_logged_in(context: Any) -> bool:
    return _metadata_value(context, LOL_LOGIN_METADATA_KEY) == "1"


def _metadata_value(context: Any, wanted: str) -> str:
    if context is None or not hasattr(context, "invocation_metadata"):
        return ""

    try:
        for key, value in context.invocation_metadata() or []:
            if str(key).lower() == wanted:
                return str(value or "").strip()
    except Exception:
        return ""

    return ""
