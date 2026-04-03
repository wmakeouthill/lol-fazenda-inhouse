"""
Application Services Module

Casos de uso da aplicação (Application Layer - Clean Architecture).
"""

from app.application.services.draft_service import (
    DraftActionResult,
    DraftService,
    DraftStateResponse,
    get_draft_service,
)
from app.application.services.draft_persistence_service import (
    DraftPersistenceService,
    get_draft_persistence_service,
)
from app.application.services.game_monitoring_service import (
    GameEndResult,
    GameMonitoringService,
    GamePhase,
    GameState,
    get_game_monitoring_service,
)
from app.application.services.lp_calculation_service import (
    LpCalculationService,
    LpChangeResult,
    MatchLpResult,
    TeamLpResult,
    get_lp_calculation_service,
)
from app.application.services.match_completion_service import (
    MatchCompletionService,
    MatchCompletionResult,
)
from app.application.services.match_simulation_service import (
    MatchSimulationResult,
    MatchSimulationService,
)
from app.application.services.match_monitoring_recovery_service import (
    MatchMonitoringRecoveryService,
)
from app.application.services.match_session_recovery_service import (
    MatchSessionRecoveryService,
)
from app.application.services.match_acceptance_service import (
    AcceptanceResult,
    AcceptanceStatus,
    MatchAcceptanceService,
    get_match_acceptance_service,
)
from app.application.services.match_service import MatchService
from app.application.services.match_vote_flow_service import (
    MatchLinkResult,
    MatchVoteFlowResult,
    MatchVoteFlowService,
)
from app.application.services.match_vote_service import (
    MatchVoteService,
    VoteResult,
    VoteSession,
    get_match_vote_service,
)
from app.application.services.matchmaking_service import (
    MatchmakingResult,
    MatchmakingService,
    TeamAssignment,
)
from app.application.services.player_service import PlayerService
from app.application.services.queue_service import QueueService
from app.application.services.special_user_service import (
    SpecialUserService,
    get_special_user_service,
)
from app.application.services.match_history_service import (
    MatchHistoryFilter,
    MatchHistoryPage,
    MatchHistoryService,
    get_match_history_service,
)
from app.application.services.database_seeder_service import (
    DatabaseSeederService,
    get_database_seeder_service,
)
from app.application.services.unified_log_service import (
    LogEntry,
    LogLevel,
    LogSource,
    UnifiedLogService,
    get_unified_log_service,
)

__all__ = [
    # Draft
    "DraftActionResult",
    "DraftService",
    "DraftStateResponse",
    "get_draft_service",
    # Draft Persistence
    "DraftPersistenceService",
    "get_draft_persistence_service",
    # Game Monitoring
    "GameEndResult",
    "GameMonitoringService",
    "GamePhase",
    "GameState",
    "get_game_monitoring_service",
    # LP Calculation
    "LpCalculationService",
    "LpChangeResult",
    "MatchLpResult",
    "TeamLpResult",
    "get_lp_calculation_service",
    # Match completion
    "MatchCompletionService",
    "MatchCompletionResult",
    "MatchSimulationService",
    "MatchSimulationResult",
    "MatchMonitoringRecoveryService",
    "MatchSessionRecoveryService",
    # Match Acceptance
    "AcceptanceResult",
    "AcceptanceStatus",
    "MatchAcceptanceService",
    "get_match_acceptance_service",
    # Match
    "MatchService",
    # Match Vote Flow
    "MatchLinkResult",
    "MatchVoteFlowResult",
    "MatchVoteFlowService",
    # Match Vote
    "MatchVoteService",
    "VoteResult",
    "VoteSession",
    "get_match_vote_service",
    # Matchmaking
    "MatchmakingResult",
    "MatchmakingService",
    "TeamAssignment",
    # Player
    "PlayerService",
    # Queue
    "QueueService",
    # Special User
    "SpecialUserService",
    "get_special_user_service",
    # Match History
    "MatchHistoryFilter",
    "MatchHistoryPage",
    "MatchHistoryService",
    "get_match_history_service",
    # Database Seeder
    "DatabaseSeederService",
    "get_database_seeder_service",
    # Unified Log
    "LogEntry",
    "LogLevel",
    "LogSource",
    "UnifiedLogService",
    "get_unified_log_service",
]
