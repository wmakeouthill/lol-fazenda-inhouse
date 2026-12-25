"""
O único dono do bot do Discord (E174, E177, E182, E183, E191, E199).

Só ele liga, religa e desliga o bot. Rotas, gRPC e a ponte pedem `current()`, que nunca liga
nada: uma consulta de tela não espera o Discord nem segura conexão do banco.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import suppress
from typing import Callable

from app.domain.entities.discord_lol_link import DiscordLolLink
from app.domain.exceptions import DiscordError
from app.infrastructure.database.session import AsyncSessionLocal
from app.infrastructure.external import discord_service as ds
from app.infrastructure.external.discord_setup import DiscordSetup, load_discord_setup
from app.infrastructure.repositories import SQLAlchemyDiscordLolLinkRepository

logger = logging.getLogger(__name__)

MIN_DELAY = 5.0
MAX_DELAY = 300.0
REREAD = 30.0  # com tudo certo, confere a configuração de tempos em tempos

_service: ds.DiscordService | None = None
_failures = 0
_task: asyncio.Task | None = None
_wake: asyncio.Event | None = None
_settled: asyncio.Event | None = None  # nenhuma tentativa em andamento

links_changed: Callable[[], None] = lambda: None  # quem guarda lista de vínculos se inscreve


def current() -> ds.DiscordService | ds.NullDiscordService:
    return _service or ds.get_null_discord_service()


async def connected(timeout: float) -> ds.DiscordService | ds.NullDiscordService:
    """Como `current()`, esperando a tentativa em andamento por até `timeout` segundos."""
    if _settled and not current().is_connected:
        with suppress(TimeoutError):
            async with asyncio.timeout(timeout):
                await _settled.wait()
    return current()


def start() -> None:
    global _task, _wake, _settled
    if _task and not _task.done():
        return
    _wake, _settled = asyncio.Event(), asyncio.Event()
    _task = asyncio.create_task(_run(_wake, _settled))


def wake() -> None:
    """A configuração mudou: confere já, sem esperar a próxima volta."""
    if _wake and _settled:
        _settled.clear()
        _wake.set()


async def stop() -> None:
    global _task, _wake, _settled
    task, _task, _wake, _settled = _task, None, None, None
    if task:
        task.cancel()
        await asyncio.wait({task})
    await _drop()


async def _run(wake_up: asyncio.Event, settled: asyncio.Event) -> None:
    while True:
        wake_up.clear()
        try:
            delay = await sync()
        except Exception:
            logger.exception("[Discord] Falha ao conferir o bot")
            delay = MIN_DELAY
        if not wake_up.is_set():
            settled.set()
        with suppress(TimeoutError):
            async with asyncio.timeout(delay):
                await wake_up.wait()


async def sync() -> float:
    """Deixa o bot de acordo com a configuração. Devolve em quantos segundos conferir de novo."""
    global _service, _failures
    setup = await _read_setup()
    if _service and _service.token != setup.token:
        await _drop()
    if not setup.token or not ds.DISCORD_AVAILABLE:
        return REREAD
    if _service is None:
        _service = ds.DiscordService(setup.token)
        _service.set_link_callbacks(
            on_create=_link_create,
            on_delete=_link_delete,
            on_get=_link_get,
            on_load_all=_links_load_all,
        )
    service = _service
    service.set_guild_configs(setup.guilds)
    if service.is_connected or service.token_rejected:
        return REREAD
    try:
        await service.start()
    except DiscordError:
        _failures = min(_failures + 1, 10)
        return min(MIN_DELAY * 2 ** (_failures - 1), MAX_DELAY)
    _failures = 0
    await service.load_links_from_db()
    return REREAD


async def _drop() -> None:
    global _service, _failures
    service, _service, _failures = _service, None, 0
    if service:
        await service.stop()


async def _read_setup() -> DiscordSetup:
    async with AsyncSessionLocal() as session:
        return await load_discord_setup(session)


# --- persistência dos vínculos, para os comandos do bot ---------------------


def summoner_name_parts(summoner_name: str) -> tuple[str, str, str]:
    """Quebra o summoner name em game_name, tag_line e nome completo."""
    if "#" in summoner_name:
        game_name, tag_line = summoner_name.split("#", 1)
        return game_name, tag_line, summoner_name
    game_name = summoner_name.strip()
    return game_name, "BR1", f"{game_name}#BR1"


async def _link_create(
    discord_id: str, discord_username: str, summoner_name: str, verified: bool
) -> None:
    game_name, tag_line, full_name = summoner_name_parts(summoner_name)
    async with AsyncSessionLocal() as session:
        repo = SQLAlchemyDiscordLolLinkRepository(session)
        existing = await repo.get_by_discord_id(discord_id)
        if existing:
            existing.discord_username = discord_username
            existing.game_name = game_name
            existing.tag_line = tag_line
            existing.summoner_name = full_name
            existing.verified = verified
            existing.active = True
            await repo.update(existing)
        else:
            await repo.add(
                DiscordLolLink(
                    discord_id=discord_id,
                    discord_username=discord_username,
                    game_name=game_name,
                    tag_line=tag_line,
                    summoner_name=full_name,
                    region="br1",
                    verified=verified,
                    active=True,
                )
            )
        await session.commit()
    links_changed()


async def _link_delete(discord_id: str) -> None:
    async with AsyncSessionLocal() as session:
        await SQLAlchemyDiscordLolLinkRepository(session).deactivate(discord_id)
        await session.commit()
    links_changed()


def _as_bot_link(link: DiscordLolLink) -> ds.DiscordLolLink:
    return ds.DiscordLolLink(
        discord_id=str(link.discord_id),
        summoner_name=str(link.summoner_name),
        verified=bool(link.verified),
    )


async def _link_get(discord_id: str) -> ds.DiscordLolLink | None:
    async with AsyncSessionLocal() as session:
        link = await SQLAlchemyDiscordLolLinkRepository(session).get_by_discord_id(discord_id)
        return _as_bot_link(link) if link and link.active else None


async def _links_load_all() -> list[ds.DiscordLolLink]:
    async with AsyncSessionLocal() as session:
        links = await SQLAlchemyDiscordLolLinkRepository(session).get_active_links()
        return [_as_bot_link(link) for link in links]
