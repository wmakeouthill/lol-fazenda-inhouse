"""
Draft Timeout Task

Tarefa que verifica timeouts de ações no draft.
"""

import asyncio
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from app.infrastructure.cache.concurrency import event_bus
from app.infrastructure.tasks.base import BackgroundTask

if TYPE_CHECKING:
    from app.application.services.draft_service import DraftService


class DraftTimeoutTask(BackgroundTask):
    """
    Tarefa que monitora timeouts de draft.
    
    Executa a cada 1 segundo e:
    - Verifica se o timer de pick/ban expirou
    - Executa auto-pick quando timeout
    - Avança para próxima ação
    """
    
    DEFAULT_INTERVAL = 1.0  # 1 segundo
    ACTION_TIMEOUT = 45  # ✅ Aumentado de 30 para 45 segundos por ação (consistência com DEFAULT_TIMER_SECONDS)
    
    def __init__(
        self,
        draft_service: "DraftService",
        interval_seconds: float = DEFAULT_INTERVAL,
    ):
        super().__init__(
            name="draft_timeout",
            interval_seconds=interval_seconds,
        )
        self._draft_service = draft_service
        self._auto_picks_executed = 0
        self._auto_bans_executed = 0
    
    async def execute(self) -> None:
        """Verifica e processa timeouts de draft."""
        try:
            # Busca drafts ativos
            active_drafts = await self._draft_service.get_active_drafts()
            
            now = datetime.now(timezone.utc)
            
            for draft in active_drafts:
                match_id = draft.get("match_id")
                if match_id is None:
                    continue
                    
                current_action = draft.get("current_action", {})
                action_started_at = current_action.get("started_at")
                
                if not action_started_at:
                    continue
                
                # Calcula tempo decorrido
                elapsed = (now - action_started_at).total_seconds()
                
                if elapsed >= self.ACTION_TIMEOUT:
                    action_type = current_action.get("type", "pick")
                    
                    # Executa auto-pick/ban
                    await self._draft_service.handle_timeout(match_id)
                    
                    if action_type == "pick":
                        self._auto_picks_executed += 1
                    else:
                        self._auto_bans_executed += 1
                    
                    # Publica evento
                    await event_bus.publish("draft.timeout", {
                        "match_id": match_id,
                        "action_type": action_type,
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
            "auto_picks_executed": self._auto_picks_executed,
            "auto_bans_executed": self._auto_bans_executed,
            "run_count": self._run_count,
            "error_count": self._error_count,
        }
