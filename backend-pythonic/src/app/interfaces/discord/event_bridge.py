"""
Discord Event Bridge

Conecta eventos do event_bus com ações do Discord:
- match.all_accepted  → cria canais temporários de time e move os jogadores
- game.ended          → move todos dos canais para o lobby e deleta os canais
- match.cancelled     → idem ao game.ended

O Discord consome numa fila própria, em ordem: quem publica o aviso não espera o bot.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import suppress
from typing import Awaitable, Callable, Optional, cast

from app.domain.enums.match_status import MatchStatus
from app.infrastructure.cache.concurrency import event_bus
from app.infrastructure.database.session import AsyncSessionLocal
from app.infrastructure.external.discord_setup import load_discord_setup
from app.infrastructure.repositories import (
    SQLAlchemyDiscordLolLinkRepository,
    SQLAlchemyMatchRepository,
)
from app.interfaces.discord import runtime

logger = logging.getLogger(__name__)

_BRIDGES_REGISTERED = False
_SLOW_SECONDS = 30  # o bot sozinho leva até 30 s para ligar
_pending: Optional[asyncio.Queue] = None
_worker: Optional[asyncio.Task] = None


def _later(handler: Callable[[dict], Awaitable[None]]) -> Callable[[dict], Awaitable[None]]:
    async def enqueue(data: dict) -> None:
        global _pending, _worker
        if _worker is None or _worker.done():
            _pending = asyncio.Queue()
            _worker = asyncio.create_task(_consume(_pending))
        _pending.put_nowait((handler, data))

    return enqueue


async def _consume(pending: asyncio.Queue) -> None:
    while True:
        handler, data = await pending.get()
        task = asyncio.ensure_future(handler(data))
        try:
            done, _ = await asyncio.wait({task}, timeout=_SLOW_SECONDS)
            if not done:
                logger.warning(
                    "[DiscordBridge] %s demorando mais de %s s (match=%s)",
                    handler.__name__, _SLOW_SECONDS, data.get("match_id") or data.get("matchId"),
                )
            await task
        except asyncio.CancelledError:
            task.cancel()
            raise
        except Exception:
            logger.exception("[DiscordBridge] Falha em %s", handler.__name__)
        finally:
            pending.task_done()


async def stop_discord_event_bridges(timeout_seconds: float = 10) -> None:
    """Desligamento: termina o que já está na fila, sem segurar o servidor além do prazo."""
    global _pending, _worker
    if _worker is None:
        return
    try:
        await asyncio.wait_for(_pending.join(), timeout_seconds)
    except asyncio.TimeoutError:
        logger.warning("[DiscordBridge] %s ações do Discord ficaram para trás", _pending.qsize())
    _worker.cancel()
    with suppress(asyncio.CancelledError):
        await _worker
    _pending = _worker = None


def register_discord_event_bridges() -> None:
    global _BRIDGES_REGISTERED
    if _BRIDGES_REGISTERED:
        return

    event_bus.subscribe("match.all_accepted", _later(_handle_match_all_accepted))

    # Finalização normal — publicado pelo match_completion_service e game_monitoring_service
    event_bus.subscribe("game.ended", _later(_handle_game_ended))
    # Publicado pelo game_monitoring_task após confirmar fim via LCU
    event_bus.subscribe("game.completed", _later(_handle_game_ended))

    # Cancelamento pode acontecer em fases diferentes — cada uma publica um evento diferente:
    # "match.cancelled"  → cancelado durante aceitação/pendente
    # "draft.cancelled"  → cancelado durante o draft
    # "game.cancelled"   → cancelado com partida em andamento
    event_bus.subscribe("match.cancelled", _later(_handle_match_cancelled))
    event_bus.subscribe("draft.cancelled", _later(_handle_match_cancelled))
    event_bus.subscribe("game.cancelled", _later(_handle_match_cancelled))
    event_bus.subscribe("game.timeout", _later(_handle_match_cancelled))

    _BRIDGES_REGISTERED = True
    logger.info("[DiscordBridge] Bridges de eventos Discord registrados")


# ---------------------------------------------------------------------------
# Helpers internos
# ---------------------------------------------------------------------------

async def _is_over(match_id: int) -> bool:
    async with AsyncSessionLocal() as session:
        match = await SQLAlchemyMatchRepository(session).get_by_id(match_id)
        return not match or match.match_status in (MatchStatus.COMPLETED, MatchStatus.CANCELLED)


async def _resolve_guild_id() -> Optional[str]:
    async with AsyncSessionLocal() as session:
        return (await load_discord_setup(session)).guild_id


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------

async def _handle_match_all_accepted(data: dict) -> None:
    """Cria canais temporários de time e move os jogadores para cada um."""
    match_id = data.get("match_id") or data.get("matchId")
    if match_id is None:
        return

    try:
        guild_id = await _resolve_guild_id()
        if not guild_id:
            logger.debug("[DiscordBridge] guild_id não configurado — ignorando criação de canais")
            return

        service = await runtime.connected(_SLOW_SECONDS)
        if not service.is_connected:
            logger.debug("[DiscordBridge] Discord não conectado — ignorando criação de canais")
            return

        # o aviso pode ser consumido depois do fim: quem manda é o banco
        if await _is_over(match_id):
            return

        async with AsyncSessionLocal() as session:
            match_repo = SQLAlchemyMatchRepository(session)
            match = await match_repo.get_by_id(match_id)
            if not match:
                return

            link_repo = SQLAlchemyDiscordLolLinkRepository(session)

            blue_ids: list[str] = []
            red_ids: list[str] = []

            for summoner_name in match.team1_players:
                link = await link_repo.get_by_summoner_name(summoner_name)
                if link and cast(bool, link.active):
                    blue_ids.append(cast(str, link.discord_id))

            for summoner_name in match.team2_players:
                link = await link_repo.get_by_summoner_name(summoner_name)
                if link and cast(bool, link.active):
                    red_ids.append(cast(str, link.discord_id))

        blue_channel_id, red_channel_id = await service.create_match_channels(guild_id, match_id)
        logger.info(
            "[DiscordBridge] Canais criados: match=%s blue=%s red=%s",
            match_id, blue_channel_id, red_channel_id,
        )
        if await _is_over(match_id):  # acabou enquanto criava
            await service.cleanup_match_channels(guild_id, match_id)
            return

        results = await service.move_match_players_to_channels(
            guild_id, match_id, blue_ids, red_ids
        )
        moved = sum(1 for ok in results.values() if ok)
        logger.info(
            "[DiscordBridge] %s/%s jogadores movidos para canais da partida %s",
            moved, len(results), match_id,
        )

    except Exception as exc:
        logger.error(
            "[DiscordBridge] Erro ao criar canais para match %s: %s",
            match_id, exc, exc_info=True,
        )


async def _handle_game_ended(data: dict) -> None:
    """Quando o jogo termina: move todos dos canais para lobby e deleta os canais."""
    match_id = data.get("match_id") or data.get("matchId")
    if match_id is None:
        return
    await _cleanup_match_channels(match_id)


async def _handle_match_cancelled(data: dict) -> None:
    """Quando a partida é cancelada: move todos dos canais para lobby e deleta os canais."""
    match_id = data.get("match_id") or data.get("matchId")
    logger.info("[DiscordBridge] _handle_match_cancelled chamado: match_id=%s reason=%s", match_id, data.get("reason"))
    if match_id is None:
        return
    await _cleanup_match_channels(match_id)


async def _cleanup_match_channels(match_id: int) -> None:
    """Move TODOS os membros dos canais temporários para o lobby e os deleta."""
    try:
        guild_id = await _resolve_guild_id()
        if not guild_id:
            logger.warning("[DiscordBridge] Cleanup abortado: guild_id não configurado (match=%s)", match_id)
            return

        service = await runtime.connected(_SLOW_SECONDS)
        if not service.is_connected:
            logger.warning("[DiscordBridge] Cleanup abortado: Discord não conectado (match=%s)", match_id)
            return

        logger.info("[DiscordBridge] Iniciando cleanup match=%s guild=%s", match_id, guild_id)
        moved = await service.cleanup_match_channels(guild_id, match_id)
        logger.info(
            "[DiscordBridge] Cleanup match=%s: %s membros movidos para lobby, canais deletados",
            match_id, moved,
        )

    except Exception as exc:
        logger.error(
            "[DiscordBridge] Erro ao limpar canais da partida %s: %s",
            match_id, exc, exc_info=True,
        )
