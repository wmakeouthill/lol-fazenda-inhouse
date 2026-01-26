"""
Game Monitoring Task

Tarefa que monitora partidas em progresso.
"""

import asyncio
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from app.infrastructure.cache.concurrency import event_bus
from app.infrastructure.tasks.base import BackgroundTask

if TYPE_CHECKING:
    from app.application.services.game_monitoring_service import GameMonitoringService


class GameMonitoringTask(BackgroundTask):
    """
    Tarefa que monitora partidas em progresso.
    
    Executa a cada 10 segundos e:
    - Verifica status das partidas via LCU
    - Detecta fim de partida
    - Processa resultado e atualiza LP
    - Gerencia timeout de partidas (2h máx)
    """
    
    DEFAULT_INTERVAL = 10.0  # 10 segundos
    MAX_GAME_DURATION = 7200  # 2 horas em segundos
    
    def __init__(
        self,
        monitoring_service: "GameMonitoringService",
        interval_seconds: float = DEFAULT_INTERVAL,
    ):
        super().__init__(
            name="game_monitoring",
            interval_seconds=interval_seconds,
        )
        self._monitoring_service = monitoring_service
        self._games_completed = 0
        self._games_timed_out = 0
    
    async def execute(self) -> None:
        """Monitora partidas em progresso."""
        try:
            # Busca partidas em progresso
            active_games = await self._monitoring_service.get_active_games()
            
            now = datetime.now(timezone.utc)
            
            for game in active_games:
                match_id = game.get("match_id")
                if match_id is None:
                    continue
                    
                started_at = game.get("started_at")
                
                # Verifica timeout (2h)
                if started_at:
                    elapsed = (now - started_at).total_seconds()
                    if elapsed >= self.MAX_GAME_DURATION:
                        await self._monitoring_service.handle_timeout(match_id)
                        self._games_timed_out += 1
                        
                        await event_bus.publish("game.timeout", {
                            "match_id": match_id,
                            "duration_seconds": elapsed,
                            "timestamp": now.isoformat(),
                        })
                        continue
                
                # Verifica status via LCU
                status = await self._monitoring_service.check_game_status(match_id)
                
                if status.get("completed"):
                    # Processa resultado
                    winner_team = status.get("winner_team", "")
                    await self._monitoring_service.process_game_result(
                        match_id,
                        winner_team,
                        status.get("game_data"),
                    )
                    
                    self._games_completed += 1
                    
                    await event_bus.publish("game.completed", {
                        "match_id": match_id,
                        "winner_team": status.get("winner_team"),
                        "duration_seconds": status.get("duration"),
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
            "games_completed": self._games_completed,
            "games_timed_out": self._games_timed_out,
            "run_count": self._run_count,
            "error_count": self._error_count,
        }
