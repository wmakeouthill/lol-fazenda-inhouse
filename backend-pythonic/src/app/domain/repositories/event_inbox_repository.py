"""
EventInbox Repository Interface

Interface para o repositório de inbox de eventos.
"""

from abc import abstractmethod
from typing import Optional, Sequence

from app.domain.entities.event_inbox import EventInbox
from app.domain.repositories.base import BaseRepository


class EventInboxRepository(BaseRepository[EventInbox]):
    """
    Interface do repositório de inbox de eventos.
    
    Garante processamento idempotente de eventos em
    ambiente multi-instância.
    """
    
    @abstractmethod
    async def get_by_event_id(self, event_id: str) -> Optional[EventInbox]:
        """Busca evento pelo ID único."""
        ...
    
    @abstractmethod
    async def exists(self, event_id: str) -> bool:
        """Verifica se evento já foi registrado."""
        ...
    
    @abstractmethod
    async def get_unprocessed(
        self,
        event_type: Optional[str] = None,
        limit: int = 100,
    ) -> Sequence[EventInbox]:
        """
        Busca eventos não processados.
        
        Args:
            event_type: Filtrar por tipo (opcional)
            limit: Máximo de eventos a retornar
        """
        ...
    
    @abstractmethod
    async def mark_processed(self, event_id: str) -> bool:
        """
        Marca evento como processado.
        
        Returns:
            True se marcou, False se não encontrou.
        """
        ...
    
    @abstractmethod
    async def get_by_match_id(self, match_id: int) -> Sequence[EventInbox]:
        """Busca todos os eventos relacionados a uma partida."""
        ...
    
    @abstractmethod
    async def cleanup_old_events(self, older_than_days: int = 30) -> int:
        """
        Remove eventos antigos já processados.
        
        Args:
            older_than_days: Remover eventos mais velhos que X dias
            
        Returns:
            Número de eventos removidos.
        """
        ...
