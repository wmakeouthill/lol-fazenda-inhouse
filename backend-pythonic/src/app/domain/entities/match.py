"""
Match Entity

Entidade rica que representa uma partida customizada.
"""

import json
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import Boolean, DateTime, Integer, String
from sqlalchemy.dialects.postgresql import JSON
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.domain.names import normalize_identity
from app.domain.enums import MatchStatus
from app.infrastructure.database.base import Base


class Match(Base):
    """
    Entidade Match - Partida customizada.
    
    Representa uma partida com times, draft, resultado,
    e dados do LCU quando vinculada.
    
    Ciclo de vida:
    1. PENDING - Aguardando aceitação
    2. ACCEPTING - Jogadores aceitando (30s)
    3. DRAFT - Fase de pick/ban
    4. IN_PROGRESS - Jogo rodando
    5. COMPLETED - Finalizada com resultado
    """
    
    __tablename__ = "custom_matches"
    
    # === Identificação ===
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[Optional[str]] = mapped_column(
        String(100),
        nullable=True,
        comment="Título da partida",
    )
    description: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
        comment="Descrição",
    )
    
    # === Times (JSON arrays de summoner names) ===
    team1_players_json: Mapped[list[str]] = mapped_column(
        JSON,
        nullable=False,
        comment="Lista de jogadores time 1 (JSON)",
    )
    team2_players_json: Mapped[list[str]] = mapped_column(
        JSON,
        nullable=False,
        comment="Lista de jogadores time 2 (JSON)",
    )
    
    # === Resultado ===
    winner_team: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
        comment="Time vencedor (1 ou 2)",
    )
    actual_winner: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
        comment="Vencedor real detectado pelo LCU",
    )
    
    # === Metadados ===
    created_by: Mapped[Optional[str]] = mapped_column(
        String(100),
        nullable=True,
        comment="Criador da partida",
    )
    match_leader: Mapped[Optional[str]] = mapped_column(
        String(100),
        nullable=True,
        comment="Líder da partida",
    )
    game_mode: Mapped[str] = mapped_column(
        String(50),
        default="CLASSIC",
        comment="Modo de jogo",
    )
    duration: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
        comment="Duração em segundos",
    )
    status: Mapped[str] = mapped_column(
        String(20),
        default=MatchStatus.PENDING.value,
        index=True,
        comment="Status da partida",
    )
    
    # === MMR dos Times ===
    average_mmr_team1: Mapped[int] = mapped_column(Integer, default=0, comment="MMR médio time 1")
    average_mmr_team2: Mapped[int] = mapped_column(Integer, default=0, comment="MMR médio time 2")
    
    # === Dados de LP e MMR (JSON) ===
    lp_changes: Mapped[Optional[dict[str, int]]] = mapped_column(
        JSON,
        nullable=True,
        comment="Mudanças de LP por jogador",
    )
    mmr_changes: Mapped[Optional[dict[str, int]]] = mapped_column(
        JSON,
        nullable=True,
        comment="Mudanças de MMR por jogador",
    )
    participants_data: Mapped[Optional[list[dict[str, Any]]]] = mapped_column(
        JSON,
        nullable=True,
        comment="Dados completos dos participantes",
    )
    
    # === Dados do Draft (JSON) ===
    pick_ban_data: Mapped[Optional[dict[str, Any]]] = mapped_column(
        JSON,
        nullable=True,
        comment="Dados de pick/ban",
    )
    
    # === Integração LCU ===
    riot_game_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        nullable=True,
        comment="ID do jogo na Riot",
    )
    detected_by_lcu: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        comment="Detectado via LCU",
    )
    lcu_match_data: Mapped[Optional[dict[str, Any]]] = mapped_column(
        JSON,
        nullable=True,
        comment="Dados completos do LCU",
    )
    linked_results: Mapped[Optional[dict[str, Any]]] = mapped_column(
        JSON,
        nullable=True,
        comment="Resultados vinculados",
    )
    
    # === Multi-instância ===
    owner_backend_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        nullable=True,
        comment="ID do backend dono",
    )
    
    # === Timestamps ===
    created_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        comment="Data de criação",
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="Data de finalização",
    )
    
    # =========================================
    # MÉTODOS DE DOMÍNIO (Rich Entity)
    # =========================================
    
    @property
    def team1_players(self) -> list[str]:
        """Retorna lista de jogadores do time 1."""
        if isinstance(self.team1_players_json, str):
            return json.loads(self.team1_players_json)
        return self.team1_players_json or []
    
    @team1_players.setter
    def team1_players(self, players: list[str]) -> None:
        """Define jogadores do time 1."""
        self.team1_players_json = players
    
    @property
    def team2_players(self) -> list[str]:
        """Retorna lista de jogadores do time 2."""
        if isinstance(self.team2_players_json, str):
            return json.loads(self.team2_players_json)
        return self.team2_players_json or []
    
    @team2_players.setter
    def team2_players(self, players: list[str]) -> None:
        """Define jogadores do time 2."""
        self.team2_players_json = players
    
    @property
    def all_players(self) -> list[str]:
        """Retorna todos os jogadores da partida."""
        return self.team1_players + self.team2_players
    
    @property
    def match_status(self) -> MatchStatus:
        """Retorna status como enum."""
        return MatchStatus(self.status)
    
    @match_status.setter
    def match_status(self, status: MatchStatus) -> None:
        """Define status da partida."""
        self.status = status.value
    
    @property
    def is_active(self) -> bool:
        """Verifica se partida está ativa."""
        return self.match_status.is_active
    
    @property
    def is_completed(self) -> bool:
        """Verifica se partida está completa."""
        return self.match_status == MatchStatus.COMPLETED
    
    @property
    def can_accept(self) -> bool:
        """Verifica se jogadores podem aceitar."""
        return self.match_status.can_accept
    
    @property
    def can_draft(self) -> bool:
        """Verifica se pode fazer draft."""
        return self.match_status.can_draft
    
    @property
    def player_count(self) -> int:
        """Retorna número total de jogadores."""
        return len(self.all_players)
    
    @property
    def is_balanced(self) -> bool:
        """Verifica se times estão balanceados (5v5)."""
        return len(self.team1_players) == 5 and len(self.team2_players) == 5
    
    @property
    def mmr_difference(self) -> int:
        """Retorna diferença de MMR entre times."""
        return abs(self.average_mmr_team1 - self.average_mmr_team2)
    
    # === Métodos de Negócio ===
    
    def is_player_in_match(self, summoner_name: str) -> bool:
        """
        Verifica se jogador está na partida.
        
        Args:
            summoner_name: Nome do invocador
            
        Returns:
            True se jogador está na partida
        """
        normalized = normalize_identity(summoner_name).replace(" ", "")
        all_normalized = [normalize_identity(p).replace(" ", "") for p in self.all_players]
        return normalized in all_normalized
    
    def get_player_team(self, summoner_name: str) -> Optional[int]:
        """
        Retorna o time do jogador (1 ou 2).
        
        Args:
            summoner_name: Nome do invocador
            
        Returns:
            1 ou 2 se encontrado, None caso contrário
        """
        normalized = normalize_identity(summoner_name).replace(" ", "")
        
        team1_normalized = [normalize_identity(p).replace(" ", "") for p in self.team1_players]
        if normalized in team1_normalized:
            return 1
        
        team2_normalized = [normalize_identity(p).replace(" ", "") for p in self.team2_players]
        if normalized in team2_normalized:
            return 2
        
        return None
    
    def start_acceptance_phase(self) -> None:
        """Inicia fase de aceitação da partida."""
        if self.match_status != MatchStatus.PENDING:
            raise ValueError(f"Não pode iniciar aceitação no status {self.status}")
        self.match_status = MatchStatus.ACCEPTING
    
    def start_draft_phase(self) -> None:
        """Inicia fase de draft."""
        if self.match_status != MatchStatus.ACCEPTING:
            raise ValueError(f"Não pode iniciar draft no status {self.status}")
        self.match_status = MatchStatus.DRAFT
    
    def start_game(self) -> None:
        """Inicia o jogo (após draft completo)."""
        if self.match_status != MatchStatus.DRAFT:
            raise ValueError(f"Não pode iniciar jogo no status {self.status}")
        self.match_status = MatchStatus.IN_PROGRESS
    
    def complete(self, winner_team: int) -> None:
        """
        Finaliza a partida.
        
        Args:
            winner_team: Time vencedor (1 ou 2)
        """
        if winner_team not in [1, 2]:
            raise ValueError("winner_team deve ser 1 ou 2")
        
        self.winner_team = winner_team
        self.match_status = MatchStatus.COMPLETED
        self.completed_at = datetime.now()
    
    def cancel(self) -> None:
        """Cancela a partida."""
        self.match_status = MatchStatus.CANCELLED
        self.completed_at = datetime.now()

    def bump_version(self) -> int:
        """Soma 1 na versão que as telas usam para descartar aviso velho."""
        data = dict(self.pick_ban_data or {})
        data["version"] = int(data.get("version") or 0) + 1
        self.pick_ban_data = data
        return data["version"]
    
    def link_with_lcu(
        self,
        riot_game_id: str,
        lcu_data: dict[str, Any],
        actual_winner: int
    ) -> None:
        """
        Vincula partida com dados do LCU.
        
        Args:
            riot_game_id: ID do jogo na Riot
            lcu_data: Dados completos do LCU
            actual_winner: Vencedor detectado
        """
        self.riot_game_id = riot_game_id
        self.lcu_match_data = lcu_data
        self.actual_winner = actual_winner
        self.detected_by_lcu = True
    
    def set_lp_changes(self, changes: dict[str, int]) -> None:
        """
        Define mudanças de LP por jogador.
        
        Args:
            changes: Dict {summoner_name: lp_change}
        """
        self.lp_changes = changes
    
    def set_draft_data(self, draft_data: dict[str, Any]) -> None:
        """
        Define dados do draft.
        
        Args:
            draft_data: Dados completos de pick/ban
        """
        self.pick_ban_data = draft_data
    
    def to_summary_dict(self) -> dict[str, Any]:
        """Retorna resumo da partida para API."""
        return {
            "id": self.id,
            "status": self.status,
            "team1_players": self.team1_players,
            "team2_players": self.team2_players,
            "winner_team": self.winner_team,
            "average_mmr_team1": self.average_mmr_team1,
            "average_mmr_team2": self.average_mmr_team2,
            "duration": self.duration,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
        }
    
    def __repr__(self) -> str:
        return f"<Match(id={self.id}, status='{self.status}', players={self.player_count})>"
