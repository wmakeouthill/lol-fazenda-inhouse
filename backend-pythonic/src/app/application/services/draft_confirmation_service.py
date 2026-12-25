"""
Draft Confirmation Service

Servico para gerenciar confirmacoes do draft final.
"""

import logging
import asyncio
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Optional

from app.domain.bots import is_system_bot
from app.domain.names import normalize_identity, stored_name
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
from app.application.services.session_ownership_service import (
    find_player_custom_session_id,
)
from app.domain.enums.match_status import MatchStatus
from app.domain.exceptions import (
    InvalidMatchStatusError,
    MatchNotFoundError,
    PlayerNotInMatchError,
    SessionNotOwnerError,
)
from app.domain.schemas.match_schema import MatchResponse
from app.infrastructure.cache.concurrency import event_bus, match_stage_lock
from app.infrastructure.database.session import AsyncSessionLocal

logger = logging.getLogger(__name__)

TOTAL_PLAYERS = 10
COMPLETED_DRAFT_PHASES = {
    "draft_complete",
    "completed",
    "in_game",
    "post_game",
}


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
        idempotency_service: Optional[IdempotencyService] = None,
        match_service: Optional[MatchService] = None,
        monitoring_service: Optional[GameMonitoringService] = None,
    ):
        self._idempotency_service = idempotency_service
        self._match_service = match_service
        self._monitoring_service = monitoring_service or get_game_monitoring_service()

    async def confirm(
        self,
        match_id: int,
        summoner_name: str,
        custom_session_id: Optional[str] = None,
        _internal: bool = False,
    ) -> ConfirmationStatus:
        """
        Registra confirmacao de um jogador. `_internal` é só do servidor, para os bots.

        Raises:
            MatchNotFoundError: Partida nao encontrada
        """

        async with AsyncSessionLocal() as session:
            persistence_service = DraftPersistenceService(session)
            # linha travada até o commit: 10 cliques juntos não se sobrescrevem
            locked = await persistence_service.lock_match(match_id)

            if not locked or not locked[1]:
                raise MatchNotFoundError(match_id)
            match_status, pick_ban_data = locked

            jogadores = build_recipients_from_pick_ban_data(pick_ban_data)
            summoner_name = stored_name(jogadores, summoner_name) or summoner_name
            self._ensure_confirmation_session_owner(
                pick_ban_data,
                match_id,
                summoner_name,
                custom_session_id,
                internal=_internal,
            )

            if not self._is_draft_ready_for_confirmation(pick_ban_data):
                current_status = str(
                    pick_ban_data.get("status")
                    or pick_ban_data.get("phase")
                    or MatchStatus.DRAFT.value
                )
                raise InvalidMatchStatusError(
                    match_id,
                    current_status,
                    "draft_complete",
                )

            # depois do começo só a repetição passa, sem gravar nem avisar
            ja_comecou = match_status == MatchStatus.IN_PROGRESS.value
            if not ja_comecou and match_status != MatchStatus.DRAFT.value:
                raise InvalidMatchStatusError(
                    match_id, match_status, MatchStatus.DRAFT.value
                )

            confirmados = list(pick_ban_data.get("confirmations") or [])
            if stored_name(confirmados, summoner_name) is None:
                confirmados.append(summoner_name)
            pick_ban_data["confirmations"] = confirmados

            confirmed_count = len(pick_ban_data["confirmations"])
            pick_ban_data["confirmedCount"] = confirmed_count
            pick_ban_data["totalPlayers"] = TOTAL_PLAYERS
            pick_ban_data["allConfirmed"] = confirmed_count >= TOTAL_PLAYERS

            if not ja_comecou:
                await persistence_service._update_pick_ban_data(match_id, pick_ban_data)

        if not ja_comecou:
            await self._broadcast_confirmation_update(match_id, pick_ban_data)

        game_data = None
        if pick_ban_data["allConfirmed"]:
            game_data = await self._transition_to_in_progress(match_id, pick_ban_data)

        return self._build_status_with_game_data(pick_ban_data, game_data)

    def _ensure_confirmation_session_owner(
        self,
        pick_ban_data: dict[str, Any],
        match_id: int,
        summoner_name: str,
        custom_session_id: Optional[str],
        internal: bool = False,
    ) -> None:
        expected_session_id = find_player_custom_session_id(
            pick_ban_data,
            summoner_name,
        )
        normalized_session_id = str(custom_session_id or "").strip()

        if expected_session_id:
            if expected_session_id != normalized_session_id:
                raise SessionNotOwnerError(summoner_name, match_id)
            return

        # bot não tem sessão: só o próprio servidor confirma por ele
        if not (internal and is_system_bot(summoner_name)):
            raise PlayerNotInMatchError(summoner_name, match_id)

    async def get_status(self, match_id: int) -> ConfirmationStatus:
        """Retorna o status atual de confirmacao."""
        async with AsyncSessionLocal() as session:
            persistence_service = DraftPersistenceService(session)
            pick_ban_data = await persistence_service.get_pick_ban_data(match_id)

            if not pick_ban_data:
                raise MatchNotFoundError(match_id)

            return self._build_status_with_game_data(pick_ban_data, None)

    async def transition_if_ready(self, match_id: int) -> Optional[dict[str, Any]]:
        """Transiciona para IN_PROGRESS se o draft e as confirmacoes ja estiverem completos."""
        async with AsyncSessionLocal() as session:
            persistence_service = DraftPersistenceService(session)
            pick_ban_data = await persistence_service.get_pick_ban_data(match_id)

        if not pick_ban_data:
            raise MatchNotFoundError(match_id)

        confirmed_count = len(pick_ban_data.get("confirmations") or [])
        pick_ban_data["confirmedCount"] = confirmed_count
        pick_ban_data["totalPlayers"] = TOTAL_PLAYERS
        pick_ban_data["allConfirmed"] = confirmed_count >= TOTAL_PLAYERS

        if not pick_ban_data["allConfirmed"]:
            return None

        if not self._is_draft_ready_for_confirmation(pick_ban_data):
            return None

        match = await self._get_match_by_id(match_id)
        if match.status != MatchStatus.DRAFT.value:
            return None

        return await self._transition_to_in_progress(match_id, pick_ban_data)

    async def expire(self, match_id: int) -> None:
        """
        O prazo da confirmação venceu: começa se os 10 confirmaram; senão cancela,
        e quem confirmou volta à fila.
        """
        from app.application.services.draft_service import get_draft_service
        from app.application.services.match_acceptance_service import (
            get_match_acceptance_service,
        )

        if await self.transition_if_ready(match_id):
            return

        async def confirmaram(_session: Any, match: Any) -> Optional[list[str]]:
            nomes = list((match.pick_ban_data or {}).get("confirmations") or [])
            return None if len(nomes) >= TOTAL_PLAYERS else nomes

        motivo = "confirmation_timeout"
        cancelled = await get_match_acceptance_service().cancel_and_requeue(
            match_id, motivo, MatchStatus.DRAFT, confirmaram
        )
        if cancelled is None:
            return
        await get_draft_service().cancel_draft(match_id, motivo, broadcast=False)
        async with AsyncSessionLocal() as session:
            await self._build_match_service(session).publish_cancel_event(
                cancelled, MatchStatus.DRAFT, motivo
            )

    async def auto_confirm_bots(
        self,
        match_id: int,
        delay_seconds: float = 0.2,
    ) -> int:
        """
        Confirma bots automaticamente ao fim do draft.

        Permite que partidas com bots avancem ate IN_PROGRESS sem depender
        de um renderer humano aberto no modal de confirmacao.
        """
        bot_names = await self.get_pending_bot_confirmations(match_id)

        for index, bot_name in enumerate(bot_names):
            if index > 0 and delay_seconds > 0:
                await asyncio.sleep(delay_seconds)
            await self.confirm(match_id, bot_name, _internal=True)

        return len(bot_names)

    async def get_pending_bot_confirmations(self, match_id: int) -> list[str]:
        """Retorna bots da partida que ainda nao confirmaram o draft final."""
        async with AsyncSessionLocal() as session:
            persistence_service = DraftPersistenceService(session)
            pick_ban_data = await persistence_service.get_pick_ban_data(match_id)

        if not pick_ban_data:
            return []

        confirmations = {
            normalize_identity(player_name)
            for player_name in (pick_ban_data.get("confirmations") or [])
            if player_name
        }
        recipients = build_recipients_from_pick_ban_data(pick_ban_data)
        return [
            player_name
            for player_name in recipients
            if is_system_bot(player_name)
            and normalize_identity(player_name) not in confirmations
        ]

    async def _transition_to_in_progress(
        self,
        match_id: int,
        pick_ban_data: dict[str, Any],
    ) -> dict[str, Any]:
        """Transiciona a partida para IN_PROGRESS quando todos confirmaram."""
        from app.application.services.draft_service import get_draft_service

        try:
            # a etapa fica travada até o aviso sair: um cancelamento entra depois
            async with match_stage_lock(match_id).acquire():
                async with AsyncSessionLocal() as session:
                    persistence_service = DraftPersistenceService(session)
                    match_service = self._build_match_service(session)
                    current_pick_ban_data = await persistence_service.get_pick_ban_data(
                        match_id
                    ) or deepcopy(pick_ban_data)
                    match = await match_service.get_by_id(match_id)


                    match_status = self._normalize_match_status(match.status)
                    pick_ban_status = self._normalize_pick_ban_status(
                        current_pick_ban_data
                    )

                    if (
                        match_status == MatchStatus.IN_PROGRESS
                        and pick_ban_status == "in_game"
                    ):
                        return await self._build_game_data(match, current_pick_ban_data)

                    if match_status != MatchStatus.DRAFT:
                        raise InvalidMatchStatusError(
                            match_id,
                            match_status.value,
                            MatchStatus.DRAFT.value,
                        )

                    await match_service.start_game(match_id)

                    # relê com a linha travada para não gravar uma cópia velha
                    current_pick_ban_data = await persistence_service.get_pick_ban_data(
                        match_id, for_update=True
                    ) or current_pick_ban_data
                    current_pick_ban_data["phase"] = "in_game"
                    current_pick_ban_data["status"] = "in_game"
                    await persistence_service._update_pick_ban_data(
                        match_id,
                        current_pick_ban_data,
                    )

                    updated_match = await match_service.get_by_id(match_id)

                await get_draft_service().finish_draft(match_id)
                game_data = await self._build_game_data(
                    updated_match,
                    current_pick_ban_data,
                )
                await self._broadcast_confirmed(
                    updated_match,
                    current_pick_ban_data,
                    game_data,
                )
                # depois do aviso: monitor com defeito não cala o começo do jogo
                try:
                    await self._start_monitoring(updated_match)
                except Exception:
                    logger.exception(
                        "[DraftConfirmation] Monitor não ligou. match_id=%s", match_id
                    )

                logger.info(
                    "[DraftConfirmation] Partida %s transicionou para IN_PROGRESS "
                    "apos confirmacao de todos os jogadores",
                    match_id,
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
                "version": pick_ban_data.get("version", 0),
                "actionIndex": pick_ban_data.get("currentIndex"),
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
        estado = {
            "version": pick_ban_data.get("version", 0),
            "actionIndex": pick_ban_data.get("currentIndex"),
        }
        game_started_payload.update(estado)

        await event_bus.publish(
            "draft.confirmed",
            {
                **estado,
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
                **estado,
                "match_id": match_id,
                "matchId": match_id,
                "gameData": game_data,
                "status": game_started_payload["status"],
                "recipients": recipients,
            },
        )

        await event_bus.publish("game.started", game_started_payload)

    def _is_draft_ready_for_confirmation(self, pick_ban_data: dict[str, Any]) -> bool:
        """Valida se o draft persistido realmente terminou antes de aceitar confirmacoes."""
        actions = pick_ban_data.get("actions") or pick_ban_data.get("phases") or []
        if not isinstance(actions, list) or not actions:
            return False

        all_actions_completed = all(
            self._is_completed_draft_action(action) for action in actions
        )
        if not all_actions_completed:
            return False

        current_action = self._coerce_optional_int(
            pick_ban_data.get("currentAction"),
            default=-1,
        )
        current_index = self._coerce_optional_int(
            pick_ban_data.get("currentIndex"),
            default=current_action,
        )
        explicit_completion = (
            bool(pick_ban_data.get("isComplete"))
            or str(pick_ban_data.get("phase") or "").strip().lower()
            in COMPLETED_DRAFT_PHASES
            or str(pick_ban_data.get("status") or "").strip().lower()
            in COMPLETED_DRAFT_PHASES
        )
        cursor_completion = max(current_action, current_index) >= len(actions)
        return explicit_completion or cursor_completion

    def _is_completed_draft_action(self, action: Any) -> bool:
        """Verifica se uma acao de pick/ban foi persistida como concluida."""
        if not isinstance(action, dict):
            return False

        status = str(action.get("status") or "").strip().lower()
        champion_id = action.get("championId")
        return status == "completed" and champion_id not in (None, "")

    def _coerce_optional_int(self, value: Any, default: int) -> int:
        """Converte valores de currentAction/currentIndex para inteiro."""
        if isinstance(value, bool):
            return default
        if isinstance(value, int):
            return value
        if isinstance(value, float):
            return int(value)
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return default
            try:
                return int(float(stripped))
            except ValueError:
                return default
        return default

    def _normalize_match_status(self, value: Any) -> MatchStatus:
        """Normaliza MatchStatus vindo como enum ou string."""
        if isinstance(value, MatchStatus):
            return value
        return MatchStatus(str(value).strip().lower())

    def _normalize_pick_ban_status(self, pick_ban_data: dict[str, Any]) -> str:
        """Normaliza status persistido do pick_ban_data."""
        return str(
            pick_ban_data.get("status")
            or pick_ban_data.get("phase")
            or ""
        ).strip().lower()

    async def _get_match_by_id(self, match_id: int) -> MatchResponse:
        """Busca match reutilizando service injetado ou criando um local."""
        if self._match_service is not None:
            return await self._match_service.get_by_id(match_id)

        async with AsyncSessionLocal() as session:
            match_service = self._build_match_service(session)
            return await match_service.get_by_id(match_id)

    async def _start_game_transition(self, match_id: int) -> MatchResponse:
        """Executa transicao DRAFT -> IN_PROGRESS com fallback local."""
        if self._match_service is not None:
            return await self._match_service.start_game(match_id)

        async with AsyncSessionLocal() as session:
            match_service = self._build_match_service(session)
            return await match_service.start_game(match_id)

    def _build_match_service(self, session: Any) -> MatchService:
        """Cria MatchService local quando o fluxo nao veio via DI."""
        from app.infrastructure.repositories.match_repository_impl import (
            SQLAlchemyMatchRepository,
        )
        from app.infrastructure.repositories.player_repository_impl import (
            SQLAlchemyPlayerRepository,
        )

        return MatchService(
            SQLAlchemyMatchRepository(session),
            SQLAlchemyPlayerRepository(session),
        )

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
