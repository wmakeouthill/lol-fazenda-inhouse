"""
QueuePlayer Entity

Entidade que representa um jogador na fila de matchmaking.
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.domain.enums import Lane
from app.infrastructure.database.base import Base


class QueuePlayer(Base):
    """
    Entidade QueuePlayer - Jogador na fila de matchmaking.
    
    Representa um jogador aguardando partida com suas
    preferências de lane e tempo de espera.
    """
    
    __tablename__ = "queue_players"
    
    # === Identificação ===
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
        comment="FK para Player",
    )
    summoner_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        index=True,
        comment="Nome do invocador",
    )
    region: Mapped[str] = mapped_column(String(10), default="br1", comment="Região")
    
    custom_session_id: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
        index=True,
        comment="Sessao Electron/gRPC que entrou na fila",
    )
    
    # === Dados para Matchmaking ===
    custom_lp: Mapped[int] = mapped_column(Integer, default=0, comment="LP para ordenação")
    custom_mmr: Mapped[int] = mapped_column(Integer, default=1000, comment="MMR para balanceamento")
    
    # === Preferências de Lane ===
    primary_lane: Mapped[str] = mapped_column(
        String(20),
        default=Lane.FILL.value,
        comment="Lane preferencial",
    )
    secondary_lane: Mapped[str] = mapped_column(
        String(20),
        default=Lane.FILL.value,
        comment="Lane secundária",
    )
    
    # === Estado na Fila ===
    join_time: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        comment="Hora de entrada na fila",
    )
    queue_position: Mapped[int] = mapped_column(Integer, default=0, comment="Posição na fila")
    active: Mapped[bool] = mapped_column(
        "is_active",  # Nome da coluna no banco (compatível com Spring)
        Boolean, 
        default=True, 
        index=True, 
        comment="Se está ativo na fila"
    )
    
    # === Aceitação de Partida ===
    acceptance_status: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=True,
        comment="0=pendente, 1=aceito, 2=recusado",
    )
    
    # =========================================
    # MÉTODOS DE DOMÍNIO (Rich Entity)
    # =========================================
    
    @property
    def primary_lane_enum(self) -> Lane:
        """Retorna primary_lane como enum."""
        try:
            return Lane(self.primary_lane)
        except ValueError:
            return Lane.FILL
    
    @property
    def secondary_lane_enum(self) -> Lane:
        """Retorna secondary_lane como enum."""
        try:
            return Lane(self.secondary_lane)
        except ValueError:
            return Lane.FILL
    
    @property
    def wait_time_seconds(self) -> int:
        """Retorna tempo de espera em segundos."""
        if not self.join_time:
            return 0
        delta = datetime.now(self.join_time.tzinfo) - self.join_time
        return int(delta.total_seconds())
    
    @property
    def wait_time_formatted(self) -> str:
        """Retorna tempo de espera formatado (MM:SS)."""
        seconds = self.wait_time_seconds
        minutes = seconds // 60
        secs = seconds % 60
        return f"{minutes:02d}:{secs:02d}"
    
    @property
    def is_fill(self) -> bool:
        """Verifica se jogador aceita qualquer posição."""
        return (
            self.primary_lane_enum == Lane.FILL
            or self.secondary_lane_enum == Lane.FILL
        )
    
    @property
    def has_accepted(self) -> bool:
        """Verifica se aceitou a partida."""
        return self.acceptance_status == 1
    
    @property
    def has_declined(self) -> bool:
        """Verifica se recusou a partida."""
        return self.acceptance_status == 2
    
    @property
    def is_pending_acceptance(self) -> bool:
        """Verifica se ainda não respondeu."""
        return self.acceptance_status == 0
    
    # === Métodos de Negócio ===
    
    def accept_match(self) -> None:
        """Aceita a partida encontrada."""
        self.acceptance_status = 1
    
    def decline_match(self) -> None:
        """Recusa a partida encontrada."""
        self.acceptance_status = 2
    
    def reset_acceptance(self) -> None:
        """Reseta status de aceitação (para re-queue)."""
        self.acceptance_status = 0
    
    def deactivate(self) -> None:
        """Remove da fila ativa."""
        self.active = False
    
    def reactivate(self) -> None:
        """Reativa na fila."""
        self.active = True
        self.reset_acceptance()
        self.join_time = datetime.now()
    
    def update_position(self, new_position: int) -> None:
        """Atualiza posição na fila."""
        self.queue_position = new_position
    
    def set_lanes(self, primary: Lane, secondary: Lane) -> None:
        """
        Define preferências de lane.
        
        Args:
            primary: Lane preferencial
            secondary: Lane secundária
        """
        self.primary_lane = primary.value
        self.secondary_lane = secondary.value
    
    def can_play_lane(self, lane: Lane) -> bool:
        """
        Verifica se jogador pode jogar uma lane.
        
        Args:
            lane: Lane a verificar
            
        Returns:
            True se pode jogar a lane
        """
        if self.is_fill:
            return True
        return lane in [self.primary_lane_enum, self.secondary_lane_enum]
    
    def to_queue_info_dict(self) -> dict:
        """Retorna dados para exibição na fila."""
        return {
            "summoner_name": self.summoner_name,
            "custom_session_id": self.custom_session_id,
            "position": self.queue_position,
            "wait_time": self.wait_time_formatted,
            "custom_lp": self.custom_lp,
            "custom_mmr": self.custom_mmr,
            "primary_lane": self.primary_lane,
            "secondary_lane": self.secondary_lane,
            "acceptance_status": self.acceptance_status,
        }
    
    def __repr__(self) -> str:
        return (
            f"<QueuePlayer(id={self.id}, "
            f"summoner_name='{self.summoner_name}', "
            f"position={self.queue_position}, "
            f"active={self.active})>"
        )
