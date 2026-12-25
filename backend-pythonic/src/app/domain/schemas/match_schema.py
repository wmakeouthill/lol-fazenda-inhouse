"""
Match Schemas

DTOs para operações com partidas.
"""

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, model_validator
from pydantic_core import PydanticCustomError

from app.domain.enums import MatchStatus


class MatchParticipant(BaseModel):
    """
    Dados completos de um participante na partida.
    
    Estrutura usada em participants_data para preservar
    informações da fila (lanes preferidas) e atribuições.
    """
    
    # Identificação
    summoner_name: str = Field(..., alias="summonerName")
    player_id: Optional[int] = Field(None, alias="playerId")
    puuid: Optional[str] = None
    
    # MMR e LP
    mmr: int = 0
    custom_lp: int = Field(default=0, alias="customLp")
    
    # Posição no time (0-4 = blue, 5-9 = red)
    team_index: int = Field(..., alias="teamIndex")
    team: int = Field(..., ge=1, le=2, description="Time: 1=blue, 2=red")
    
    # Lanes - vindas da fila (QueuePlayer)
    primary_lane: str = Field(..., alias="primaryLane")
    secondary_lane: str = Field(..., alias="secondaryLane")
    
    # Lane atribuída após balanceamento
    assigned_lane: str = Field(..., alias="assignedLane")
    
    # Autofill info
    is_autofill: bool = Field(default=False, alias="isAutofill")
    lane_badge: str = Field(default="primary", alias="laneBadge", description="primary, secondary, autofill")
    
    # Estado de aceitação (para match_found phase)
    acceptance_status: int = Field(default=0, alias="acceptanceStatus", description="0=pending, 1=accepted, -1=declined")
    has_accepted: bool = Field(default=False, alias="hasAccepted")
    
    model_config = {
        "populate_by_name": True,
    }


class MatchCreate(BaseModel):
    """Schema para criação de partida."""
    
    team1_players: list[str] = Field(
        ...,
        min_length=5,
        max_length=5,
        description="5 jogadores do time 1"
    )
    team2_players: list[str] = Field(
        ...,
        min_length=5,
        max_length=5,
        description="5 jogadores do time 2"
    )
    created_by: str = Field(..., description="Criador da partida")
    game_mode: str = Field(default="CLASSIC", description="Modo de jogo")


class MatchSummary(BaseModel):
    """Resumo de uma partida."""
    
    id: int
    status: MatchStatus
    team1_players: list[str]
    team2_players: list[str]
    winner_team: Optional[int] = None
    average_mmr_team1: int = 0
    average_mmr_team2: int = 0
    duration: Optional[int] = None
    created_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    
    model_config = {"from_attributes": True}


class MatchResponse(MatchSummary):
    """Resposta detalhada de uma partida."""
    
    title: Optional[str] = None
    description: Optional[str] = None
    created_by: Optional[str] = None
    match_leader: Optional[str] = None
    game_mode: str = "CLASSIC"
    
    # Dados de LP e MMR
    lp_changes: Optional[dict[str, int]] = None
    mmr_changes: Optional[dict[str, int]] = None
    participants_data: Optional[list[dict[str, Any]]] = None
    
    # Draft
    pick_ban_data: Optional[dict[str, Any]] = None
    
    # LCU
    riot_game_id: Optional[str] = None
    detected_by_lcu: bool = False
    lcu_match_data: Optional[dict[str, Any]] = None
    actual_winner: Optional[int] = None
    
    model_config = {"from_attributes": True}


class MatchAcceptRequest(BaseModel):
    """Request para aceitar/recusar partida."""
    
    match_id: int = Field(..., description="ID da partida")
    summoner_name: str = Field(..., description="Nome do invocador")
    accepted: bool = Field(..., description="Se aceitou ou recusou")


class MatchAcceptanceStatus(BaseModel):
    """Status de aceitação de uma partida."""
    
    match_id: int
    total_players: int = 10
    accepted_count: int = 0
    declined_count: int = 0
    pending_count: int = 10
    players: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Status por jogador"
    )
    all_accepted: bool = False
    timeout_seconds: int = 30


class MatchVoteRequest(BaseModel):
    """Request para votar em partida do LCU."""
    
    match_id: int = Field(..., description="ID da partida custom")
    lcu_game_id: int = Field(..., description="ID do jogo no LCU")
    summoner_name: str = Field(..., description="Nome do votante")


class MatchVoteStatus(BaseModel):
    """Status de votação de uma partida."""
    
    match_id: int
    total_votes: int = 0
    votes_needed: int = 6
    votes_by_game: dict[int, int] = Field(
        default_factory=dict,
        description="Votos por jogo do LCU"
    )
    linked: bool = False
    linked_game_id: Optional[int] = None


class MatchUpdate(BaseModel):
    """Schema para atualização de partida."""
    
    title: Optional[str] = Field(None, max_length=100)
    description: Optional[str] = Field(None, max_length=255)
    status: Optional[str] = None
    winner_team: Optional[int] = Field(None, ge=1, le=2)
    lcu_game_id: Optional[int] = None


class MatchHistory(BaseModel):
    """Schema para histórico de partidas."""
    
    id: int
    title: Optional[str]
    status: str
    winner_team: Optional[int]
    team1_players: list[str]
    team2_players: list[str]
    created_at: str
    completed_at: Optional[str]
    duration: Optional[int] = Field(None, description="Duração em segundos")


class MatchVoteCreate(BaseModel):
    """Voto de partida: um jogo do LoL (`lcuGameId`) ou uma escolha à mão (`choice`)."""
    
    lcu_game_id: Optional[int] = Field(None, alias="lcuGameId", description="ID do jogo no LCU para votar")
    choice: Optional[Literal["blue", "red", "cancel"]] = Field(None, description="null retira o voto")
    summoner_name: str = Field(..., alias="summonerName", description="Nome do votante")
    vote_weight: Optional[int] = Field(None, alias="voteWeight", description="Peso informado pelo cliente")
    result: Optional[dict[str, Any]] = Field(None, description="Jogo lido do histórico do LoL")
    automatic: bool = Field(False, description="Mandado pelo app sem ninguém clicar")

    model_config = {"populate_by_name": True}

    @model_validator(mode="after")
    def _jogo_ou_escolha(self) -> "MatchVoteCreate":
        if "choice" not in self.model_fields_set and self.lcu_game_id is None:
            # sem ValueError: o tratador de 422 do projeto não serializa a exceção e vira 500
            raise PydanticCustomError("vote_missing", "Informe o jogo do LoL ou a sua escolha")
        return self
