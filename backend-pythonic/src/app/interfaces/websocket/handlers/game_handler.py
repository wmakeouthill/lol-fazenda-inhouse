"""
Game Handler - Handler para eventos de jogo.

Processa ações relacionadas ao jogo em andamento (in-game).
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, TYPE_CHECKING, Callable, Awaitable, TypeVar

from app.application.services.game_monitoring_service import get_game_monitoring_service
from app.application.services.match_completion_service import MatchCompletionService
from app.application.services.match_service import MatchService
from app.infrastructure.database.session import AsyncSessionLocal
from app.infrastructure.repositories.match_repository_impl import SQLAlchemyMatchRepository
from app.infrastructure.repositories.player_repository_impl import SQLAlchemyPlayerRepository
from app.interfaces.websocket.handlers.base import BaseHandler, IncomingMessage

if TYPE_CHECKING:
    from app.interfaces.websocket.connection_manager import ConnectionManager

T = TypeVar("T")

logger = logging.getLogger(__name__)
MATCH_ID_REQUIRED_MESSAGE = "ID da partida não informado"


# Tipos de mensagem específicos do Game (extensão)
class GameMessageType:
    """Tipos de mensagem específicos do jogo."""
    GAME_LOADING = "GAME_LOADING"
    GAME_IN_PROGRESS = "GAME_IN_PROGRESS"
    GAME_STATS_UPDATE = "GAME_STATS_UPDATE"
    GAME_PAUSED = "GAME_PAUSED"
    GAME_RESUMED = "GAME_RESUMED"


class GameHandler(BaseHandler):
    """
    Handler para eventos de jogo.
    
    Ações suportadas:
    - game.status: Consultar status do jogo
    - game.subscribe: Inscrever-se para atualizações
    - game.report: Reportar resultado (manual)
    """
    
    def __init__(
        self,
        connection_manager: ConnectionManager,
        game_monitoring_service: Any = None,  # GameMonitoringService
    ):
        super().__init__(connection_manager)
        self._monitoring_service = game_monitoring_service

    def _get_monitoring_service(self):
        return self._monitoring_service or get_game_monitoring_service()

    async def _run_with_match_service(
        self,
        action: Callable[[MatchService], Awaitable[T]],
    ) -> T:
        async with AsyncSessionLocal() as session:
            service = MatchService(
                SQLAlchemyMatchRepository(session),
                SQLAlchemyPlayerRepository(session),
            )
            try:
                result = await action(service)
                await session.commit()
                return result
            except Exception:
                await session.rollback()
                raise

    async def _run_with_match_completion_service(
        self,
        action: Callable[[MatchCompletionService], Awaitable[T]],
    ) -> T:
        async with AsyncSessionLocal() as session:
            service = MatchCompletionService(
                match_repository=SQLAlchemyMatchRepository(session),
                player_repository=SQLAlchemyPlayerRepository(session),
                monitoring_service=self._get_monitoring_service(),
            )
            try:
                result = await action(service)
                await session.commit()
                return result
            except Exception:
                await session.rollback()
                raise
    
    @property
    def domain(self) -> str:
        return "game"
    
    async def handle(self, message: IncomingMessage) -> None:
        """Processa mensagem de jogo."""
        action = message.action.removeprefix("game.")
        
        match action:
            case "status":
                await self._handle_status(message)
            case "subscribe":
                await self._handle_subscribe(message)
            case "unsubscribe":
                await self._handle_unsubscribe(message)
            case "report":
                await self._handle_report(message)
            case _:
                await self.send_error(
                    message.connection_id,
                    f"Ação de jogo desconhecida: {action}",
                )
    
    async def _handle_status(self, message: IncomingMessage) -> None:
        """Retorna status do jogo."""
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        match_id = message.data.get("matchId")
        
        if not match_id:
            await self.send_error(message.connection_id, MATCH_ID_REQUIRED_MESSAGE)
            return
        
        monitoring_service = self._get_monitoring_service()
        state = await monitoring_service.get_game_state(int(match_id))

        if state:
            duration = 0
            if state.started_at:
                now = (
                    datetime.now(state.started_at.tzinfo)
                    if state.started_at.tzinfo
                    else datetime.now()
                )
                duration = int((now - state.started_at).total_seconds())

            await self.send_to_connection(
                message.connection_id,
                WebSocketMessageType.MATCH_UPDATED,
                {
                    "matchId": match_id,
                    "gameStatus": state.phase.value,
                    "phase": state.phase.value,
                    "duration": duration,
                    "winner": state.winner.value if state.winner else None,
                    "lcuGameId": state.lcu_game_id,
                },
            )
            return

        match = await self._run_with_match_service(
            lambda service: service.get_by_id(int(match_id))
        )

        await self.send_to_connection(
            message.connection_id,
            WebSocketMessageType.MATCH_UPDATED,
            {
                "matchId": match_id,
                "gameStatus": match.status.value,
                "phase": match.status.value,
                "duration": match.duration or 0,
            },
        )
    
    async def _handle_subscribe(self, message: IncomingMessage) -> None:
        """Inscreve conexão para atualizações de jogo."""
        match_id = message.data.get("matchId")
        
        if not match_id:
            await self.send_error(message.connection_id, MATCH_ID_REQUIRED_MESSAGE)
            return
        
        await self._manager.join_match(message.connection_id, match_id)
        logger.debug(f"Conexão {message.connection_id} inscrita em game de match:{match_id}")
    
    async def _handle_unsubscribe(self, message: IncomingMessage) -> None:
        """Cancela inscrição de atualizações de jogo."""
        match_id = message.data.get("matchId")
        
        if not match_id:
            await self.send_error(message.connection_id, MATCH_ID_REQUIRED_MESSAGE)
            return
        
        await self._manager.leave_match(message.connection_id, match_id)
    
    async def _handle_report(self, message: IncomingMessage) -> None:
        """Processa reporte manual de resultado."""
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        summoner_name = message.summoner_name
        match_id = message.data.get("matchId")
        winner = message.data.get("winner")  # "blue" ou "red"
        
        if not summoner_name:
            await self.send_error(message.connection_id, "Nome de invocador não informado")
            return
        
        if not match_id:
            await self.send_error(message.connection_id, MATCH_ID_REQUIRED_MESSAGE)
            return
        
        if winner not in ("blue", "red"):
            await self.send_error(message.connection_id, "Vencedor inválido (use 'blue' ou 'red')")
            return
        
        match = await self._run_with_match_completion_service(
            lambda service: service.complete_match(
                int(match_id),
                winner,
                reported_by=summoner_name,
                source="websocket.game_report",
            )
        )

        logger.info(f"[WS] {summoner_name} reportou vencedor '{winner}' para match {match_id}")

        await self.send_to_connection(
            message.connection_id,
            WebSocketMessageType.MATCH_UPDATED,
            {
                "matchId": match_id,
                "reportedBy": summoner_name,
                "reportedWinner": winner,
                "status": match.match.status,
            },
        )
    
    # === Métodos públicos para outros serviços ===
    
    async def notify_game_loading(
        self,
        match_id: int,
        blue_team: list[str],
        red_team: list[str],
    ) -> None:
        """
        Notifica que o jogo está carregando.
        
        Chamado pelo GameMonitoringService.
        """
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        await self.broadcast_to_match(
            match_id,
            WebSocketMessageType.MATCH_STARTED,  # Usamos MATCH_STARTED por ora
            {
                "matchId": match_id,
                "phase": "loading",
                "blueTeam": blue_team,
                "redTeam": red_team,
            },
        )
        
        logger.info(f"Jogo {match_id} está carregando")
    
    async def notify_game_started(
        self,
        match_id: int,
        game_id: int | None = None,
    ) -> None:
        """
        Notifica que o jogo iniciou (in-game).
        
        Chamado pelo GameMonitoringService.
        """
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        await self.broadcast_to_match(
            match_id,
            WebSocketMessageType.MATCH_STARTED,
            {
                "matchId": match_id,
                "gameId": game_id,
                "phase": "in_progress",
            },
        )
        
        logger.info(f"Jogo {match_id} iniciou")
    
    async def notify_game_ended(
        self,
        match_id: int,
        winner: str,  # "blue" ou "red"
        duration_seconds: int,
        game_id: int | None = None,
    ) -> None:
        """
        Notifica que o jogo terminou.
        
        Chamado pelo GameMonitoringService.
        """
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        await self.broadcast_to_match(
            match_id,
            WebSocketMessageType.MATCH_ENDED,
            {
                "matchId": match_id,
                "gameId": game_id,
                "winner": winner,
                "durationSeconds": duration_seconds,
                "phase": "ended",
            },
        )
        
        logger.info(f"Jogo {match_id} terminou - vencedor: {winner}")
    
    async def notify_lp_update(
        self,
        match_id: int,
        results: list[dict],  # [{summonerName, lpChange, newLp, newMmr}]
    ) -> None:
        """
        Notifica atualização de LP após partida.
        
        Chamado pelo LpCalculationService.
        """
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        await self.broadcast_to_match(
            match_id,
            WebSocketMessageType.MATCH_UPDATED,
            {
                "matchId": match_id,
                "type": "lp_update",
                "results": results,
            },
        )
        
        # Também envia individualmente para cada jogador
        for result in results:
            await self.send_to_summoner(
                result["summonerName"],
                WebSocketMessageType.MATCH_UPDATED,
                {
                    "matchId": match_id,
                    "type": "personal_lp_update",
                    "lpChange": result["lpChange"],
                    "newLp": result["newLp"],
                    "newMmr": result.get("newMmr"),
                },
            )
        
        logger.info(f"LP atualizado para {len(results)} jogadores em match {match_id}")
    
    async def notify_stats_update(
        self,
        match_id: int,
        stats: dict,  # Estatísticas parciais do jogo
    ) -> None:
        """
        Notifica atualização de estatísticas durante o jogo.
        
        Chamado periodicamente pelo GameMonitoringService.
        """
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        await self.broadcast_to_match(
            match_id,
            WebSocketMessageType.MATCH_UPDATED,
            {
                "matchId": match_id,
                "type": "stats_update",
                "stats": stats,
            },
        )
