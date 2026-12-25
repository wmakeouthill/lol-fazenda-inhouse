"""Dependências REST da conferência de administrador (app/interfaces/admin_access.py)."""

from typing import Any, Callable, Optional

from fastapi import Depends, Header, HTTPException, Request

from app.interfaces.admin_access import AccessDenied, require_special_user
from app.interfaces.api.v1.dependencies.names import summoner_name_header


def open_to_player(endpoint: Callable[..., Any]) -> Callable[..., Any]:
    """Exceção num router fechado: rota nova nasce exigindo a lista."""
    endpoint.open_to_player = True  # type: ignore[attr-defined]
    return endpoint


async def require_admin(
    request: Request,
    session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
    claimed_name: Optional[str] = Depends(summoner_name_header),
) -> None:
    if getattr(request.scope.get("endpoint"), "open_to_player", False):
        return
    try:
        await require_special_user(session_id, claimed_name)
    except AccessDenied as denied:
        raise HTTPException(status_code=denied.status, detail=denied.message) from denied


async def is_admin_request(
    session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
    claimed_name: Optional[str] = Depends(summoner_name_header),
) -> bool:
    """Para as rotas abertas que mostram mais a quem está na lista."""
    try:
        await require_special_user(session_id, claimed_name)
    except AccessDenied:
        return False
    return True


async def require_server_machine_or_admin(
    request: Request,
    session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
    claimed_name: Optional[str] = Depends(summoner_name_header),
) -> None:
    """A própria máquina do servidor (sem proxy no meio) passa sem sessão; um site, não."""
    host = request.client.host if request.client else ""
    forwarded = request.headers.get("x-forwarded-for") or request.headers.get("x-real-ip")
    # o navegador manda Origin no POST de um site; o app (Node) e o curl não mandam
    local = host in {"127.0.0.1", "::1", "::ffff:127.0.0.1"} and not forwarded
    if local and "origin" not in request.headers:
        return
    await require_admin(request, session_id, claimed_name)
