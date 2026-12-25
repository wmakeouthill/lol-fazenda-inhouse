"""
Identidade da sessão do app: `player_<nome>__<instalação>__<processo>`.
"""


def same_installation(current_session_id: str, new_session_id: str) -> bool:
    """Mesmo nome no mesmo PC (só o processo do app muda)."""
    current, new = str(current_session_id or ""), str(new_session_id or "")
    return (
        current.startswith("player_")
        and current.count("__") >= 2
        and current.rsplit("__", 1)[0] == new.rsplit("__", 1)[0]
    )


_SESSION_KEYS = frozenset(
    {
        "customSessionId",
        "custom_session_id",
        "targetCustomSessionId",
        "target_custom_session_id",
        "customSessionIds",
        "custom_session_ids",
        "targetCustomSessionIds",
        "target_custom_session_ids",
        "playerSessionIds",
        "player_session_ids",
    }
)


def without_sessions(value):
    """Tira as sessões do que sai do servidor: ela é a chave de cada jogador."""
    if isinstance(value, dict):
        return {k: without_sessions(v) for k, v in value.items() if k not in _SESSION_KEYS}
    if isinstance(value, (list, tuple)):
        return [without_sessions(v) for v in value]
    return value
