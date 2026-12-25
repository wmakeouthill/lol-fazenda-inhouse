"""
Discord Event Bridge

Liga os avisos do event_bus ao Discord:
- match.all_accepted          → cria os canais dos times e move os jogadores
- game.ended / game.completed → devolve ao lobby e apaga os canais
- *.cancelled                 → idem

Cada partida tem a sua fila (E281): quem publica o aviso não espera o bot, e uma partida não
espera a outra. `reconcile_match_channels` acerta o que o bot perdeu (E184, E193).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Awaitable, Callable, Optional, cast

from app.application.services.discord_link_service import team_discord_ids
from app.domain.enums.match_status import MatchStatus
from app.domain.exceptions import DiscordError
from app.infrastructure.cache.concurrency import event_bus
from app.infrastructure.database.session import AsyncSessionLocal
from app.infrastructure.external.discord_service import BOT_NOT_CONNECTED
from app.infrastructure.external.discord_setup import load_discord_setup
from app.infrastructure.repositories import (
    SQLAlchemyDiscordLolLinkRepository,
    SQLAlchemyMatchRepository,
)
from app.interfaces.discord import runtime

logger = logging.getLogger(__name__)

_BRIDGES_REGISTERED = False
_SLOW_SECONDS = 30  # o bot sozinho leva até 30 s para ligar
_chains: dict[int, asyncio.Task] = {}  # o último trabalho na fila de cada partida
_moving: dict[int, asyncio.Task] = {}  # quem está levando gente para os canais da partida

_Work = Callable[[int], Awaitable[None]]


def _schedule(match_id: int, work: _Work) -> None:
    previous = _chains.get(match_id)

    async def run() -> None:
        if previous:
            await asyncio.wait({previous})
        task = asyncio.ensure_future(work(match_id))
        try:
            done, _ = await asyncio.wait({task}, timeout=_SLOW_SECONDS)
            if not done:
                logger.warning(
                    "[DiscordBridge] %s demorando mais de %s s (match=%s)",
                    work.__name__, _SLOW_SECONDS, match_id,
                )
            await task
        except asyncio.CancelledError:
            task.cancel()
            raise
        except Exception:
            logger.exception("[DiscordBridge] Falha em %s (match=%s)", work.__name__, match_id)

    queued = asyncio.create_task(run())
    _chains[match_id] = queued
    queued.add_done_callback(
        lambda done: _chains.pop(match_id) if _chains.get(match_id) is done else None
    )


def _close(match_id: int) -> None:
    if move := _moving.get(match_id):
        move.cancel()  # quem ainda não foi movido não vai mais (E281)
    _schedule(match_id, _close_match_channels)


def _from_event(action: Callable[[int], None]) -> Callable[[dict], Awaitable[None]]:
    async def handle(data: dict) -> None:
        match_id = data.get("match_id") or data.get("matchId")
        if match_id is not None:
            action(int(match_id))

    return handle


async def idle() -> None:
    """Espera o que já está nas filas."""
    while _chains:
        await asyncio.wait(set(_chains.values()))


async def stop_discord_event_bridges(timeout_seconds: float = 10) -> None:
    """Desligamento: termina o que já está na fila, sem segurar o servidor além do prazo."""
    try:
        await asyncio.wait_for(idle(), timeout_seconds)
    except asyncio.TimeoutError:
        left = list(_chains.values())
        logger.warning("[DiscordBridge] Ações do Discord ficaram para trás em %s partidas", len(left))
        for task in left:
            task.cancel()
        if left:
            await asyncio.wait(left)


def register_discord_event_bridges() -> None:
    global _BRIDGES_REGISTERED
    if _BRIDGES_REGISTERED:
        return

    event_bus.subscribe(
        "match.all_accepted", _from_event(lambda m: _schedule(m, _open_match_channels))
    )

    # game.ended: match_completion_service e game_monitoring_service
    # game.completed: game_monitoring_task, depois de confirmar o fim pelo LCU
    # match/draft/game.cancelled: cancelada no aceite, no draft ou em jogo
    # "game.timeout" não: 2 h sem resultado não encerra a partida (E294)
    for event in (
        "game.ended", "game.completed", "match.cancelled", "draft.cancelled", "game.cancelled",
    ):
        event_bus.subscribe(event, _from_event(_close))

    runtime.reconcile = reconcile_match_channels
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


async def _guild_and_bot(match_id: int):
    """A guilda e o bot conectado; None quando não há como mexer no Discord agora."""
    guild_id = await _resolve_guild_id()
    if not guild_id:
        logger.debug("[DiscordBridge] guild_id não configurado (match=%s)", match_id)
        return None
    service = await runtime.connected(_SLOW_SECONDS)
    if not service.is_connected:
        logger.warning("[DiscordBridge] Discord não conectado (match=%s)", match_id)
        return None
    return guild_id, service


# ---------------------------------------------------------------------------
# Trabalhos de uma partida
# ---------------------------------------------------------------------------

async def _open_match_channels(match_id: int) -> None:
    """Cria os canais dos times que faltam e move os jogadores para eles."""
    bot = await _guild_and_bot(match_id)
    # o aviso pode ser consumido depois do fim: quem manda é o banco
    if not bot or await _is_over(match_id):
        return
    guild_id, service = bot

    async with AsyncSessionLocal() as session:
        match = await SQLAlchemyMatchRepository(session).get_by_id(match_id)
        if not match:
            return
        blue_ids, red_ids, _ = await team_discord_ids(
            SQLAlchemyDiscordLolLinkRepository(session), match
        )

    await service.create_match_channels(guild_id, match_id)
    if await _is_over(match_id):  # acabou enquanto criava
        await service.cleanup_match_channels(guild_id, match_id)
        return

    async def still_wanted() -> bool:
        return not await _is_over(match_id)

    move = asyncio.create_task(
        service.move_match_players_to_channels(guild_id, match_id, blue_ids, red_ids, still_wanted)
    )
    _moving[match_id] = move
    try:
        await asyncio.wait({move})
    finally:
        move.cancel()  # sem efeito se já terminou
        _moving.pop(match_id, None)
    if not move.cancelled():
        results = move.result()
        logger.info(
            "[DiscordBridge] %s/%s jogadores movidos para canais da partida %s",
            sum(results.values()), len(results), match_id,
        )


async def _close_match_channels(match_id: int) -> None:
    """Move TODOS os membros dos canais temporários para o lobby e os deleta."""
    bot = await _guild_and_bot(match_id)
    if not bot:
        return
    guild_id, service = bot
    moved = await service.cleanup_match_channels(guild_id, match_id)
    logger.info("[DiscordBridge] Cleanup match=%s: %s membros movidos", match_id, moved)


async def reconcile_match_channels() -> None:
    """
    Deixa os canais como o banco manda; pode rodar quantas vezes for (E184, E193).
    Cria os que faltam de partida no draft e desfaz os de partida que já acabou.
    """
    guild_id = await _resolve_guild_id()
    service = runtime.current()
    if not guild_id or not service.is_connected:
        return
    async with AsyncSessionLocal() as session:
        matches = SQLAlchemyMatchRepository(session)
        drafting = [cast(int, m.id) for m in await matches.get_by_status(MatchStatus.DRAFT)]
    for match_id in service.match_ids_with_channels(guild_id):
        if match_id not in _chains and await _is_over(match_id):
            _close(match_id)
    for match_id in drafting:
        if match_id not in _chains and not service.has_match_channels(guild_id, match_id):
            _schedule(match_id, _open_match_channels)


async def move_to_match_channels(guild_id: str, match, link_repo) -> tuple[dict[str, bool], list[str]]:
    """O "mover para os times" do administrador (E186): os canais são os da partida."""
    if match.status not in (MatchStatus.DRAFT, MatchStatus.IN_PROGRESS):  # entidade ou resposta
        raise DiscordError("A partida não está em andamento.")
    service = runtime.current()
    if not service.is_connected:
        raise DiscordError(BOT_NOT_CONNECTED)
    blue_ids, red_ids, missing = await team_discord_ids(link_repo, match)
    await service.create_match_channels(guild_id, match.id)
    results = await service.move_match_players_to_channels(guild_id, match.id, blue_ids, red_ids)
    if not any(results.values()):
        raise DiscordError(
            "Ninguém foi movido: os jogadores precisam estar num canal de voz e com o "
            "Discord vinculado."
        )
    return results, missing
