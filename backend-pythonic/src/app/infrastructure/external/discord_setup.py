"""
A configuração do Discord, lida num lugar só (E179, E185, E191).

Ordem de cada valor: variável de ambiente, o que a tela gravou, a linha de `discord_config`.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.config.settings import settings
from app.infrastructure.external.discord_service import DiscordConfig
from app.infrastructure.repositories import (
    SQLAlchemyDiscordConfigRepository,
    SQLAlchemySettingRepository,
)


@dataclass(frozen=True, slots=True)
class DiscordSetup:
    token: str | None
    guild_id: str | None
    guilds: dict[str, DiscordConfig]


async def discord_is_configured(session: AsyncSession) -> bool:
    """Há bot? É o que liga a regra de vínculo da fila (E179)."""
    return bool((await load_discord_setup(session)).token)


async def load_discord_setup(session: AsyncSession) -> DiscordSetup:
    rows = await SQLAlchemyDiscordConfigRepository(session).get_active_configs()
    screen = SQLAlchemySettingRepository(session)

    guilds = {
        str(row.guild_id): DiscordConfig(
            guild_id=str(row.guild_id),
            lobby_voice_channel_id=row.queue_channel_id or None,
            notification_channel_id=row.matches_channel_id or None,
        )
        for row in rows
    }
    guild_id = (
        settings.DISCORD_GUILD_ID
        or await screen.get_value("discord_guild_id")
        or next(iter(guilds), None)
    )
    if guild_id:
        # o canal do ambiente e o da tela são do servidor principal
        primary = guilds.setdefault(guild_id, DiscordConfig(guild_id=guild_id))
        primary.lobby_voice_channel_id = (
            (settings.DISCORD_QUEUE_CHANNEL_ID if guild_id == settings.DISCORD_GUILD_ID else None)
            or await screen.get_value("discord_channel_id")
            or primary.lobby_voice_channel_id
        )

    token = (
        settings.DISCORD_BOT_TOKEN
        or await screen.get_value("discord_token")
        or next((row.bot_token for row in rows if row.bot_token), None)
    )
    return DiscordSetup(token=token or None, guild_id=guild_id, guilds=guilds)
