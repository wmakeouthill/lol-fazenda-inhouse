"""
Repositories Module

Interfaces abstratas dos repositórios.
"""

from app.domain.repositories.base import BaseRepository
from app.domain.repositories.discord_config_repository import DiscordConfigRepository
from app.domain.repositories.discord_lol_link_repository import DiscordLolLinkRepository
from app.domain.repositories.event_inbox_repository import EventInboxRepository
from app.domain.repositories.idempotency_request_repository import IdempotencyRequestRepository
from app.domain.repositories.match_repository import MatchRepository
from app.domain.repositories.match_acceptance_repository import MatchAcceptanceRepository
from app.domain.repositories.match_vote_repository import MatchVoteRepository
from app.domain.repositories.player_repository import PlayerRepository
from app.domain.repositories.queue_player_repository import QueuePlayerRepository
from app.domain.repositories.setting_repository import SettingRepository

__all__ = [
    "BaseRepository",
    "DiscordConfigRepository",
    "DiscordLolLinkRepository",
    "EventInboxRepository",
    "IdempotencyRequestRepository",
    "MatchRepository",
    "MatchAcceptanceRepository",
    "MatchVoteRepository",
    "PlayerRepository",
    "QueuePlayerRepository",
    "SettingRepository",
]
