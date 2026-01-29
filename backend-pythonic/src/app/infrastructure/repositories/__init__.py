"""
Infrastructure Repositories Module

Implementações concretas dos repositórios usando SQLAlchemy.
"""

from app.infrastructure.repositories.discord_config_repository_impl import (
    SQLAlchemyDiscordConfigRepository,
)
from app.infrastructure.repositories.discord_lol_link_repository_impl import (
    SQLAlchemyDiscordLolLinkRepository,
)
from app.infrastructure.repositories.event_inbox_repository_impl import (
    SQLAlchemyEventInboxRepository,
)
from app.infrastructure.repositories.match_repository_impl import (
    SQLAlchemyMatchRepository,
)
from app.infrastructure.repositories.match_vote_repository_impl import (
    SQLAlchemyMatchVoteRepository,
)
from app.infrastructure.repositories.player_repository_impl import (
    SQLAlchemyPlayerRepository,
)
from app.infrastructure.repositories.queue_player_repository_impl import (
    SQLAlchemyQueuePlayerRepository,
)
from app.infrastructure.repositories.setting_repository_impl import (
    SQLAlchemySettingRepository,
)
from app.infrastructure.repositories.idempotency_request_repository_impl import (
    SQLAlchemyIdempotencyRequestRepository,
)
from app.infrastructure.repositories.match_acceptance_repository_impl import (
    SQLAlchemyMatchAcceptanceRepository,
)

__all__ = [
    "SQLAlchemyDiscordConfigRepository",
    "SQLAlchemyDiscordLolLinkRepository",
    "SQLAlchemyEventInboxRepository",
    "SQLAlchemyMatchRepository",
    "SQLAlchemyMatchVoteRepository",
    "SQLAlchemyPlayerRepository",
    "SQLAlchemyQueuePlayerRepository",
    "SQLAlchemySettingRepository",
    "SQLAlchemyIdempotencyRequestRepository",
    "SQLAlchemyMatchAcceptanceRepository",
]
