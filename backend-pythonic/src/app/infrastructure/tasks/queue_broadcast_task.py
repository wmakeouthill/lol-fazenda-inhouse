"""
Queue Broadcast Task

Tarefa que envia status da fila via WebSocket periodicamente.
"""

from app.infrastructure.cache.concurrency import event_bus
from app.infrastructure.database.session import AsyncSessionLocal
from app.infrastructure.repositories.queue_player_repository_impl import (
    SQLAlchemyQueuePlayerRepository,
)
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
        """Envia status da fila via event bus e WebSocket."""
        async with AsyncSessionLocal() as session:
            queue_repo = SQLAlchemyQueuePlayerRepository(session)
            players = list(await queue_repo.get_all_in_queue())

        def lane_display_name(lane: str | None) -> str:
            mapping = {
                "top": "Topo",
                "jungle": "Selva",
                "mid": "Meio",
                "bot": "Atirador",
                "adc": "Atirador",
                "support": "Suporte",
                "fill": "Qualquer",
            }
            return mapping.get((lane or "").lower(), "Qualquer")

        players_data: list[dict] = []
        for index, player in enumerate(players, start=1):
            join_time = player.join_time.isoformat() if player.join_time else None
            primary_lane = player.primary_lane or "fill"
            secondary_lane = player.secondary_lane or "fill"
            players_data.append({
                "summonerName": player.summoner_name,
                "tagLine": None,
                "primaryLane": primary_lane,
                "secondaryLane": secondary_lane,
                "primaryLaneDisplay": lane_display_name(primary_lane),
                "secondaryLaneDisplay": lane_display_name(secondary_lane),
                "mmr": getattr(player, "custom_mmr", None) or 0,
                "queuePosition": index,
                "joinTime": join_time,
                "isCurrentPlayer": False,
            })

        await event_bus.publish("queue.status", {
            "count": len(players_data),
            "players": players_data,
            "ready_for_match": len(players_data) >= 10,
        })

        try:
            from app.interfaces.websocket.connection_manager import (
                WebSocketMessage,
                WebSocketMessageType,
                ws_manager,
            )

            await ws_manager.broadcast(
                WebSocketMessage(
                    type=WebSocketMessageType.QUEUE_UPDATE,
                    data=players_data,
                )
            )
        except Exception:
            # Broadcast é melhor esforço; o event bus permanece como fallback interno.
            pass
