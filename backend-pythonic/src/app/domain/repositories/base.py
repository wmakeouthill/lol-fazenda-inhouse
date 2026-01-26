"""
Repository Interfaces

Interfaces abstratas dos repositórios (Ports do Hexagonal Architecture).
Definem o contrato que a infraestrutura deve implementar.
"""

from abc import ABC, abstractmethod
from typing import Generic, Optional, Sequence, TypeVar

T = TypeVar("T")


class BaseRepository(ABC, Generic[T]):
    """
    Interface base para repositórios.
    
    Segue o padrão Repository do DDD para abstrair acesso a dados.
    """
    
    @abstractmethod
    async def get_by_id(self, id: int) -> Optional[T]:
        """Busca entidade pelo ID."""
        ...
    
    @abstractmethod
    async def get_all(
        self,
        skip: int = 0,
        limit: int = 100,
    ) -> Sequence[T]:
        """Lista todas as entidades com paginação."""
        ...
    
    @abstractmethod
    async def add(self, entity: T) -> T:
        """Adiciona nova entidade."""
        ...
    
    @abstractmethod
    async def update(self, entity: T) -> T:
        """Atualiza entidade existente."""
        ...
    
    @abstractmethod
    async def delete(self, id: int) -> bool:
        """Remove entidade pelo ID."""
        ...
    
    @abstractmethod
    async def count(self) -> int:
        """Conta total de entidades."""
        ...
