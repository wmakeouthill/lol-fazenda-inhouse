"""
Domain Schemas

DTOs Pydantic para validação e serialização.
"""

from .player_schema import PlayerCreate, PlayerResponse, PlayerUpdate
from .custom_rank import (
    CustomRankInfo,
    resolve_custom_rank,
    resolve_custom_rank_fields,
    resolve_custom_rank_camel_case_fields,
)
from .queue_schema import (
    JoinQueueRequest,
    QueueJoinRequest,
    QueuePlayerInfo,
    QueuePlayerResponse,
    QueueStateResponse,
    QueueStatus,
    QueueStatusResponse,
)
from .match_schema import MatchCreate, MatchResponse, MatchSummary
from .draft_schema import DraftAction, DraftState

# Unified Match Data (estrutura compatível com Spring Backend e LCU)
from .unified_match_data import (
    DraftAction as UnifiedDraftAction,
    TeamPlayer,
    Team,
    Teams,
    UnifiedMatchData,
    LANES,
    DRAFT_SEQUENCE,
    DRAFT_PLAYER_MAPPING,
)
from .unified_match_data_mapper import (
    UnifiedMatchDataMapper,
    get_unified_match_data_mapper,
)

__all__ = [
    # Player
    "PlayerCreate",
    "PlayerResponse",
    "PlayerUpdate",
    "CustomRankInfo",
    "resolve_custom_rank",
    "resolve_custom_rank_fields",
    "resolve_custom_rank_camel_case_fields",
    # Queue
    "JoinQueueRequest",
    "QueueJoinRequest",
    "QueuePlayerInfo",
    "QueuePlayerResponse",
    "QueueStateResponse",
    "QueueStatus",
    "QueueStatusResponse",
    # Match
    "MatchCreate",
    "MatchResponse",
    "MatchSummary",
    # Draft
    "DraftAction",
    "DraftState",
    # Unified Match Data
    "UnifiedDraftAction",
    "TeamPlayer",
    "Team",
    "Teams",
    "UnifiedMatchData",
    "LANES",
    "DRAFT_SEQUENCE",
    "DRAFT_PLAYER_MAPPING",
    "UnifiedMatchDataMapper",
    "get_unified_match_data_mapper",
]
