"""
Draft Confirmation Service

Servico para gerenciar confirmacoes do draft final.
"""

import json
import logging
import time
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Optional

from app.application.services.active_match_payload_builder import (
    build_active_match_payload,
    build_game_started_event_payload,
    build_recipients_from_pick_ban_data,
)
from app.application.services.draft_persistence_service import DraftPersistenceService
from app.application.services.game_monitoring_service import (
    GameMonitoringService,
    get_game_monitoring_service,
)
from app.application.services.idempotency_service import IdempotencyService
from app.application.services.match_service import MatchService
from app.domain.enums.match_status import MatchStatus
from app.domain.exceptions import MatchNotFoundError
from app.domain.schemas.match_schema import MatchResponse
from app.infrastructure.cache.concurrency import event_bus
from app.infrastructure.database.session import AsyncSessionLocal

logger = logging.getLogger(__name__)

TOTAL_PLAYERS = 10


@dataclass
class ConfirmationStatus:
    """Status de confirmacao do draft."""

    confirmations: list[str]
    confirmed_count: int
    total_players: int
    all_confirmed: bool
    confirmation_data: dict[str, Any]
    game_data: Optional[dict[str, Any]] = None


class DraftConfirmationService:
    """
    Gerencia confirmacoes do draft final.

    Responsabilidades:
    - Registrar confirmacoes dos jogadores
    - Atualizar o progresso para frontend/Electron
    - Transicionar a partida para IN_PROGRESS
    - Publicar game.started com payload compativel com Angular/Electron
    """

    def __init__(
        self,
        idempotency_service: IdempotencyService,
        match_service: MatchService,
        monitoring_service: Optional[GameMonitoringService] = None,
    ):
        self._idempotency_service = idempotency_service
        self._match_service = match_service
        self._monitoring_service = monitoring_service or get_game_monitoring_service()

    async def confirm(
        self,
        match_id: int,
        summoner_name: str,
    ) -> ConfirmationStatus:
        """
        Registra confirmacao de um jogador.

        Raises:
            MatchNotFoundError: Partida nao encontrada
        """
        self._write_debug_log(
            "H1",
            "draft_confirmation_service.confirm",
            "confirm called",
            {
                "matchId": match_id,
                "summonerName": summoner_name,
            },
        )

        async with AsyncSessionLocal() as session:
            persistence_service = DraftPersistenceService(session)
            pick_ban_data = await persistence_service.get_pick_ban_data(match_id)

            if not pick_ban_data:
                raise MatchNotFoundError(match_id)

            if "confirmations" not in pick_ban_data:
                pick_ban_data["confirmations"] = []

            if summoner_name not in pick_ban_data["confirmations"]:
                pick_ban_data["confirmations"].append(summoner_name)

            confirmed_count = len(pick_ban_data["confirmations"])
            pick_ban_data["confirmedCount"] = confirmed_count
            pick_ban_data["totalPlayers"] = TOTAL_PLAYERS
            pick_ban_data["allConfirmed"] = confirmed_count >= TOTAL_PLAYERS

            await persistence_service._update_pick_ban_data(match_id, pick_ban_data)

        self._write_debug_log(
            "H1",
            "draft_confirmation_service.confirm",
            "confirm updated pick_ban_data",
            {
                "matchId": match_id,
                "summonerName": summoner_name,
                "confirmedCount": confirmed_count,
                "allConfirmed": pick_ban_data["allConfirmed"],
            },
        )

        await self._broadcast_confirmation_update(match_id, pick_ban_data)

        game_data = None
        if pick_ban_data["allConfirmed"]:
            game_data = await self._transition_to_in_progress(match_id, pick_ban_data)

        return self._build_status_with_game_data(pick_ban_data, game_data)

    async def get_status(self, match_id: int) -> ConfirmationStatus:
        """Retorna o status atual de confirmacao."""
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
        """Transiciona a partida para IN_PROGRESS quando todos confirmaram."""
        try:
            match = await self._match_service.get_by_id(match_id)
            updated_match = match

            self._write_debug_log(
                "H2",
                "draft_confirmation_service._transition_to_in_progress",
                "before start_game",
                {
                    "matchId": match_id,
                    "currentStatus": getattr(match, "status", None),
                },
            )

            if match.status == MatchStatus.DRAFT:
                updated_match = await self._match_service.start_game(match_id)

            async with AsyncSessionLocal() as session:
                persistence_service = DraftPersistenceService(session)
                pick_ban_data["phase"] = "in_game"
                pick_ban_data["status"] = "in_game"
                await persistence_service._update_pick_ban_data(match_id, pick_ban_data)

            updated_match = await self._match_service.get_by_id(match_id)
            await self._start_monitoring(updated_match)

            game_data = await self._build_game_data(updated_match, pick_ban_data)
            await self._broadcast_confirmed(updated_match, pick_ban_data, game_data)

            logger.info(
                "[DraftConfirmation] Partida %s transicionou para IN_PROGRESS "
                "apos confirmacao de todos os jogadores",
                match_id,
            )

            self._write_debug_log(
                "H2",
                "draft_confirmation_service._transition_to_in_progress",
                "after start_game and broadcast",
                {"matchId": match_id},
            )

            return game_data
        except Exception as exc:
            logger.error(
                "[DraftConfirmation] Erro ao transicionar para IN_PROGRESS: %s",
                exc,
                exc_info=True,
            )
            raise

    async def _build_game_data(
        self,
        match: MatchResponse,
        pick_ban_data: dict[str, Any],
    ) -> dict[str, Any]:
        """Monta gameData completo com contrato compativel com o frontend."""
        async with AsyncSessionLocal() as session:
            persistence_service = DraftPersistenceService(session)
            draft_results = await persistence_service.build_draft_results(match.id)

        confirmation_data = {
            "confirmations": pick_ban_data.get("confirmations", []),
            "confirmedCount": pick_ban_data.get("confirmedCount", 0),
            "totalPlayers": pick_ban_data.get("totalPlayers", TOTAL_PLAYERS),
            "allConfirmed": pick_ban_data.get("allConfirmed", False),
        }
        session_data = deepcopy(pick_ban_data)

        game_data = build_active_match_payload(match)
        game_data["draftResults"] = draft_results
        game_data["confirmationData"] = confirmation_data
        game_data["session"] = session_data
        game_data["pickBanData"] = {
            **deepcopy(game_data.get("pickBanData") or {}),
            "draftResults": draft_results,
            "confirmationData": confirmation_data,
            "session": session_data,
        }

        return game_data

    def _build_status_with_game_data(
        self,
        pick_ban_data: dict[str, Any],
        game_data: Optional[dict[str, Any]] = None,
    ) -> ConfirmationStatus:
        """Constroi o status consolidado de confirmacao."""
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
        """Publica progresso da confirmacao para todos os jogadores da partida."""
        confirmations = pick_ban_data.get("confirmations", [])
        confirmed_count = len(confirmations)
        recipients = build_recipients_from_pick_ban_data(pick_ban_data)

        await event_bus.publish(
            "draft.confirmation_update",
            {
                "match_id": match_id,
                "matchId": match_id,
                "confirmations": confirmations,
                "confirmedCount": confirmed_count,
                "totalPlayers": TOTAL_PLAYERS,
                "allConfirmed": confirmed_count >= TOTAL_PLAYERS,
                "recipients": recipients,
            },
        )

    async def _broadcast_confirmed(
        self,
        match: MatchResponse,
        pick_ban_data: dict[str, Any],
        game_data: dict[str, Any],
    ) -> None:
        """Publica a confirmacao completa e o evento game.started."""
        match_id = match.id
        recipients = (
            game_data.get("recipients")
            or build_recipients_from_pick_ban_data(pick_ban_data)
        )
        game_started_payload = build_game_started_event_payload(match)
        game_started_payload["gameData"] = game_data
        game_started_payload["status"] = game_data.get(
            "status",
            game_started_payload.get("status"),
        )
        game_started_payload["recipients"] = recipients

        await event_bus.publish(
            "draft.confirmed",
            {
                "match_id": match_id,
                "matchId": match_id,
                "gameData": game_data,
                "confirmationData": {
                    "confirmations": pick_ban_data.get("confirmations", []),
                    "confirmedCount": pick_ban_data.get("confirmedCount", 0),
                    "totalPlayers": TOTAL_PLAYERS,
                    "allConfirmed": True,
                },
                "session": pick_ban_data,
                "recipients": recipients,
            },
        )

        await event_bus.publish(
            "match.started",
            {
                "match_id": match_id,
                "matchId": match_id,
                "gameData": game_data,
                "status": game_started_payload["status"],
                "recipients": recipients,
            },
        )

        await event_bus.publish("game.started", game_started_payload)

    async def _start_monitoring(self, match: MatchResponse) -> None:
        """Inicia monitoramento local sem bloquear a transicao principal."""
        lcu_game_id = None
        if match.riot_game_id:
            try:
                lcu_game_id = int(str(match.riot_game_id))
            except ValueError:
                lcu_game_id = None

        try:
            await self._monitoring_service.start_monitoring(
                match.id,
                lcu_game_id=lcu_game_id,
            )
        except Exception:
            logger.warning(
                "[DraftConfirmation] Falha ao iniciar monitoramento da partida %s",
                match.id,
                exc_info=True,
            )

    def _write_debug_log(
        self,
        hypothesis_id: str,
        location: str,
        message: str,
        data: dict[str, Any],
    ) -> None:
        """Mantem a instrumentacao atual sem afetar o fluxo principal."""
        try:
            with open(
                r"d:\lol-fazenda-inhouse\.cursor\debug.log",
                "a",
                encoding="utf-8",
            ) as debug_file:
                debug_file.write(
                    json.dumps(
                        {
                            "sessionId": "debug-session",
                            "runId": "pre-fix",
                            "hypothesisId": hypothesis_id,
                            "location": location,
                            "message": message,
                            "data": data,
                            "timestamp": int(time.time() * 1000),
                        }
                    )
                    + "\n"
                )
        except Exception:
            pass
