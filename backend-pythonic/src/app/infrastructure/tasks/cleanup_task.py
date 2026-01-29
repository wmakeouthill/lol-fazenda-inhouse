"""
Cleanup Task

Tarefa de limpeza de dados expirados em memória e registros antigos no banco.
"""

from datetime import datetime, timedelta, timezone

from app.infrastructure.cache.memory_store import memory_store
from app.infrastructure.cache.concurrency import event_bus
from app.infrastructure.database.session import AsyncSessionLocal
from app.domain.entities.idempotency_request import IdempotencyRequest
from app.infrastructure.tasks.base import BackgroundTask
from sqlalchemy import delete
from sqlalchemy.engine import CursorResult
from typing import Any, cast


class CleanupTask(BackgroundTask):
    """
    Tarefa de limpeza de dados expirados.
    
    Executa a cada 5 minutos e remove:
    - Chaves expiradas do memory store
    - Sessões WebSocket inativas
    - Locks abandonados
    """
    
    DEFAULT_INTERVAL = 300.0  # 5 minutos
    IDEMPOTENCY_RETENTION_DAYS = 7
    
    def __init__(self, interval_seconds: float = DEFAULT_INTERVAL):
        super().__init__(
            name="cleanup",
            interval_seconds=interval_seconds,
        )
        self._last_cleanup_stats = {}
    
    async def execute(self) -> None:
        """Executa limpeza de dados expirados."""
        stats = {
            "expired_keys": 0,
            "idempotency_deleted": 0,
            "cleaned_locks": 0,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        
        # Limpa chaves expiradas do memory store
        expired_count = await memory_store.cleanup_expired()
        stats["expired_keys"] = expired_count
        
        # Limpa registros antigos de idempotência (somente completados)
        cutoff = datetime.now(timezone.utc) - timedelta(days=self.IDEMPOTENCY_RETENTION_DAYS)
        async with AsyncSessionLocal() as session:
            result = cast(CursorResult[Any], await session.execute(
                delete(IdempotencyRequest).where(
                    IdempotencyRequest.status == "completed",
                    IdempotencyRequest.created_at < cutoff,
                )
            ))
            await session.commit()
            stats["idempotency_deleted"] = result.rowcount or 0

        # Salva stats
        self._last_cleanup_stats = stats
        
        # Publica evento se limpou algo
        if expired_count > 0 or stats["idempotency_deleted"] > 0:
            await event_bus.publish("cleanup.completed", stats)
    
    def get_last_stats(self) -> dict:
        """Retorna estatísticas da última limpeza."""
        return self._last_cleanup_stats
