"""
Draft Handler - Handler para eventos de draft.

Processa ações relacionadas ao pick/ban de campeões.
"""

from __future__ import annotations

import logging
from typing import Any, TYPE_CHECKING

from app.application.services.draft_service import get_draft_service
from app.infrastructure.external.champion_service import get_champion_service
from app.interfaces.websocket.handlers.base import BaseHandler, IncomingMessage

if TYPE_CHECKING:
    from app.interfaces.websocket.connection_manager import ConnectionManager

logger = logging.getLogger(__name__)
MATCH_ID_REQUIRED_MESSAGE = "ID da partida não informado"


class DraftHandler(BaseHandler):
    """
    Handler para eventos de draft.
    
    Ações suportadas:
    - draft.pick: Escolher campeão
    - draft.ban: Banir campeão
    - draft.status: Consultar status do draft
    - draft.subscribe: Inscrever-se para atualizações
    """
    
    def __init__(
        self,
        connection_manager: ConnectionManager,
        draft_service: Any = None,  # DraftService
        champion_service: Any = None,  # ChampionService
    ):
        super().__init__(connection_manager)
        self._draft_service = draft_service
        self._champion_service = champion_service

    def _get_draft_service(self):
        return self._draft_service or get_draft_service()

    def _get_champion_service(self):
        return self._champion_service or get_champion_service()
    
    @property
    def domain(self) -> str:
        return "draft"
    
    async def handle(self, message: IncomingMessage) -> None:
        """Processa mensagem de draft."""
        action = message.action.removeprefix("draft.")
        
        match action:
            case "pick":
                await self._handle_pick(message)
            case "ban":
                await self._handle_ban(message)
            case "status":
                await self._handle_status(message)
            case "subscribe":
                await self._handle_subscribe(message)
            case "unsubscribe":
                await self._handle_unsubscribe(message)
            case _:
                await self.send_error(
                    message.connection_id,
                    f"Ação de draft desconhecida: {action}",
                )
    
    async def _handle_pick(self, message: IncomingMessage) -> None:
        """Processa pick de campeão."""
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        summoner_name = message.summoner_name
        match_id = message.data.get("matchId")
        champion_id = message.data.get("championId")
        
        if not summoner_name:
            await self.send_error(message.connection_id, "Nome de invocador não informado")
            return
        
        if not match_id:
            await self.send_error(message.connection_id, MATCH_ID_REQUIRED_MESSAGE)
            return
        
        if not champion_id:
            await self.send_error(message.connection_id, "ID do campeão não informado")
            return
        
        draft_service = self._get_draft_service()
        champion_service = self._get_champion_service()
        champion = await champion_service.get_by_id(int(champion_id))
        champion_name = champion.name if champion else f"Champion_{champion_id}"

        await draft_service.process_pick(
            int(match_id),
            summoner_name,
            int(champion_id),
            champion_name,
        )

        logger.info(f"[WS] {summoner_name} picou campeão {champion_id} em match {match_id}")
        
        # Confirma para o cliente
        await self.send_to_connection(
            message.connection_id,
            WebSocketMessageType.DRAFT_PICK,
            {
                "summonerName": summoner_name,
                "matchId": match_id,
                "championId": champion_id,
                "championName": champion_name,
            },
        )
        
        # Broadcast para todos na partida
        await self.broadcast_to_match(
            match_id,
            WebSocketMessageType.DRAFT_PICK,
            {
                "summonerName": summoner_name,
                "matchId": match_id,
                "championId": champion_id,
                "championName": champion_name,
            },
        )
    
    async def _handle_ban(self, message: IncomingMessage) -> None:
        """Processa ban de campeão."""
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        summoner_name = message.summoner_name
        match_id = message.data.get("matchId")
        champion_id = message.data.get("championId")
        
        if not summoner_name:
            await self.send_error(message.connection_id, "Nome de invocador não informado")
            return
        
        if not match_id:
            await self.send_error(message.connection_id, MATCH_ID_REQUIRED_MESSAGE)
            return
        
        if not champion_id:
            await self.send_error(message.connection_id, "ID do campeão não informado")
            return
        
        draft_service = self._get_draft_service()
        champion_service = self._get_champion_service()
        champion = await champion_service.get_by_id(int(champion_id))
        champion_name = champion.name if champion else f"Champion_{champion_id}"

        await draft_service.process_ban(
            int(match_id),
            summoner_name,
            int(champion_id),
            champion_name,
        )

        logger.info(f"[WS] {summoner_name} baniu campeão {champion_id} em match {match_id}")
        
        # Confirma para o cliente
        await self.send_to_connection(
            message.connection_id,
            WebSocketMessageType.DRAFT_BAN,
            {
                "summonerName": summoner_name,
                "matchId": match_id,
                "championId": champion_id,
                "championName": champion_name,
            },
        )
        
        # Broadcast para todos na partida
        await self.broadcast_to_match(
            match_id,
            WebSocketMessageType.DRAFT_BAN,
            {
                "summonerName": summoner_name,
                "matchId": match_id,
                "championId": champion_id,
                "championName": champion_name,
            },
        )
    
    async def _handle_status(self, message: IncomingMessage) -> None:
        """Retorna status do draft."""
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        match_id = message.data.get("matchId")
        
        if not match_id:
            await self.send_error(message.connection_id, MATCH_ID_REQUIRED_MESSAGE)
            return
        
        draft_service = self._get_draft_service()
        state = await draft_service.get_draft_state(int(match_id))
        if not state:
            await self.send_error(message.connection_id, "Draft não encontrado")
            return

        current_player = None
        if state.current_team.value == "blue":
            team_players = state.blue_picks
        else:
            team_players = state.red_picks
        if team_players:
            current_player = next(
                (p.get("summoner_name") for p in team_players if not p.get("has_picked")),
                None,
            )

        await self.send_to_connection(
            message.connection_id,
            WebSocketMessageType.DRAFT_TURN,
            {
                "matchId": match_id,
                "currentAction": state.current_action_index,
                "currentPlayer": current_player,
                "actionType": state.current_action_type.value,
                "timerSeconds": state.timer_seconds,
                "bans": {"blue": state.blue_bans, "red": state.red_bans},
                "picks": {"blue": state.blue_picks, "red": state.red_picks},
            },
        )
    
    async def _handle_subscribe(self, message: IncomingMessage) -> None:
        """Inscreve conexão para atualizações de draft."""
        match_id = message.data.get("matchId")
        
        if not match_id:
            await self.send_error(message.connection_id, MATCH_ID_REQUIRED_MESSAGE)
            return
        
        await self._manager.join_match(message.connection_id, match_id)
        logger.debug(f"Conexão {message.connection_id} inscrita em draft de match:{match_id}")
    
    async def _handle_unsubscribe(self, message: IncomingMessage) -> None:
        """Cancela inscrição de atualizações de draft."""
        match_id = message.data.get("matchId")
        
        if not match_id:
            await self.send_error(message.connection_id, MATCH_ID_REQUIRED_MESSAGE)
            return
        
        await self._manager.leave_match(message.connection_id, match_id)
    
    # === Métodos públicos para outros serviços ===
    
    async def notify_draft_started(
        self,
        match_id: int,
        blue_team: list[dict],  # [{summonerName, slot}]
        red_team: list[dict],
        first_player: str,
        timer_seconds: int = 30,
    ) -> None:
        """
        Notifica que o draft começou.
        
        Chamado pelo DraftService.
        """
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        await self.broadcast_to_match(
            match_id,
            WebSocketMessageType.DRAFT_STARTED,
            {
                "matchId": match_id,
                "blueTeam": blue_team,
                "redTeam": red_team,
                "firstPlayer": first_player,
                "timerSeconds": timer_seconds,
            },
        )
        
        logger.info(f"Draft iniciado para partida {match_id}")
    
    async def notify_draft_turn(
        self,
        match_id: int,
        summoner_name: str,
        action_type: str,  # "ban" ou "pick"
        action_index: int,
        timer_seconds: int = 30,
    ) -> None:
        """
        Notifica vez de um jogador no draft.
        
        Chamado pelo DraftService quando muda de turno.
        """
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        await self.broadcast_to_match(
            match_id,
            WebSocketMessageType.DRAFT_TURN,
            {
                "matchId": match_id,
                "summonerName": summoner_name,
                "actionType": action_type,
                "actionIndex": action_index,
                "timerSeconds": timer_seconds,
            },
        )
    
    async def notify_draft_timer(
        self,
        match_id: int,
        remaining_seconds: int,
    ) -> None:
        """
        Notifica atualização do timer do draft.
        
        Chamado periodicamente pelo DraftService.
        """
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        await self.broadcast_to_match(
            match_id,
            WebSocketMessageType.DRAFT_TIMER,
            {
                "matchId": match_id,
                "remainingSeconds": remaining_seconds,
            },
        )
    
    async def notify_draft_action(
        self,
        match_id: int,
        summoner_name: str,
        action_type: str,  # "ban" ou "pick"
        champion_id: int,
        champion_name: str,
        team: str,  # "blue" ou "red"
    ) -> None:
        """
        Notifica ação realizada no draft (ban ou pick).
        
        Chamado pelo DraftService após cada ação.
        """
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        msg_type = (
            WebSocketMessageType.DRAFT_BAN
            if action_type == "ban"
            else WebSocketMessageType.DRAFT_PICK
        )
        
        await self.broadcast_to_match(
            match_id,
            msg_type,
            {
                "matchId": match_id,
                "summonerName": summoner_name,
                "championId": champion_id,
                "championName": champion_name,
                "team": team,
            },
        )
    
    async def notify_draft_complete(
        self,
        match_id: int,
        blue_picks: list[dict],  # [{summonerName, championId, championName}]
        red_picks: list[dict],
        blue_bans: list[int],
        red_bans: list[int],
    ) -> None:
        """
        Notifica que o draft foi completado.
        
        Chamado pelo DraftService quando todas as ações terminam.
        """
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        await self.broadcast_to_match(
            match_id,
            WebSocketMessageType.DRAFT_COMPLETE,
            {
                "matchId": match_id,
                "bluePicks": blue_picks,
                "redPicks": red_picks,
                "blueBans": blue_bans,
                "redBans": red_bans,
            },
        )
        
        logger.info(f"Draft completado para partida {match_id}")
