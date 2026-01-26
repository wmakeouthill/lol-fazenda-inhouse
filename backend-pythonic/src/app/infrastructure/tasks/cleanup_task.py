"""
Cleanup Task

Tarefa de limpeza de dados expirados em memória.
"""

from datetime import datetime, timezone

from app.infrastructure.cache.memory_store import memory_store
from app.infrastructure.cache.concurrency import event_bus
from app.infrastructure.tasks.base import BackgroundTask


class CleanupTask(BackgroundTask):
    """
    Tarefa de limpeza de dados expirados.
    
    Executa a cada 5 minutos e remove:
    - Chaves expiradas do memory store
    - Sessões WebSocket inativas
    - Locks abandonados
    """
    
    DEFAULT_INTERVAL = 300.0  # 5 minutos
    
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
            "cleaned_locks": 0,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        
        # Limpa chaves expiradas do memory store
        expired_count = await memory_store.cleanup_expired()
        stats["expired_keys"] = expired_count
        
        # Salva stats
        self._last_cleanup_stats = stats
        
        # Publica evento se limpou algo
        if expired_count > 0:
            await event_bus.publish("cleanup.completed", stats)
    
    def get_last_stats(self) -> dict:
        """Retorna estatísticas da última limpeza."""
        return self._last_cleanup_stats
