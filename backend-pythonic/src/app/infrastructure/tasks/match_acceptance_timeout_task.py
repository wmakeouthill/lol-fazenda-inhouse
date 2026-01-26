"""
Match Acceptance Timeout Task

Tarefa que verifica timeouts de sessões de aceitação.
"""

import asyncio
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

from app.infrastructure.cache.concurrency import event_bus
from app.infrastructure.tasks.base import BackgroundTask

if TYPE_CHECKING:
    from app.application.services.match_acceptance_service import MatchAcceptanceService


class MatchAcceptanceTimeoutTask(BackgroundTask):
    """
    Tarefa que monitora timeouts de aceitação.
    
    Executa a cada 1 segundo e:
    - Verifica sessões de aceitação expiradas
    - Cancela partidas com timeout
    - Retorna jogadores à fila
    """
    
    DEFAULT_INTERVAL = 1.0  # 1 segundo
    ACCEPTANCE_TIMEOUT = 30  # 30 segundos para aceitar
    
    def __init__(
        self,
        acceptance_service: "MatchAcceptanceService",
        interval_seconds: float = DEFAULT_INTERVAL,
    ):
        super().__init__(
            name="match_acceptance_timeout",
            interval_seconds=interval_seconds,
        )
        self._acceptance_service = acceptance_service
        self._processed_timeouts = 0
    
    async def execute(self) -> None:
        """Verifica e processa timeouts de aceitação."""
        try:
            # Busca sessões de aceitação ativas
            active_sessions = await self._acceptance_service.get_active_sessions()
            
            now = datetime.now(timezone.utc)
            
            for session in active_sessions:
                # Verifica se expirou
                expires_at = session.get("expires_at")
                if expires_at and now > expires_at:
                    match_id = session.get("match_id")
                    if match_id is None:
                        continue
                    
                    # Processa timeout
                    await self._acceptance_service.handle_timeout(match_id)
                    self._processed_timeouts += 1
                    
                    # Publica evento
                    await event_bus.publish("match.acceptance.timeout", {
                        "match_id": match_id,
                        "reason": "timeout",
                        "timestamp": now.isoformat(),
                    })
                    
        except Exception as e:
            self._error_count += 1
            await event_bus.publish("task.error", {
                "task": self.name,
                "error": str(e),
            })
    
    def get_stats(self) -> dict:
        """Retorna estatísticas da task."""
        return {
            "processed_timeouts": self._processed_timeouts,
            "run_count": self._run_count,
            "error_count": self._error_count,
        }
