"""
External Services Module

Integrações com serviços externos (Riot API, LCU, Discord, Data Dragon).
"""

from app.infrastructure.external.champion_service import (
    Champion,
    ChampionService,
    get_champion_service,
)
from app.infrastructure.external.lcu_service import (
    CurrentSummoner,
    GameflowPhase,
    LcuCredentials,
    LcuService,
    LobbyMember,
    get_lcu_service,
)
from app.infrastructure.external.riot_api_service import (
    Account,
    RankedInfo,
    Region,
    RiotApiService,
    Summoner,
    get_riot_api_service,
)
from app.infrastructure.external.discord_service import (
    DiscordService,
    NullDiscordService,
    DiscordUser,
    DiscordConfig,
    DiscordLolLink,
    VoiceChannelInfo,
    GuildInfo,
    BotStatus,
    get_discord_service,
    get_null_discord_service,
    shutdown_discord_service,
)

__all__ = [
    # Champion
    "Champion",
    "ChampionService",
    "get_champion_service",
    # LCU
    "CurrentSummoner",
    "GameflowPhase",
    "LcuCredentials",
    "LcuService",
    "LobbyMember",
    "get_lcu_service",
    # Riot API
    "Account",
    "RankedInfo",
    "Region",
    "RiotApiService",
    "Summoner",
    "get_riot_api_service",
    # Discord
    "DiscordService",
    "NullDiscordService",
    "DiscordUser",
    "DiscordConfig",
    "DiscordLolLink",
    "VoiceChannelInfo",
    "GuildInfo",
    "BotStatus",
    "get_discord_service",
    "get_null_discord_service",
    "shutdown_discord_service",
]
