"""
Queue Schemas

DTOs para operações de fila de matchmaking.
"""

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field

from app.domain.enums import Lane


class QueueStatus(str, Enum):
    """Status da fila de matchmaking."""

    WAITING = "waiting"
    READY = "ready"


class QueuePlayerInfo(BaseModel):
    """Informações de um jogador na fila."""
    
    summoner_name: str = Field(..., description="Nome do invocador")
    position: int = Field(..., ge=1, description="Posição na fila")
    wait_time: str = Field(..., description="Tempo de espera formatado (MM:SS)")
    custom_lp: int = Field(default=0, description="LP no sistema customizado")
    custom_mmr: int = Field(default=1000, description="MMR customizado")
    primary_lane: str = Field(default="fill", description="Lane preferencial")
    secondary_lane: str = Field(default="fill", description="Lane secundária")
    is_current_player: bool = Field(default=False, description="Se é o jogador atual")
    
    model_config = {"from_attributes": True}


class QueueStatusResponse(BaseModel):
    """Resposta de status da fila."""
    
    players_in_queue: int = Field(..., ge=0, description="Número de jogadores na fila")
    players_in_queue_list: list[QueuePlayerInfo] = Field(
        default_factory=list,
        description="Lista de jogadores na fila"
    )
    average_wait_time: int = Field(default=0, ge=0, description="Tempo médio de espera (segundos)")
    estimated_match_time: int = Field(
        default=0,
        ge=0,
        description="Estimativa para próxima partida (segundos)"
    )
    is_active: bool = Field(default=True, description="Se o sistema de fila está ativo")
    is_current_player_in_queue: bool = Field(
        default=False,
        description="Se o jogador atual está na fila"
    )


class JoinQueueRequest(BaseModel):
    """Request para entrar na fila."""
    
    summoner_name: str = Field(
        ...,
        min_length=3,
        max_length=100,
        description="Nome do invocador (GameName#TagLine)"
    )
    primary_lane: Lane = Field(
        default=Lane.FILL,
        description="Lane preferencial"
    )
    secondary_lane: Lane = Field(
        default=Lane.FILL,
        description="Lane secundária"
    )
    region: str = Field(default="br1", description="Região")
    
    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "summoner_name": "Faker#KR1",
                    "primary_lane": "mid",
                    "secondary_lane": "jungle",
                    "region": "br1",
                }
            ]
        }
    }


class LeaveQueueRequest(BaseModel):
    """Request para sair da fila."""
    
    summoner_name: str = Field(..., description="Nome do invocador")


# ========================
# DTOs internos do serviço
# ========================


class QueueJoinRequest(JoinQueueRequest):
    """Alias interno para JoinQueueRequest (compatibilidade)."""


class QueuePlayerResponse(BaseModel):
    """Resposta interna para jogador na fila."""

    summoner_name: str
    primary_lane: Lane
    secondary_lane: Lane
    fill: bool
    joined_at: Optional[datetime] = None
    wait_time_seconds: int = 0

    model_config = {"from_attributes": True}


class QueueStateResponse(BaseModel):
    """Estado consolidado da fila."""

    players: list[QueuePlayerResponse]
    total_players: int
    players_needed: int
    status: QueueStatus
    average_wait_time_seconds: int = 0
