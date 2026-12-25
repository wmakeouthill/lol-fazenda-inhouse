"""
Quem pode usar as funções de administrador: só quem está em special_users.

Uma conferência para REST e gRPC. Quem pede é o jogador ligado à sessão no cadastro do
servidor, nunca um nome solto no pedido.
"""

import logging
from typing import Any, Optional

import grpc

from app.application.services.special_user_service import (
    SPECIAL_USER_CONFIG_PREFIX,
    SpecialUserService,
)
from app.domain.names import normalize_identity
from app.infrastructure.database.session import AsyncSessionLocal
from app.interfaces.grpc.event_emitter import grpc_event_emitter
from app.interfaces.grpc.session_metadata import get_custom_session_id

logger = logging.getLogger(__name__)

NO_SESSION = "Reabra o aplicativo: não foi possível confirmar quem você é."
NOT_ADMIN = "Só quem está na lista de special users pode fazer isto."
WRONG_NAME = "Esta sessão do app é de outro jogador."

# o que a tela de quem não é administrador usa das configurações
PLAYER_SETTING_KEYS = frozenset({"data_dragon_version"})
_SECRET_WORDS = ("token", "secret", "password", "apikey")


class AccessDenied(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def session_player(session_id: Optional[str], claimed_name: Optional[str] = None) -> str:
    """O jogador ligado à sessão; nega sessão ausente ou desligada e nome que não combina."""
    player = grpc_event_emitter.player_of_session(session_id)
    if not player:
        raise AccessDenied(401, NO_SESSION)
    if claimed_name and normalize_identity(claimed_name) != normalize_identity(player):
        raise AccessDenied(403, WRONG_NAME)
    return player


async def require_special_user(
    session_id: Optional[str], claimed_name: Optional[str] = None
) -> str:
    player = session_player(session_id, claimed_name)
    # sessão própria e curta: o pedido não segura uma conexão enquanto faz o resto
    async with AsyncSessionLocal() as database:
        allowed = await SpecialUserService(database).is_admin(player)
    if not allowed:
        raise AccessDenied(403, NOT_ADMIN)
    return player


async def deny_grpc_non_admin(context: Any) -> bool:
    """Nas chamadas gRPC de administrador: recusa com código e texto e devolve True."""
    try:
        await require_special_user(get_custom_session_id(context))
    except AccessDenied as denied:
        context.set_code(
            grpc.StatusCode.UNAUTHENTICATED
            if denied.status == 401
            else grpc.StatusCode.PERMISSION_DENIED
        )
        context.set_details(denied.message)
        return True
    return False


def is_secret_setting(key: str) -> bool:
    if key.startswith(SPECIAL_USER_CONFIG_PREFIX):
        return False
    flat = "".join(char for char in key.lower() if char.isalnum())
    return any(word in flat for word in _SECRET_WORDS)


def redact(key: str, value: Optional[str]) -> Optional[str]:
    """Valor de segredo não volta para ninguém; só se está configurado."""
    return "" if value and is_secret_setting(key) else value
