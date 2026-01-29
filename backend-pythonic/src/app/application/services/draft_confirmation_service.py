"""
Draft Confirmation Service

Serviço para gerenciar confirmações do draft final.
"""

import logging
from dataclasses import dataclass
from typing import Any, Optional

from app.application.services.draft_persistence_service import DraftPersistenceService
from app.application.services.idempotency_service import (
    IdempotencyService,
    IdempotencyConflictError,
)
from app.application.services.match_service import MatchService
from app.domain.enums.match_status import MatchStatus
from app.domain.enums.player_state import PlayerState
from app.domain.exceptions import MatchNotFoundError
from app.infrastructure.cache.concurrency import event_bus
from app.infrastructure.database.session import AsyncSessionLocal

logger = logging.getLogger(__name__)

TOTAL_PLAYERS = 10


@dataclass
class ConfirmationStatus:
    """Status de confirmação do draft."""
    
    confirmations: list[str]
    confirmed_count: int
    total_players: int
    all_confirmed: bool
    confirmation_data: dict[str, Any]
    game_data: Optional[dict[str, Any]] = None


class DraftConfirmationService:
    """
    Serviço para gerenciar confirmações do draft final.
    
    Responsabilidades:
    - Registrar confirmações de jogadores
    - Verificar quando todos confirmaram
    - Transicionar para IN_PROGRESS quando completo
    - Broadcast de progresso em tempo real
    """
    
    def __init__(
        self,
        idempotency_service: IdempotencyService,
        match_service: MatchService,
    ):
        self._idempotency_service = idempotency_service
        self._match_service = match_service
    
    async def confirm(
        self,
        match_id: int,
        summoner_name: str,
    ) -> ConfirmationStatus:
        """
        Registra confirmação de um jogador.
        
        Args:
            match_id: ID da partida
            summoner_name: Nome do invocador
            
        Returns:
            Status atualizado de confirmação
            
        Raises:
            MatchNotFoundError: Partida não encontrada
        """
        # #region agent log
        try:
            import json, time as _time
            with open(r"d:\lol-fazenda-inhouse\.cursor\debug.log", "a", encoding="utf-8") as _f:
                _f.write(json.dumps({
                    "sessionId": "debug-session",
                    "runId": "pre-fix",
                    "hypothesisId": "H1",
                    "location": "draft_confirmation_service.confirm:77",
                    "message": "confirm called",
                    "data": {
                        "matchId": match_id,
                        "summonerName": summoner_name,
                    },
                    "timestamp": int(_time.time() * 1000),
                }) + "\n")
        except Exception:
            pass
        # #endregion agent log

        async with AsyncSessionLocal() as session:
            persistence_service = DraftPersistenceService(session)
            pick_ban_data = await persistence_service.get_pick_ban_data(match_id)
            
            if not pick_ban_data:
                raise MatchNotFoundError(match_id)
            
            # Inicializa estrutura de confirmações se não existir
            if "confirmations" not in pick_ban_data:
                pick_ban_data["confirmations"] = []
            
            # Adiciona confirmação se ainda não confirmou
            if summoner_name not in pick_ban_data["confirmations"]:
                pick_ban_data["confirmations"].append(summoner_name)
            
            # Atualiza contadores
            confirmed_count = len(pick_ban_data["confirmations"])
            pick_ban_data["confirmedCount"] = confirmed_count
            pick_ban_data["totalPlayers"] = TOTAL_PLAYERS
            pick_ban_data["allConfirmed"] = confirmed_count >= TOTAL_PLAYERS
            
            # Salva no banco
            await persistence_service._update_pick_ban_data(match_id, pick_ban_data)
        # #region agent log
        try:
            import json, time as _time
            with open(r"d:\lol-fazenda-inhouse\.cursor\debug.log", "a", encoding="utf-8") as _f:
                _f.write(json.dumps({
                    "sessionId": "debug-session",
                    "runId": "pre-fix",
                    "hypothesisId": "H1",
                    "location": "draft_confirmation_service.confirm:92",
                    "message": "confirm updated pick_ban_data",
                    "data": {
                        "matchId": match_id,
                        "summonerName": summoner_name,
                        "confirmedCount": confirmed_count,
                        "allConfirmed": pick_ban_data["allConfirmed"],
                    },
                    "timestamp": int(_time.time() * 1000),
                }) + "\n")
        except Exception:
            pass
        # #endregion agent log

        # Broadcast de progresso
        await self._broadcast_confirmation_update(match_id, pick_ban_data)
        
        # Se todos confirmaram, transiciona para IN_PROGRESS
        game_data = None
        if pick_ban_data["allConfirmed"]:
            game_data = await self._transition_to_in_progress(match_id, pick_ban_data)
        
        return self._build_status_with_game_data(pick_ban_data, game_data)
    
    async def get_status(self, match_id: int) -> ConfirmationStatus:
        """
        Retorna status atual de confirmação.
        
        Args:
            match_id: ID da partida
            
        Returns:
            Status de confirmação
            
        Raises:
            MatchNotFoundError: Partida não encontrada
        """
        async with AsyncSessionLocal() as session:
            persistence_service = DraftPersistenceService(session)
            pick_ban_data = await persistence_service.get_pick_ban_data(match_id)
            
            if not pick_ban_data:
                raise MatchNotFoundError(match_id)
            
            return self._build_status_with_game_data(pick_ban_data, None)
    
    async def _transition_to_in_progress(
        self,
        match_id: int,
        pick_ban_data: dict[str, Any],
    ) -> dict[str, Any]:
        """
        Transiciona partida para IN_PROGRESS quando todos confirmaram.
        
        Args:
            match_id: ID da partida
            pick_ban_data: Dados do draft
            
        Returns:
            gameData completo
        """
        try:
            # Atualiza status da partida
            match = await self._match_service.get_by_id(match_id)
            # #region agent log
            try:
                import json, time as _time
                with open(r"d:\lol-fazenda-inhouse\.cursor\debug.log", "a", encoding="utf-8") as _f:
                    _f.write(json.dumps({
                        "sessionId": "debug-session",
                        "runId": "pre-fix",
                        "hypothesisId": "H2",
                        "location": "draft_confirmation_service._transition_to_in_progress:150",
                        "message": "before start_game",
                        "data": {
                            "matchId": match_id,
                            "currentStatus": getattr(match, "status", None),
                        },
                        "timestamp": int(_time.time() * 1000),
                    }) + "\n")
            except Exception:
                pass
            # #endregion agent log

            if match.status == MatchStatus.DRAFT:
                await self._match_service.start_game(match_id)
            
            # Atualiza fase no pick_ban_data
            async with AsyncSessionLocal() as session:
                persistence_service = DraftPersistenceService(session)
                pick_ban_data["phase"] = "in_game"
                pick_ban_data["status"] = "in_game"
                await persistence_service._update_pick_ban_data(match_id, pick_ban_data)
            
            # Monta gameData completo
            game_data = await self._build_game_data(match_id, pick_ban_data)
            
            # Broadcast de confirmação completa
            await self._broadcast_confirmed(match_id, pick_ban_data, game_data)
            
            logger.info(
                f"[DraftConfirmation] Partida {match_id} transicionou para IN_PROGRESS "
                f"após confirmação de todos os jogadores"
            )

            # #region agent log
            try:
                import json, time as _time
                with open(r"d:\lol-fazenda-inhouse\.cursor\debug.log", "a", encoding="utf-8") as _f:
                    _f.write(json.dumps({
                        "sessionId": "debug-session",
                        "runId": "pre-fix",
                        "hypothesisId": "H2",
                        "location": "draft_confirmation_service._transition_to_in_progress:167",
                        "message": "after start_game and broadcast",
                        "data": {
                            "matchId": match_id,
                        },
                        "timestamp": int(_time.time() * 1000),
                    }) + "\n")
            except Exception:
                pass
            # #endregion agent log
            
            return game_data
        except Exception as e:
            logger.error(
                f"[DraftConfirmation] Erro ao transicionar para IN_PROGRESS: {e}",
                exc_info=True,
            )
            raise
    
    async def _build_game_data(
        self,
        match_id: int,
        pick_ban_data: dict[str, Any],
    ) -> dict[str, Any]:
        """
        Monta gameData completo com dados do draft.
        
        Args:
            match_id: ID da partida
            pick_ban_data: Dados do draft
            
        Returns:
            gameData completo
        """
        async with AsyncSessionLocal() as session:
            persistence_service = DraftPersistenceService(session)
            draft_results = await persistence_service.build_draft_results(match_id)
        
        return {
            "matchId": match_id,
            "draftResults": draft_results,
            "confirmationData": {
                "confirmations": pick_ban_data.get("confirmations", []),
                "confirmedCount": pick_ban_data.get("confirmedCount", 0),
                "totalPlayers": pick_ban_data.get("totalPlayers", TOTAL_PLAYERS),
                "allConfirmed": pick_ban_data.get("allConfirmed", False),
            },
            "session": pick_ban_data,
        }
    
    def _build_status_with_game_data(
        self,
        pick_ban_data: dict[str, Any],
        game_data: Optional[dict[str, Any]] = None,
    ) -> ConfirmationStatus:
        """
        Constrói ConfirmationStatus incluindo gameData quando disponível.
        
        Args:
            pick_ban_data: Dados do draft
            game_data: Dados do jogo (opcional)
            
        Returns:
            Status de confirmação
        """
        confirmations = pick_ban_data.get("confirmations", [])
        confirmed_count = len(confirmations)
        all_confirmed = confirmed_count >= TOTAL_PLAYERS
        
        confirmation_data = {
            "confirmations": confirmations,
            "confirmedCount": confirmed_count,
            "totalPlayers": TOTAL_PLAYERS,
            "allConfirmed": all_confirmed,
        }
        
        return ConfirmationStatus(
            confirmations=confirmations,
            confirmed_count=confirmed_count,
            total_players=TOTAL_PLAYERS,
            all_confirmed=all_confirmed,
            confirmation_data=confirmation_data,
            game_data=game_data,
        )
    
    
    async def _broadcast_confirmation_update(
        self,
        match_id: int,
        pick_ban_data: dict[str, Any],
    ) -> None:
        """
        Broadcast de atualização de confirmação via WebSocket.
        
        Args:
            match_id: ID da partida
            pick_ban_data: Dados do draft
        """
        confirmations = pick_ban_data.get("confirmations", [])
        confirmed_count = len(confirmations)
        
        await event_bus.publish("draft.confirmation_update", {
            "match_id": match_id,
            "confirmations": confirmations,
            "confirmedCount": confirmed_count,
            "totalPlayers": TOTAL_PLAYERS,
            "allConfirmed": confirmed_count >= TOTAL_PLAYERS,
        })
    
    async def _broadcast_confirmed(
        self,
        match_id: int,
        pick_ban_data: dict[str, Any],
        game_data: dict[str, Any],
    ) -> None:
        """
        Broadcast de confirmação completa via WebSocket.
        
        Args:
            match_id: ID da partida
            pick_ban_data: Dados do draft
            game_data: Dados completos do jogo
        """
        await event_bus.publish("draft.confirmed", {
            "match_id": match_id,
            "gameData": game_data,
            "confirmationData": {
                "confirmations": pick_ban_data.get("confirmations", []),
                "confirmedCount": pick_ban_data.get("confirmedCount", 0),
                "totalPlayers": TOTAL_PLAYERS,
                "allConfirmed": True,
            },
            "session": pick_ban_data,
        })
        
        # Também publica evento de match started
        await event_bus.publish("match.started", {
            "match_id": match_id,
            "gameData": game_data,
        })
