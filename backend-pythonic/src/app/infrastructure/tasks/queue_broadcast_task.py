"""
Queue Broadcast Task

Tarefa que envia status da fila via WebSocket periodicamente.
"""

from app.infrastructure.cache.concurrency import event_bus
from app.infrastructure.cache.state_manager import state_manager
from app.infrastructure.tasks.base import BackgroundTask


class QueueBroadcastTask(BackgroundTask):
    """
    Tarefa de broadcast do status da fila.
    
    Executa a cada 3 segundos e envia o estado atual
    da fila para todos os clientes conectados.
    """
    
    DEFAULT_INTERVAL = 3.0
    
    def __init__(self, interval_seconds: float = DEFAULT_INTERVAL):
        super().__init__(
            name="queue_broadcast",
            interval_seconds=interval_seconds,
        )
    
    async def execute(self) -> None:
        """Envia status da fila via event bus."""
        queue_state = await state_manager.get_queue_state()
        
        # Prepara dados para broadcast
        players_data = []
        for name, player in queue_state.players.items():
            players_data.append({
                "summoner_name": name,
                "primary_lane": player.primary_lane.value if player.primary_lane else None,
                "secondary_lane": player.secondary_lane.value if player.secondary_lane else None,
                "fill": player.fill,
                "joined_at": player.joined_at.isoformat(),
            })
        
        # Ordena por tempo de entrada
        players_data.sort(key=lambda p: p["joined_at"])
        
        # Publica evento
        await event_bus.publish("queue.status", {
            "count": queue_state.count,
            "players": players_data,
            "is_popping": queue_state.is_popping,
            "last_pop_time": (
                queue_state.last_pop_time.isoformat() 
                if queue_state.last_pop_time else None
            ),
            "ready_for_match": queue_state.count >= 10,
        })
