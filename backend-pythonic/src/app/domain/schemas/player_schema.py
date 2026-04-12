"""
Player Schemas

DTOs para operações com jogadores.
"""

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator


class PlayerBase(BaseModel):
    """Schema base para Player."""
    
    summoner_name: str = Field(
        ...,
        min_length=3,
        max_length=100,
        description="Nome do invocador (GameName#TagLine)"
    )
    region: str = Field(default="br1", description="Região")


class PlayerCreate(PlayerBase):
    """Schema para criação de jogador."""
    
    summoner_id: Optional[str] = None
    puuid: Optional[str] = None
    profile_icon_url: Optional[str] = None


class PlayerUpdate(BaseModel):
    """Schema para atualização de jogador."""
    
    profile_icon_url: Optional[str] = None
    current_mmr: Optional[int] = Field(None, ge=0)
    favorite_champion: Optional[str] = None
    lcu_port: Optional[int] = Field(None, ge=1, le=65535)
    lcu_protocol: Optional[str] = None
    lcu_password: Optional[str] = None


class PlayerResponse(PlayerBase):
    """Schema de resposta para jogador."""
    
    id: int
    summoner_id: Optional[str] = None
    puuid: Optional[str] = None
    profile_icon_url: Optional[str] = None
    
    # Stats ranqueadas
    current_mmr: int = 0
    peak_mmr: int = 0
    games_played: int = 0
    wins: int = 0
    losses: int = 0
    
    # Stats customizadas
    custom_mmr: int = 1000
    custom_peak_mmr: int = 1000
    custom_games_played: int = 0
    custom_wins: int = 0
    custom_losses: int = 0
    custom_lp: int = 0
    custom_rank_key: str = "fazendeiro_bagre"
    custom_rank_name: str = "Fazendeiro Bagre"
    custom_rank_short_name: str = "Bagre"
    custom_rank_color: str = "#7C8A99"
    custom_rank_order: int = 1
    custom_rank_badge_variant: str = "low"

    # KDA
    avg_kills: float = 0.0
    avg_deaths: float = 0.0
    avg_assists: float = 0.0
    kda_ratio: float = 0.0
    
    # Campeões
    favorite_champion: Optional[str] = None
    player_stats_draft: Optional[list[dict[str, Any]]] = None
    mastery_champions: Optional[list[dict[str, Any]]] = None
    
    # Computados
    win_rate: float = Field(default=0.0, description="Taxa de vitória (%)")
    
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    
    model_config = {"from_attributes": True}


class PlayerLeaderboardEntry(BaseModel):
    """Entrada no leaderboard."""
    
    position: int = Field(..., ge=1, description="Posição no ranking")
    summoner_name: str
    custom_lp: int
    custom_mmr: int
    custom_wins: int
    custom_losses: int
    win_rate: float
    kda_ratio: float
    favorite_champion: Optional[str] = None
    custom_rank_key: str = "fazendeiro_bagre"
    custom_rank_name: str = "Fazendeiro Bagre"
    custom_rank_short_name: str = "Bagre"
    custom_rank_color: str = "#7C8A99"
    custom_rank_order: int = 1
    custom_rank_badge_variant: str = "low"

    model_config = {"from_attributes": True}


class PlayerStatsResponse(BaseModel):
    """Estatísticas detalhadas do jogador."""
    
    player: PlayerResponse
    recent_matches: list[dict[str, Any]] = Field(default_factory=list)
    champion_stats: list[dict[str, Any]] = Field(default_factory=list)


# Alias para compatibilidade
PlayerStats = PlayerStatsResponse
