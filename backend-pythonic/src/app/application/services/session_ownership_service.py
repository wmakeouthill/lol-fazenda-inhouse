"""Helpers to validate Electron session ownership for player actions."""

from typing import Any

from app.domain.session_identity import same_installation


CUSTOM_SESSION_ID_KEYS = {
    "customSessionId",
    "custom_session_id",
}
PLAYER_NAME_KEYS = {
    "summonerName",
    "summoner_name",
    "playerName",
    "player_name",
}


def find_player_custom_session_id(source: Any, summoner_name: str) -> str:
    """Return the custom session id bound to a player in match payload data."""
    normalized_summoner = normalize_identity(summoner_name)
    if not normalized_summoner:
        return ""

    for node in _iter_dicts(source):
        node_summoner = _extract_player_name(node)
        if normalize_identity(node_summoner) != normalized_summoner:
            continue

        session_id = _extract_custom_session_id(node)
        if session_id:
            return session_id

    return ""


def is_custom_session_owner(
    source: Any,
    summoner_name: str,
    custom_session_id: str,
) -> bool:
    """Strictly checks if custom_session_id is the session bound to summoner_name."""
    expected_session_id = find_player_custom_session_id(source, summoner_name)
    return bool(
        expected_session_id
        and _normalize_session_id(expected_session_id)
        == _normalize_session_id(custom_session_id)
    )


def rebind_session(source: Any, summoner_name: str, new_session_id: str) -> bool:
    """
    Troca em `source` a sessão do jogador pela nova, se for a mesma instalação.

    Devolve True quando a vaga fica com `new_session_id`.
    """
    current = find_player_custom_session_id(source, summoner_name)
    if current == new_session_id and current:
        return True
    if not same_installation(current, new_session_id):
        return False

    for node in _iter_dicts(source):
        for target in (node, node.get("metadata")):
            if not isinstance(target, dict):
                continue
            for key in CUSTOM_SESSION_ID_KEYS:
                if target.get(key) == current:
                    target[key] = new_session_id
        sessions = node.get("customSessionIds")
        if isinstance(sessions, list):
            node["customSessionIds"] = [
                new_session_id if value == current else value for value in sessions
            ]
    return True


def _iter_dicts(source: Any):
    if isinstance(source, dict):
        yield source
        for value in source.values():
            yield from _iter_dicts(value)
    elif isinstance(source, list):
        for item in source:
            yield from _iter_dicts(item)
    else:
        pick_ban_data = getattr(source, "pick_ban_data", None)
        if pick_ban_data:
            yield from _iter_dicts(pick_ban_data)

        participants_data = getattr(source, "participants_data", None)
        if participants_data:
            yield from _iter_dicts(participants_data)


def _extract_player_name(node: dict[str, Any]) -> str:
    for key in PLAYER_NAME_KEYS:
        value = node.get(key)
        if value:
            return str(value)
    return ""


def _extract_custom_session_id(node: dict[str, Any]) -> str:
    for key in CUSTOM_SESSION_ID_KEYS:
        session_id = _normalize_session_id(node.get(key))
        if session_id:
            return session_id

    metadata = node.get("metadata")
    if isinstance(metadata, dict):
        return _extract_custom_session_id(metadata)

    return ""


def normalize_identity(value: Any) -> str:
    return str(value or "").strip().lower().replace(" ", "")


def _normalize_session_id(value: Any) -> str:
    return str(value or "").strip()
