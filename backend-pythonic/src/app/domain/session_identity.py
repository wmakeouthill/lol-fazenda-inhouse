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
