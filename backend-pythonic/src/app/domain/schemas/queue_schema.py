"""
Queue Schemas

DTOs para operações de fila de matchmaking.
"""

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, field_validator
from pydantic_core import PydanticCustomError

from app.domain.enums import Lane


def to_camel(string: str) -> str:
    """Converte snake_case para camelCase."""
    components = string.split("_")
    return components[0] + "".join(x.title() for x in components[1:])


class QueueStatus(str, Enum):
    """Status da fila de matchmaking."""

    WAITING = "waiting"
    READY = "ready"


class QueuePlayerInfo(BaseModel):
    """Informações de um jogador na fila."""
    
    summoner_name: str = Field(..., alias="summonerName", description="Nome do invocador")
    position: int = Field(..., ge=1, description="Posição na fila")
    wait_time: str = Field(..., alias="waitTime", description="Tempo de espera formatado (MM:SS)")
    custom_lp: int = Field(default=0, alias="customLp", description="LP no sistema customizado")
    custom_mmr: int = Field(default=1000, alias="customMmr", description="MMR customizado")
    primary_lane: str = Field(default="fill", alias="primaryLane", description="Lane preferencial")
    secondary_lane: str = Field(default="fill", alias="secondaryLane", description="Lane secundária")
    is_current_player: bool = Field(default=False, alias="isCurrentPlayer", description="Se é o jogador atual")
    join_time: Optional[datetime] = Field(default=None, alias="joinTime", description="Quando entrou na fila")
    custom_session_id: Optional[str] = Field(
        default=None,
        alias="customSessionId",
        description="Sessao Electron/gRPC que entrou na fila",
    )
    
    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
    )


class QueueStatusResponse(BaseModel):
    """Resposta de status da fila."""
    
    players_in_queue: int = Field(..., ge=0, alias="playersInQueue", description="Número de jogadores na fila")
    players_in_queue_list: list[QueuePlayerInfo] = Field(
        default_factory=list,
        alias="playersInQueueList",
        description="Lista de jogadores na fila"
    )
    average_wait_time: int = Field(default=0, ge=0, alias="averageWaitTime", description="Tempo médio de espera (segundos)")
    estimated_match_time: int = Field(
        default=0,
        ge=0,
        alias="estimatedMatchTime",
        description="Estimativa para próxima partida (segundos)"
    )
    is_active: bool = Field(default=True, alias="isActive", description="Se o sistema de fila está ativo")
    is_current_player_in_queue: bool = Field(
        default=False,
        alias="isCurrentPlayerInQueue",
        description="Se o jogador atual está na fila"
    )
    
    model_config = ConfigDict(
        populate_by_name=True,
    )


class JoinQueueRequest(BaseModel):
    """Request para entrar na fila."""
    
    summoner_name: str = Field(
        ...,
        min_length=3,
        max_length=100,
        alias="summonerName",  # Aceitar camelCase do frontend
        description="Nome do invocador (GameName#TagLine)"
    )
    primary_lane: Lane = Field(
        default=Lane.FILL,
        alias="primaryLane",  # Aceitar camelCase do frontend
        description="Lane preferencial"
    )
    secondary_lane: Lane = Field(
        default=Lane.FILL,
        alias="secondaryLane",  # Aceitar camelCase do frontend
        description="Lane secundária"
    )
    region: str = Field(default="br1", description="Região")
    custom_session_id: Optional[str] = Field(
        default=None,
        alias="customSessionId",
        description="Sessao Electron/gRPC que entrou na fila",
    )

    @field_validator("primary_lane", "secondary_lane", mode="before")
    @classmethod
    def _parse_lane(cls, value: object) -> Lane:
        try:
            return Lane.parse(value)
        except ValueError as exc:  # erro próprio: o texto em português chega a quem pediu
            raise PydanticCustomError("lane", "{motivo}", {"motivo": str(exc)}) from None

    model_config = ConfigDict(
        populate_by_name=True,  # Aceitar tanto snake_case quanto camelCase
        json_schema_extra={
            "examples": [
                {
                    "summoner_name": "Faker#KR1",
                    "primary_lane": "mid",
                    "secondary_lane": "jungle",
                    "region": "br1",
                }
            ]
        },
    )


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
    custom_lp: int = 0
    custom_mmr: int = 1000
    joined_at: Optional[datetime] = None
    wait_time_seconds: int = 0
    custom_session_id: Optional[str] = None

    model_config = {"from_attributes": True}


class QueueStateResponse(BaseModel):
    """Estado consolidado da fila."""

    players: list[QueuePlayerResponse]
    total_players: int
    players_needed: int
    status: QueueStatus
    average_wait_time_seconds: int = 0
    # ordem em que a fila foi lida; não vai para as telas
    _retrato: int = PrivateAttr(default=0)
