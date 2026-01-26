"""
Champion Refresh Task

Tarefa que atualiza periodicamente a lista de campeões.
"""

import asyncio
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from app.infrastructure.cache.concurrency import event_bus
from app.infrastructure.tasks.base import BackgroundTask

if TYPE_CHECKING:
    from app.infrastructure.external.champion_service import ChampionService


class ChampionRefreshTask(BackgroundTask):
    """
    Tarefa que atualiza lista de campeões.
    
    Executa a cada 1 hora e:
    - Busca lista atualizada do Data Dragon
    - Atualiza cache local
    - Detecta novos campeões
    """
    
    DEFAULT_INTERVAL = 3600.0  # 1 hora
    
    def __init__(
        self,
        champion_service: "ChampionService",
        interval_seconds: float = DEFAULT_INTERVAL,
    ):
        super().__init__(
            name="champion_refresh",
            interval_seconds=interval_seconds,
        )
        self._champion_service = champion_service
        self._refresh_count = 0
        self._last_champion_count = 0
        self._new_champions_detected = []
    
    async def execute(self) -> None:
        """Atualiza lista de campeões."""
        try:
            # Conta campeões antes
            previous_count = self._last_champion_count
            
            # Força refresh do cache
            await self._champion_service.refresh_champions()
            
            # Conta campeões depois
            champions = await self._champion_service.get_all_champions()
            current_count = len(champions)
            
            self._refresh_count += 1
            self._last_champion_count = current_count
            
            # Detecta novos campeões
            if previous_count > 0 and current_count > previous_count:
                new_count = current_count - previous_count
                
                await event_bus.publish("champions.updated", {
                    "total_champions": current_count,
                    "new_champions": new_count,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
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
            "refresh_count": self._refresh_count,
            "champion_count": self._last_champion_count,
            "run_count": self._run_count,
            "error_count": self._error_count,
        }
