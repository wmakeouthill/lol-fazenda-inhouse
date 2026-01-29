"""
IdempotencyRequest Repository Interface
"""

from abc import abstractmethod
from typing import Optional

from app.domain.entities.idempotency_request import IdempotencyRequest
from app.domain.repositories.base import BaseRepository


class IdempotencyRequestRepository(BaseRepository[IdempotencyRequest]):
    """
    Interface do repositório de idempotência.
    """

    @abstractmethod
    async def get_by_scope_key(self, scope: str, key: str) -> Optional[IdempotencyRequest]:
        """Busca registro por escopo + chave."""
        ...
