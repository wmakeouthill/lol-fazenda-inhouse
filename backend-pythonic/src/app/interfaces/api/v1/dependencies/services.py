"""
API v1 Dependencies

Factories de injeção para repositórios e serviços.
"""

from functools import partial

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.services.draft_service import get_draft_service as get_draft_service_singleton
from app.application.services.draft_confirmation_service import DraftConfirmationService
from app.application.services.match_history_service import (
    MatchHistoryService,
    get_match_history_service as get_match_history_service_factory,
)
from app.application.services.match_completion_service import MatchCompletionService
from app.application.services.match_simulation_service import MatchSimulationService
from app.application.services.match_service import MatchService
from app.application.services.match_vote_flow_service import MatchVoteFlowService
from app.application.services.match_vote_service import get_match_vote_service
from app.application.services.matchmaking_service import MatchmakingService
from app.application.services.player_service import PlayerService
from app.application.services.queue_service import QueueService
from app.application.services.special_user_service import (
    SpecialUserService,
    get_special_user_service as get_special_user_service_factory,
)
from app.application.services.idempotency_service import IdempotencyService
from app.application.services.game_monitoring_service import get_game_monitoring_service
from app.application.services.lp_calculation_service import get_lp_calculation_service
from app.application.services.unified_log_service import (
    UnifiedLogService,
    get_unified_log_service,
)
from app.infrastructure.database.session import get_session
from app.infrastructure.external.champion_service import get_champion_service
from app.infrastructure.external.discord_setup import discord_is_configured
from app.infrastructure.external.lcu_service import get_lcu_service
from app.interfaces.discord import runtime
from app.infrastructure.repositories import (
    SQLAlchemyDiscordConfigRepository,
    SQLAlchemyDiscordLolLinkRepository,
    SQLAlchemyEventInboxRepository,
    SQLAlchemyIdempotencyRequestRepository,
    SQLAlchemyMatchRepository,
    SQLAlchemyPlayerRepository,
    SQLAlchemyQueuePlayerRepository,
    SQLAlchemySettingRepository,
)


def get_player_repository(
    session: AsyncSession = Depends(get_session),
) -> SQLAlchemyPlayerRepository:
    """Retorna repositório de jogadores."""
    return SQLAlchemyPlayerRepository(session)


def get_queue_repository(
    session: AsyncSession = Depends(get_session),
) -> SQLAlchemyQueuePlayerRepository:
    """Retorna repositório de fila."""
    return SQLAlchemyQueuePlayerRepository(session)


def get_match_repository(
    session: AsyncSession = Depends(get_session),
) -> SQLAlchemyMatchRepository:
    """Retorna repositório de partidas."""
    return SQLAlchemyMatchRepository(session)


def get_setting_repository(
    session: AsyncSession = Depends(get_session),
) -> SQLAlchemySettingRepository:
    """Retorna repositório de configurações."""
    return SQLAlchemySettingRepository(session)


def get_event_inbox_repository(
    session: AsyncSession = Depends(get_session),
) -> SQLAlchemyEventInboxRepository:
    """Retorna repositório de eventos (inbox)."""
    return SQLAlchemyEventInboxRepository(session)


def get_idempotency_repository(
    session: AsyncSession = Depends(get_session),
) -> SQLAlchemyIdempotencyRequestRepository:
    """Retorna repositório de idempotência."""
    return SQLAlchemyIdempotencyRequestRepository(session)


def get_idempotency_service(
    repo: SQLAlchemyIdempotencyRequestRepository = Depends(get_idempotency_repository),
) -> IdempotencyService:
    """Retorna IdempotencyService."""
    return IdempotencyService(repo)


def get_discord_config_repository(
    session: AsyncSession = Depends(get_session),
) -> SQLAlchemyDiscordConfigRepository:
    """Retorna repositório de configuração do Discord."""
    return SQLAlchemyDiscordConfigRepository(session)


def get_discord_link_repository(
    session: AsyncSession = Depends(get_session),
) -> SQLAlchemyDiscordLolLinkRepository:
    """Retorna repositório de vínculo Discord-LoL."""
    return SQLAlchemyDiscordLolLinkRepository(session)


def get_player_service(
    player_repo: SQLAlchemyPlayerRepository = Depends(get_player_repository),
) -> PlayerService:
    """Retorna PlayerService."""
    return PlayerService(player_repo)


def get_queue_service(
    player_repo: SQLAlchemyPlayerRepository = Depends(get_player_repository),
    queue_repo: SQLAlchemyQueuePlayerRepository = Depends(get_queue_repository),
    discord_link_repo: SQLAlchemyDiscordLolLinkRepository = Depends(get_discord_link_repository),
    session: AsyncSession = Depends(get_session),
) -> QueueService:
    """Retorna QueueService."""
    return QueueService(
        player_repo,
        queue_repo,
        discord_link_repo,
        partial(discord_is_configured, session),
        runtime.in_queue_channel,
    )


def get_match_service(
    match_repo: SQLAlchemyMatchRepository = Depends(get_match_repository),
    player_repo: SQLAlchemyPlayerRepository = Depends(get_player_repository),
) -> MatchService:
    """Retorna MatchService."""
    return MatchService(match_repo, player_repo)


def get_match_completion_service(
    match_repo: SQLAlchemyMatchRepository = Depends(get_match_repository),
    player_repo: SQLAlchemyPlayerRepository = Depends(get_player_repository),
) -> MatchCompletionService:
    """Retorna MatchCompletionService."""
    return MatchCompletionService(
        match_repository=match_repo,
        player_repository=player_repo,
        lp_service=get_lp_calculation_service(),
        monitoring_service=get_game_monitoring_service(),
    )


def get_match_simulation_service(
    match_repo: SQLAlchemyMatchRepository = Depends(get_match_repository),
    player_repo: SQLAlchemyPlayerRepository = Depends(get_player_repository),
) -> MatchSimulationService:
    """Retorna MatchSimulationService."""
    return MatchSimulationService(
        match_repository=match_repo,
        player_repository=player_repo,
    )


def get_matchmaking_service(
    match_repo: SQLAlchemyMatchRepository = Depends(get_match_repository),
    player_repo: SQLAlchemyPlayerRepository = Depends(get_player_repository),
) -> MatchmakingService:
    """Retorna MatchmakingService."""
    return MatchmakingService(player_repo, match_repo)


def get_vote_service():
    """Retorna MatchVoteService singleton."""
    return get_match_vote_service()


def get_special_user_service(
    session: AsyncSession = Depends(get_session),
) -> SpecialUserService:
    """Retorna SpecialUserService com acesso ao banco."""
    return get_special_user_service_factory(session)


def get_match_vote_flow_service(
    match_repo: SQLAlchemyMatchRepository = Depends(get_match_repository),
    vote_service=Depends(get_vote_service),
    special_user_service: SpecialUserService = Depends(get_special_user_service),
    match_completion_service: MatchCompletionService = Depends(get_match_completion_service),
) -> MatchVoteFlowService:
    """Retorna MatchVoteFlowService."""
    return MatchVoteFlowService(
        match_repository=match_repo,
        vote_service=vote_service,
        special_user_service=special_user_service,
        lcu_service=get_lcu_service(),
        monitoring_service=get_game_monitoring_service(),
        completion_service=match_completion_service,
    )


def get_log_service() -> UnifiedLogService:
    """Retorna UnifiedLogService singleton."""
    return get_unified_log_service()


def get_match_history_service(
    session: AsyncSession = Depends(get_session),
) -> MatchHistoryService:
    """Retorna MatchHistoryService."""
    return get_match_history_service_factory(session)


async def get_draft_service(
    champion_service=Depends(get_champion_service),
):
    """Retorna DraftService singleton com lista de campeões carregada."""
    draft_service = get_draft_service_singleton()
    champions = await champion_service.get_all()
    draft_service.set_champions_list([
        {
            "id": c.id,
            "name": c.name,
            "key": c.key,
        }
        for c in champions
    ])
    return draft_service


def get_draft_confirmation_service(
    match_service: MatchService = Depends(get_match_service),
) -> DraftConfirmationService:
    """Retorna DraftConfirmationService."""
    return DraftConfirmationService(match_service)
