"""
Match Handler - Handler para eventos de partida.

Processa ações relacionadas a partidas e aceitação.
"""

from __future__ import annotations

import logging
from typing import Any, TYPE_CHECKING, Callable, Awaitable, TypeVar

from app.application.services.match_acceptance_service import get_match_acceptance_service
from app.application.services.match_service import MatchService
from app.application.services.match_vote_service import get_match_vote_service
from app.infrastructure.database.session import AsyncSessionLocal
from app.infrastructure.repositories.match_repository_impl import SQLAlchemyMatchRepository
from app.infrastructure.repositories.player_repository_impl import SQLAlchemyPlayerRepository

from app.interfaces.websocket.handlers.base import BaseHandler, IncomingMessage

if TYPE_CHECKING:
    from app.interfaces.websocket.connection_manager import ConnectionManager

T = TypeVar("T")

logger = logging.getLogger(__name__)
MATCH_ID_REQUIRED_MESSAGE = "ID da partida não informado"


class MatchHandler(BaseHandler):
    """
    Handler para eventos de partida.
    
    Ações suportadas:
    - match.accept: Aceitar partida
    - match.decline: Recusar partida
    - match.status: Consultar status da partida
    - match.subscribe: Inscrever-se para atualizações
    - match.vote: Votar para vincular gameId
    """
    
    def __init__(
        self,
        connection_manager: ConnectionManager,
        acceptance_service: Any = None,  # MatchAcceptanceService
        vote_service: Any = None,  # MatchVoteService
    ):
        super().__init__(connection_manager)
        self._acceptance_service = acceptance_service
        self._vote_service = vote_service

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

    def _get_acceptance_service(self):
        return self._acceptance_service or get_match_acceptance_service()

    def _get_vote_service(self):
        return self._vote_service or get_match_vote_service()
    
    @property
    def domain(self) -> str:
        return "match"
    
    async def handle(self, message: IncomingMessage) -> None:
        """Processa mensagem de partida."""
        action = message.action.removeprefix("match.")
        
        match action:
            case "accept":
                await self._handle_accept(message)
            case "decline":
                await self._handle_decline(message)
            case "status":
                await self._handle_status(message)
            case "subscribe":
                await self._handle_subscribe(message)
            case "unsubscribe":
                await self._handle_unsubscribe(message)
            case "vote":
                await self._handle_vote(message)
            case _:
                await self.send_error(
                    message.connection_id,
                    f"Ação de partida desconhecida: {action}",
                )
    
    async def _handle_accept(self, message: IncomingMessage) -> None:
        """Processa aceitação de partida."""
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        summoner_name = message.summoner_name
        match_id = message.data.get("matchId")
        
        if not summoner_name:
            await self.send_error(message.connection_id, "Nome de invocador não informado")
            return
        
        if not match_id:
            await self.send_error(message.connection_id, MATCH_ID_REQUIRED_MESSAGE)
            return
        
        match_id_int = int(match_id)
        acceptance_service = self._get_acceptance_service()
        result = await acceptance_service.accept(match_id_int, summoner_name)
        logger.info(f"[WS] {summoner_name} aceitou partida {match_id}")
        
        # Confirma para o cliente
        await self.send_to_connection(
            message.connection_id,
            WebSocketMessageType.PLAYER_ACCEPTED,
            {
                "summonerName": summoner_name,
                "matchId": match_id,
                "acceptedCount": result.accepted_count,
                "totalPlayers": result.total_count,
            },
        )
        
        # Notifica outros participantes
        await self.broadcast_to_match(
            match_id,
            WebSocketMessageType.PLAYER_ACCEPTED,
            {
                "summonerName": summoner_name,
                "matchId": match_id,
                "acceptedCount": result.accepted_count,
                "totalPlayers": result.total_count,
                "pendingPlayers": result.pending_players,
                "allAccepted": result.all_accepted,
            },
        )
    
    async def _handle_decline(self, message: IncomingMessage) -> None:
        """Processa recusa de partida."""
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        summoner_name = message.summoner_name
        match_id = message.data.get("matchId")
        
        if not summoner_name:
            await self.send_error(message.connection_id, "Nome de invocador não informado")
            return
        
        if not match_id:
            await self.send_error(message.connection_id, MATCH_ID_REQUIRED_MESSAGE)
            return
        
        match_id_int = int(match_id)
        acceptance_service = self._get_acceptance_service()
        result = await acceptance_service.decline(match_id_int, summoner_name)
        declined_count = result.total_count - result.accepted_count - len(result.pending_players)
        logger.info(f"[WS] {summoner_name} recusou partida {match_id}")
        
        # Confirma para o cliente
        await self.send_to_connection(
            message.connection_id,
            WebSocketMessageType.PLAYER_DECLINED,
            {
                "summonerName": summoner_name,
                "matchId": match_id,
                "declinedCount": declined_count,
                "totalPlayers": result.total_count,
            },
        )
        
        # Notifica outros participantes (partida cancelada)
        await self.broadcast_to_match(
            match_id,
            WebSocketMessageType.MATCH_CANCELLED,
            {
                "matchId": match_id,
                "reason": "player_declined",
                "declinedBy": summoner_name,
            },
        )
    
    async def _handle_status(self, message: IncomingMessage) -> None:
        """Retorna status da partida."""
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        match_id = message.data.get("matchId")
        
        if not match_id:
            await self.send_error(message.connection_id, MATCH_ID_REQUIRED_MESSAGE)
            return
        
        match_id_int = int(match_id)
        match = await self._run_with_match_service(
            lambda service: service.get_by_id(match_id_int)
        )
        if hasattr(match, "model_dump"):
            payload = match.model_dump(mode="json")
        else:
            payload = match.dict()

        await self.send_to_connection(
            message.connection_id,
            WebSocketMessageType.MATCH_UPDATED,
            payload,
        )
    
    async def _handle_subscribe(self, message: IncomingMessage) -> None:
        """Inscreve conexão para atualizações de partida."""
        match_id = message.data.get("matchId")
        
        if not match_id:
            await self.send_error(message.connection_id, MATCH_ID_REQUIRED_MESSAGE)
            return
        
        await self._manager.join_match(message.connection_id, match_id)
        logger.debug(f"Conexão {message.connection_id} inscrita em match:{match_id}")
    
    async def _handle_unsubscribe(self, message: IncomingMessage) -> None:
        """Cancela inscrição de atualizações de partida."""
        match_id = message.data.get("matchId")
        
        if not match_id:
            await self.send_error(message.connection_id, MATCH_ID_REQUIRED_MESSAGE)
            return
        
        await self._manager.leave_match(message.connection_id, match_id)
        logger.debug(f"Conexão {message.connection_id} removida de match:{match_id}")
    
    async def _handle_vote(self, message: IncomingMessage) -> None:
        """Processa voto para vincular gameId."""
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        summoner_name = message.summoner_name
        match_id = message.data.get("matchId")
        game_id = message.data.get("gameId")

        if not summoner_name or match_id is None or game_id is None:
            await self.send_error(
                message.connection_id,
                "Dados incompletos: summonerName, matchId e gameId são obrigatórios",
            )
            return

        match_id_int = int(match_id)
        game_id_int = int(game_id)

        vote_service = self._get_vote_service()
        result = await vote_service.vote(match_id_int, summoner_name, game_id_int)
        threshold = getattr(vote_service, "_threshold", 0.6)
        required_votes = max(1, int((result.total_players * threshold) + 0.9999))

        logger.info(f"[WS] {summoner_name} votou gameId {game_id} para match {match_id}")
        
        # Confirma voto
        await self.send_to_connection(
            message.connection_id,
            WebSocketMessageType.VOTE_CAST,
            {
                "summonerName": summoner_name,
                "matchId": match_id,
                "gameId": game_id,
                "voteCount": result.current_votes,
                "totalPlayers": result.total_players,
                "hasConsensus": result.has_consensus,
                "winningGameId": result.winning_game_id,
            },
        )
        
        # Broadcast atualização de votos
        await self.broadcast_to_match(
            match_id_int,
            WebSocketMessageType.VOTE_CAST,
            {
                "matchId": match_id,
                "gameId": game_id_int,
                "votedBy": summoner_name,
                "voteCount": result.current_votes,
                "requiredVotes": required_votes,
                "totalPlayers": result.total_players,
                "hasConsensus": result.has_consensus,
                "winningGameId": result.winning_game_id,
            },
        )
    
    # === Métodos públicos para outros serviços ===
    
    async def notify_acceptance_required(
        self,
        match_id: int,
        player_names: list[str],
        timeout_seconds: int = 30,
    ) -> None:
        """
        Notifica jogadores que precisam aceitar a partida.
        
        Chamado pelo MatchmakingService quando forma uma partida.
        """
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        for name in player_names:
            await self.send_to_summoner(
                name,
                WebSocketMessageType.ACCEPT_REQUIRED,
                {
                    "matchId": match_id,
                    "timeoutSeconds": timeout_seconds,
                    "players": player_names,
                },
            )
        
        logger.info(f"Aceitação requerida notificada para {len(player_names)} jogadores")
    
    async def notify_all_accepted(
        self,
        match_id: int,
        player_names: list[str],
    ) -> None:
        """
        Notifica que todos aceitaram e partida vai começar.
        
        Chamado pelo MatchAcceptanceService.
        """
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        await self.broadcast_to_match(
            match_id,
            WebSocketMessageType.ALL_ACCEPTED,
            {
                "matchId": match_id,
                "players": player_names,
            },
        )
        
        logger.info(f"Todos aceitaram partida {match_id}")
    
    async def notify_acceptance_timeout(
        self,
        match_id: int,
        missing_players: list[str],
    ) -> None:
        """
        Notifica que tempo de aceitação expirou.
        
        Chamado pelo MatchAcceptanceService.
        """
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        await self.broadcast_to_match(
            match_id,
            WebSocketMessageType.ACCEPTANCE_TIMEOUT,
            {
                "matchId": match_id,
                "missingPlayers": missing_players,
            },
        )
        
        logger.info(f"Timeout de aceitação para partida {match_id}")
    
    async def notify_vote_result(
        self,
        match_id: int,
        game_id: int,
        confirmed: bool,
    ) -> None:
        """
        Notifica resultado da votação de gameId.
        
        Chamado pelo MatchVoteService.
        """
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        await self.broadcast_to_match(
            match_id,
            WebSocketMessageType.VOTE_RESULT,
            {
                "matchId": match_id,
                "gameId": game_id,
                "confirmed": confirmed,
            },
        )
        
        logger.info(f"Resultado de votação: match {match_id} -> game {game_id} (confirmed={confirmed})")
    
    async def notify_match_started(
        self,
        match_id: int,
        blue_team: list[str],
        red_team: list[str],
    ) -> None:
        """
        Notifica que a partida (jogo) começou.
        
        Chamado pelo GameMonitoringService.
        """
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        await self.broadcast_to_match(
            match_id,
            WebSocketMessageType.MATCH_STARTED,
            {
                "matchId": match_id,
                "blueTeam": blue_team,
                "redTeam": red_team,
            },
        )
        
        logger.info(f"Partida {match_id} iniciada")
    
    async def notify_match_ended(
        self,
        match_id: int,
        winner: str,  # "blue" ou "red"
        duration_seconds: int,
    ) -> None:
        """
        Notifica que a partida terminou.
        
        Chamado pelo GameMonitoringService.
        """
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        await self.broadcast_to_match(
            match_id,
            WebSocketMessageType.MATCH_ENDED,
            {
                "matchId": match_id,
                "winner": winner,
                "durationSeconds": duration_seconds,
            },
        )
        
        logger.info(f"Partida {match_id} finalizada - vencedor: {winner}")
