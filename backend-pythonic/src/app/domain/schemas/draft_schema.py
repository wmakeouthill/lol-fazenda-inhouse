"""
Draft Schemas

DTOs para operações de draft (pick/ban).
"""

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field

from app.domain.enums.draft_action_type import DraftActionType, DraftPhase, TeamSide


class DraftAction(BaseModel):
    """Ação de draft (pick ou ban)."""
    
    match_id: int = Field(..., description="ID da partida")
    summoner_name: str = Field(..., description="Jogador fazendo a ação")
    action_type: DraftActionType = Field(..., description="Tipo da ação (pick/ban)")
    champion_id: int = Field(..., ge=1, description="ID do campeão")
    champion_name: Optional[str] = Field(None, description="Nome do campeão")


class DraftPlayerState(BaseModel):
    """Estado de um jogador no draft."""
    
    summoner_name: str
    team: TeamSide
    position: int = Field(..., ge=1, le=5, description="Posição no time (1-5)")
    champion_id: Optional[int] = None
    champion_name: Optional[str] = None
    has_picked: bool = False
    is_current_turn: bool = False


class DraftTeamState(BaseModel):
    """Estado de um time no draft."""
    
    team: TeamSide
    bans: list[int] = Field(default_factory=list, description="IDs dos campeões banidos")
    picks: list[int] = Field(default_factory=list, description="IDs dos campeões pickados")
    players: list[DraftPlayerState] = Field(default_factory=list)


class DraftState(BaseModel):
    """Estado completo do draft."""
    
    match_id: int
    phase: DraftPhase
    current_team: TeamSide
    current_action: int = Field(..., ge=0, description="Número da ação atual (0-19)")
    total_actions: int = Field(default=20, description="Total de ações no draft")
    timer_seconds: int = Field(default=30, ge=0, description="Segundos restantes")
    
    team1: DraftTeamState
    team2: DraftTeamState
    
    # Campeões já usados (bans + picks)
    unavailable_champions: list[int] = Field(
        default_factory=list,
        description="IDs de campeões não disponíveis"
    )
    
    # Histórico de ações
    action_history: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Histórico de ações do draft"
    )
    
    is_complete: bool = False
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None


class DraftConfirmRequest(BaseModel):
    """Request para confirmar picks do draft."""
    
    match_id: int = Field(..., description="ID da partida")
    summoner_name: str = Field(..., description="Jogador confirmando")


class DraftTimerEvent(BaseModel):
    """Evento de timer do draft."""
    
    match_id: int
    seconds_remaining: int
    current_action: int
    current_team: TeamSide
    action_type: DraftActionType
