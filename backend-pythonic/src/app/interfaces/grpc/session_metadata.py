"""Utilities for session metadata propagated by Electron gRPC clients."""

from typing import Any


CUSTOM_SESSION_ID_METADATA_KEY = "x-custom-session-id"


def get_custom_session_id(context: Any) -> str:
    """Extract the Electron custom session id from gRPC metadata."""
    if context is None or not hasattr(context, "invocation_metadata"):
        return ""

    try:
        for key, value in context.invocation_metadata() or []:
            if str(key).lower() == CUSTOM_SESSION_ID_METADATA_KEY:
                return str(value or "").strip()
    except Exception:
        return ""

    return ""
