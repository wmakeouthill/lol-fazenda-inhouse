"""
Match Status Enum

Estados possíveis de uma partida durante seu ciclo de vida.
"""

from enum import Enum


class MatchStatus(str, Enum):
    """
    Estados de uma partida.
    
    Ciclo de vida:
    PENDING → ACCEPTING → DRAFT → IN_PROGRESS → COMPLETED
                ↓
              CANCELLED (se alguém recusar)
    """
    
    # Aguardando jogadores aceitarem
    PENDING = "pending"
    
    # Jogadores aceitando a partida (30s timeout)
    ACCEPTING = "accepting"
    
    # Fase de draft (pick/ban)
    DRAFT = "draft"
    
    # Jogo em andamento
    IN_PROGRESS = "in_progress"
    
    # Partida finalizada
    COMPLETED = "completed"
    
    # Partida cancelada (alguém recusou ou timeout)
    CANCELLED = "cancelled"
    
    @classmethod
    def get_active_statuses(cls) -> list["MatchStatus"]:
        """Retorna status que indicam partida ativa."""
        return [cls.PENDING, cls.ACCEPTING, cls.DRAFT, cls.IN_PROGRESS]
    
    @classmethod
    def get_finished_statuses(cls) -> list["MatchStatus"]:
        """Retorna status que indicam partida finalizada."""
        return [cls.COMPLETED, cls.CANCELLED]
    
    @property
    def is_active(self) -> bool:
        """Verifica se o status indica partida ativa."""
        return self in self.get_active_statuses()
    
    @property
    def is_finished(self) -> bool:
        """Verifica se o status indica partida finalizada."""
        return self in self.get_finished_statuses()
    
    @property
    def can_accept(self) -> bool:
        """Verifica se jogadores podem aceitar a partida."""
        return self == MatchStatus.ACCEPTING
    
    @property
    def can_draft(self) -> bool:
        """Verifica se pode iniciar/continuar draft."""
        return self == MatchStatus.DRAFT
