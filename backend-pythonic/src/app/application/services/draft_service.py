"""
Draft Service

Serviço de gerenciamento do draft de campeões.
Controla o fluxo completo de picks e bans no estilo League of Legends.
"""

import asyncio
import logging
import random
import time
from copy import deepcopy
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable, Optional

from app.domain.enums.draft_action_type import DraftActionType, DraftPhase
from app.domain.enums.lane import Lane
from app.domain.enums.draft_action_type import TeamSide
from app.domain.schemas.unified_match_data import DRAFT_PLAYER_MAPPING, DRAFT_SEQUENCE
from app.application.services.active_match_payload_builder import (
    build_recipients_from_pick_ban_data,
)
from app.domain.exceptions import (
    DraftNotFoundError,
    InvalidDraftActionError,
    ChampionNotAvailableError,
    NotYourTurnError,
    DraftAlreadyCompleteError,
    MatchNotFoundError,
    PlayerNotInMatchError,
)
from app.application.services.session_ownership_service import is_custom_session_owner
from app.infrastructure.cache.state_manager import (
    DraftState,
    DraftPlayerState,
    state_manager,
)
from app.infrastructure.cache.concurrency import event_bus
from app.infrastructure.database.session import AsyncSessionLocal
from app.domain.entities.draft_action import DraftAction
from sqlalchemy.dialects.postgresql import insert
from app.application.services.draft_persistence_service import DraftPersistenceService
from app.infrastructure.config.settings import settings

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    """Retorna datetime atual em UTC."""
    return datetime.now(timezone.utc)


class DraftActionSlot(str, Enum):
    """Define cada slot do draft na ordem de execução."""
    
    # Ban Phase 1 (6 bans)
    B1_BAN1 = "B1_BAN1"
    R1_BAN1 = "R1_BAN1"
    B1_BAN2 = "B1_BAN2"
    R1_BAN2 = "R1_BAN2"
    B1_BAN3 = "B1_BAN3"
    R1_BAN3 = "R1_BAN3"
    
    # Pick Phase 1 (6 picks)
    B1_PICK1 = "B1_PICK1"
    R1_PICK1 = "R1_PICK1"
    R1_PICK2 = "R1_PICK2"
    B1_PICK2 = "B1_PICK2"
    B1_PICK3 = "B1_PICK3"
    R1_PICK3 = "R1_PICK3"
    
    # Ban Phase 2 (4 bans)
    R2_BAN1 = "R2_BAN1"
    B2_BAN1 = "B2_BAN1"
    R2_BAN2 = "R2_BAN2"
    B2_BAN2 = "B2_BAN2"
    
    # Pick Phase 2 (4 picks)
    R2_PICK1 = "R2_PICK1"
    B2_PICK1 = "B2_PICK1"
    B2_PICK2 = "B2_PICK2"
    R2_PICK2 = "R2_PICK2"


@dataclass(frozen=True)
class DraftSlotInfo:
    """Informação sobre um slot do draft."""
    
    team: TeamSide
    action_type: DraftActionType
    phase: DraftPhase


# Mapeamento de slots para informações
DRAFT_ORDER: list[DraftSlotInfo] = [
    # Ban Phase 1
    DraftSlotInfo(TeamSide.BLUE, DraftActionType.BAN, DraftPhase.BAN_PHASE_1),
    DraftSlotInfo(TeamSide.RED, DraftActionType.BAN, DraftPhase.BAN_PHASE_1),
    DraftSlotInfo(TeamSide.BLUE, DraftActionType.BAN, DraftPhase.BAN_PHASE_1),
    DraftSlotInfo(TeamSide.RED, DraftActionType.BAN, DraftPhase.BAN_PHASE_1),
    DraftSlotInfo(TeamSide.BLUE, DraftActionType.BAN, DraftPhase.BAN_PHASE_1),
    DraftSlotInfo(TeamSide.RED, DraftActionType.BAN, DraftPhase.BAN_PHASE_1),
    # Pick Phase 1
    DraftSlotInfo(TeamSide.BLUE, DraftActionType.PICK, DraftPhase.PICK_PHASE_1),
    DraftSlotInfo(TeamSide.RED, DraftActionType.PICK, DraftPhase.PICK_PHASE_1),
    DraftSlotInfo(TeamSide.RED, DraftActionType.PICK, DraftPhase.PICK_PHASE_1),
    DraftSlotInfo(TeamSide.BLUE, DraftActionType.PICK, DraftPhase.PICK_PHASE_1),
    DraftSlotInfo(TeamSide.BLUE, DraftActionType.PICK, DraftPhase.PICK_PHASE_1),
    DraftSlotInfo(TeamSide.RED, DraftActionType.PICK, DraftPhase.PICK_PHASE_1),
    # Ban Phase 2
    DraftSlotInfo(TeamSide.RED, DraftActionType.BAN, DraftPhase.BAN_PHASE_2),
    DraftSlotInfo(TeamSide.BLUE, DraftActionType.BAN, DraftPhase.BAN_PHASE_2),
    DraftSlotInfo(TeamSide.RED, DraftActionType.BAN, DraftPhase.BAN_PHASE_2),
    DraftSlotInfo(TeamSide.BLUE, DraftActionType.BAN, DraftPhase.BAN_PHASE_2),
    # Pick Phase 2
    DraftSlotInfo(TeamSide.RED, DraftActionType.PICK, DraftPhase.PICK_PHASE_2),
    DraftSlotInfo(TeamSide.BLUE, DraftActionType.PICK, DraftPhase.PICK_PHASE_2),
    DraftSlotInfo(TeamSide.BLUE, DraftActionType.PICK, DraftPhase.PICK_PHASE_2),
    DraftSlotInfo(TeamSide.RED, DraftActionType.PICK, DraftPhase.PICK_PHASE_2),
]


@dataclass
class DraftActionResult:
    """Resultado de uma ação de draft."""
    
    success: bool
    action_index: int
    team: TeamSide
    action_type: DraftActionType
    champion_id: int
    champion_name: Optional[str] = None
    next_action_index: Optional[int] = None
    is_complete: bool = False
    error: Optional[str] = None


@dataclass
class DraftStateResponse:
    """Resposta com estado do draft para API/WebSocket."""
    
    match_id: int
    phase: DraftPhase
    current_team: TeamSide
    current_action_index: int
    current_action_type: DraftActionType
    timer_seconds: int
    
    blue_bans: list[int]
    red_bans: list[int]
    blue_picks: list[dict[str, Any]]  # [{summoner, lane, champion_id, champion_name}]
    red_picks: list[dict[str, Any]]
    
    unavailable_champions: list[int]
    is_complete: bool
    
    # Quem deve fazer a ação atual
    current_pick_order: Optional[list[str]] = None


class DraftService:
    """
    Serviço de gerenciamento do draft.
    
    Responsabilidades:
    - Iniciar draft com times definidos
    - Processar picks e bans
    - Gerenciar timer e auto-pick
    - Validar ações
    - Notificar via WebSocket
    """
    
    DEFAULT_TIMER_SECONDS = 45  # ✅ Aumentado de 30 para 45 segundos para dar mais tempo aos humanos
    TOTAL_ACTIONS = 20
    
    def __init__(
        self,
        timer_seconds: int = DEFAULT_TIMER_SECONDS,
        all_champions: Optional[list[dict]] = None,
    ):
        self._timer_seconds = timer_seconds
        self._all_champions = all_champions or []
        self._active_timers: dict[int, asyncio.Task] = {}
        self._active_bot_actions: dict[int, asyncio.Task] = {}
        self._active_bot_confirmations: dict[int, asyncio.Task] = {}
        self._lock = asyncio.Lock()

    @property
    def default_timer_seconds(self) -> int:
        """Expõe o timer padrão para fluxos de recuperação."""
        return self._timer_seconds
    
    def set_champions_list(self, champions: list[dict]) -> None:
        """Define a lista de campeões disponíveis."""
        self._all_champions = champions
    
    async def start_draft(
        self,
        match_id: int,
        blue_team: dict[str, Lane],
        red_team: dict[str, Lane],
        timer_seconds: Optional[int] = None,
    ) -> DraftState:
        """
        Inicia o draft para uma partida.
        
        Args:
            match_id: ID da partida
            blue_team: {summoner_name: Lane} do time azul
            red_team: {summoner_name: Lane} do time vermelho
            timer_seconds: Tempo por ação (default 30s)
        
        Returns:
            Estado inicial do draft
        """
        timer = timer_seconds or self._timer_seconds
        
        # Cria estado do draft
        draft = await state_manager.create_draft(
            match_id=match_id,
            blue_team=blue_team,
            red_team=red_team,
            timer_seconds=timer,
        )

        await self._update_pick_ban_data_for_draft_start(match_id, timer)
        
        # Atualiza estado inicial
        await self._update_draft_phase(match_id)
        
        # Inicia timer
        await self._start_timer(match_id)
        
        # Notifica início
        await self._broadcast_draft_update(match_id, "draft_started")
        
        return draft

    async def restore_draft(
        self,
        match_id: int,
        pick_ban_data: dict[str, Any],
    ) -> str:
        """
        Reidrata um draft em memoria sem reiniciar a sessao do frontend.

        Usa apenas o snapshot persistido em `pick_ban_data` para reconstruir
        picks, bans, ordem atual e timer remanescente apos restart do backend.
        """
        if not isinstance(pick_ban_data, dict):
            return "skipped"

        current_index = self._resolve_current_action_index(pick_ban_data)
        phase_value = str(pick_ban_data.get("phase") or "").strip().lower()
        status_value = str(pick_ban_data.get("status") or "").strip().lower()

        if current_index >= self.TOTAL_ACTIONS or phase_value in {
            "draft_complete",
            "in_game",
            "post_game",
        } or status_value in {
            "draft_complete",
            "in_game",
            "post_game",
        }:
            return "confirmation_pending"

        blue_team, red_team = self._build_teams_from_pick_ban_data(pick_ban_data)
        if not blue_team or not red_team:
            return "skipped"

        timer_seconds = max(
            1,
            self._coerce_optional_int(
                pick_ban_data.get("timeoutSeconds"),
                self._timer_seconds,
            ),
        )
        action_started_at = self._coerce_optional_datetime(
            pick_ban_data.get("lastActionStartMs")
        ) or _utcnow()

        existing_timer = self._active_timers.pop(match_id, None)
        if existing_timer:
            existing_timer.cancel()
            with suppress(asyncio.CancelledError):
                await existing_timer
        await self._cancel_bot_action(match_id)
        await state_manager.remove_draft(match_id)

        draft = await state_manager.create_draft(
            match_id=match_id,
            blue_team=blue_team,
            red_team=red_team,
            timer_seconds=timer_seconds,
        )
        draft.current_action_index = current_index
        if current_index < self.TOTAL_ACTIONS:
            current_slot = DRAFT_ORDER[current_index]
            draft.phase = current_slot.phase
            draft.current_team = current_slot.team

        draft.timer_seconds = timer_seconds
        draft.timer_started_at = action_started_at
        draft.current_action_started_at = action_started_at

        self._hydrate_picks_and_bans(draft, pick_ban_data)
        await self._activate_timer_task(match_id)
        return "restored"
    
    async def _ensure_player_session_owner(
        self,
        match_id: int,
        summoner_name: str,
        custom_session_id: Optional[str],
    ) -> None:
        """
        Valida que custom_session_id pertence ao jogador na partida.

        Bots bypassam a validacao (nao possuem sessao Electron).
        Para jogadores reais, exige que o session_id bata com o valor
        armazenado em match.pick_ban_data / participants_data.

        Raises:
            MatchNotFoundError: partida nao encontrada
            PlayerNotInMatchError: session_id ausente ou invalido
        """
        if self._is_bot_player(summoner_name):
            return

        from app.infrastructure.repositories.match_repository_impl import (
            SQLAlchemyMatchRepository,
        )

        async with AsyncSessionLocal() as session:
            match = await SQLAlchemyMatchRepository(session).get_by_id(match_id)

        if not match:
            raise MatchNotFoundError(match_id)

        normalized_session = str(custom_session_id or "").strip()
        if not normalized_session or not is_custom_session_owner(
            match, summoner_name, normalized_session
        ):
            logger.warning(
                "[Draft] Session ownership falhou: match_id=%s player=%s session=%s",
                match_id,
                summoner_name,
                "<vazio>" if not normalized_session else "<mismatch>",
            )
            raise PlayerNotInMatchError(summoner_name, match_id)

    async def process_action(
        self,
        match_id: int,
        summoner_name: str,
        action_type: DraftActionType,
        champion_id: int,
        champion_name: Optional[str] = None,
        action_index: Optional[int] = None,
        custom_session_id: Optional[str] = None,
        _bypass_session_check: bool = False,
    ) -> DraftActionResult:
        """
        Processa uma ação de draft (pick ou ban).

        Args:
            match_id: ID da partida
            summoner_name: Jogador fazendo a ação
            action_type: Tipo da ação (PICK ou BAN)
            champion_id: ID do campeão
            champion_name: Nome do campeão (opcional)
            custom_session_id: Sessao Electron do jogador (obrigatorio
                para chamadas externas — valida autoria da acao)
            _bypass_session_check: Uso INTERNO apenas (auto-pick, timer
                expiration, acoes de bot) — pula validacao de sessao

        Returns:
            Resultado da ação
        """
        async with self._lock:
            if not _bypass_session_check:
                await self._ensure_player_session_owner(
                    match_id, summoner_name, custom_session_id
                )

            draft = await state_manager.get_draft_state(match_id)
            if not draft:
                raise DraftNotFoundError(match_id)

            if draft.is_complete:
                raise DraftAlreadyCompleteError(match_id)
            
            # Valida turno
            if action_index is not None and action_index != draft.current_action_index:
                raise InvalidDraftActionError(
                    f"Expected action_index {draft.current_action_index}, got {action_index}"
                )

            current_slot = DRAFT_ORDER[draft.current_action_index]
            expected_team = current_slot.team
            expected_action = current_slot.action_type
            
            if action_type != expected_action:
                raise InvalidDraftActionError(
                    f"Expected {expected_action.value}, got {action_type.value}"
                )
            
            # Verifica se jogador é do time correto
            player_team = self._get_player_team(draft, summoner_name)
            if player_team is None:
                raise InvalidDraftActionError(f"Player {summoner_name} not in draft")
            
            if player_team != expected_team:
                raise NotYourTurnError(
                    f"It's {expected_team.value} team's turn, not {player_team.value}"
                )
            
            # ✅ CRÍTICO: Valida se é o jogador específico que está na vez
            expected_player = await self._get_current_player_from_persistence(match_id, draft.current_action_index)
            if expected_player:
                # Normalizar nomes para comparação (case-insensitive, sem espaços extras)
                normalized_summoner = summoner_name.strip().lower()
                normalized_expected = expected_player.strip().lower()
                
                # Comparar também com variações (com/sem tag)
                summoner_variations = [
                    normalized_summoner,
                    normalized_summoner.split('#')[0] if '#' in normalized_summoner else normalized_summoner,  # Sem tag
                ]
                expected_variations = [
                    normalized_expected,
                    normalized_expected.split('#')[0] if '#' in normalized_expected else normalized_expected,  # Sem tag
                ]
                
                if not any(v in expected_variations for v in summoner_variations):
                    logger.warning(
                        "[Draft] Tentativa de ação por jogador incorreto: match_id=%s action_index=%s expected=%s got=%s",
                        match_id, draft.current_action_index, expected_player, summoner_name
                    )
                    raise NotYourTurnError(
                        f"It's {expected_player}'s turn (action {draft.current_action_index}), not {summoner_name}'s"
                    )
            
            # Valida campeão disponível
            if champion_id in draft.unavailable_champions:
                raise ChampionNotAvailableError(champion_id)
            
            action_index = draft.current_action_index

            # Aplica ação
            if action_type == DraftActionType.BAN:
                self._apply_ban(draft, expected_team, champion_id)
            else:
                self._apply_pick(draft, summoner_name, expected_team, champion_id, champion_name)
            
            # Avança para próxima ação
            draft.current_action_index += 1
            
            # Verifica se completou
            is_complete = draft.current_action_index >= self.TOTAL_ACTIONS
            
            if not is_complete:
                # Atualiza fase e time atual
                await self._update_draft_phase(match_id)

            # CRÍTICO: Atualiza pick_ban_data PRIMEIRO (inclui reset do timer)
            await self._update_pick_ban_data_for_action(
                match_id,
                action_index,
                champion_id,
                champion_name,
                summoner_name,
            )

            # Persistir ação para idempotência por slot antes dos broadcasts finais
            await self._persist_action(
                match_id=match_id,
                action_index=action_index,
                summoner_name=summoner_name,
                action_type=action_type.value,
                champion_id=champion_id,
                response_body={
                    "success": True,
                    "matchId": match_id,
                    "actionIndex": action_index,
                    "nextActionIndex": None if is_complete else draft.current_action_index,
                    "isComplete": is_complete,
                },
            )

            if is_complete:
                await self._complete_draft(match_id)

            # CRÍTICO: Reinicia timer ANTES de notificar
            # Isso garante que o timer comece imediatamente após a ação
            if not is_complete:
                # Cancela timer anterior e bot action pendente
                await self._cancel_bot_action(match_id)
                # Reinicia timer para próxima ação
                await self._restart_timer(match_id)

            # Salva estado
            await state_manager.update_draft(match_id, lambda d: None)  # Trigger save
            
            # CRÍTICO: Notifica atualização IMEDIATAMENTE após resetar timer
            # Isso garante que frontend receba timer resetado e próxima ação
            event_type = "draft_completed" if is_complete else "draft_action"
            await self._broadcast_draft_update(match_id, event_type)
            
            logger.debug(
                f"[Draft] Ação processada: match_id={match_id} "
                f"action_index={action_index} champion_id={champion_id} "
                f"next_action={draft.current_action_index} timer_reset=True"
            )
            
            return DraftActionResult(
                success=True,
                action_index=draft.current_action_index - 1,
                team=expected_team,
                action_type=action_type,
                champion_id=champion_id,
                champion_name=champion_name,
                next_action_index=None if is_complete else draft.current_action_index,
                is_complete=is_complete,
            )

    async def _persist_action(
        self,
        match_id: int,
        action_index: int,
        summoner_name: str,
        action_type: str,
        champion_id: int,
        response_body: dict[str, Any],
    ) -> None:
        """Persiste ação do draft com constraint de unicidade por slot."""
        async with AsyncSessionLocal() as session:
            stmt = (
                insert(DraftAction)
                .values(
                    match_id=match_id,
                    action_index=action_index,
                    summoner_name=summoner_name,
                    action_type=action_type,
                    champion_id=champion_id,
                    response_body=response_body,
                )
                .on_conflict_do_nothing(
                    index_elements=["match_id", "action_index"],
                )
            )
            await session.execute(stmt)
            await session.commit()

    async def _update_pick_ban_data_for_action(
        self,
        match_id: int,
        action_index: int,
        champion_id: int,
        champion_name: Optional[str],
        summoner_name: str,
    ) -> None:
        try:
            async with AsyncSessionLocal() as session:
                persistence_service = DraftPersistenceService(session)
                await persistence_service.update_draft_action(
                    match_id=match_id,
                    action_index=action_index,
                    champion_id=champion_id,
                    champion_name=champion_name,
                    by_player=summoner_name,
                )
        except Exception:
            logger.exception(
                "[Draft] Falha ao persistir ação do draft. match_id=%s action_index=%s",
                match_id,
                action_index,
            )

    async def _update_pick_ban_data_for_draft_start(
        self,
        match_id: int,
        timer_seconds: int,
    ) -> None:
        try:
            async with AsyncSessionLocal() as session:
                persistence_service = DraftPersistenceService(session)
                pick_ban_data = await persistence_service.get_pick_ban_data(match_id)
                if not pick_ban_data:
                    return

                actions = pick_ban_data.get("actions") or []
                first_action = actions[0] if actions else {}
                
                # CRÍTICO: Garantir que 'phases' existe (frontend espera 'phases', não apenas 'actions')
                if "phases" not in pick_ban_data or not pick_ban_data.get("phases"):
                    pick_ban_data["phases"] = list(actions) if actions else []
                
                pick_ban_data["phase"] = "draft"
                pick_ban_data["status"] = "draft"
                pick_ban_data["currentIndex"] = 0
                pick_ban_data["currentAction"] = 0
                pick_ban_data["currentPlayer"] = first_action.get("byPlayer")
                pick_ban_data["currentActionType"] = first_action.get("type")
                pick_ban_data["currentPhase"] = first_action.get("phase")
                pick_ban_data["currentTeam"] = "blue" if first_action.get("team") == 1 else "red"
                pick_ban_data["timeRemaining"] = timer_seconds
                pick_ban_data["timeoutSeconds"] = timer_seconds
                pick_ban_data["lastActionStartMs"] = int(time.time() * 1000)

                await persistence_service._update_pick_ban_data(match_id, pick_ban_data)
        except Exception:
            logger.exception(
                "[Draft] Falha ao atualizar pick_ban_data no início do draft. match_id=%s",
                match_id,
            )
    
    async def process_ban(
        self,
        match_id: int,
        summoner_name: str,
        champion_id: int,
        champion_name: Optional[str] = None,
        custom_session_id: Optional[str] = None,
    ) -> DraftActionResult:
        """Alias para processar ban."""
        return await self.process_action(
            match_id,
            summoner_name,
            DraftActionType.BAN,
            champion_id,
            champion_name,
            custom_session_id=custom_session_id,
        )

    async def process_pick(
        self,
        match_id: int,
        summoner_name: str,
        champion_id: int,
        champion_name: Optional[str] = None,
        custom_session_id: Optional[str] = None,
    ) -> DraftActionResult:
        """Alias para processar pick."""
        return await self.process_action(
            match_id,
            summoner_name,
            DraftActionType.PICK,
            champion_id,
            champion_name,
            custom_session_id=custom_session_id,
        )

    async def change_pick(
        self,
        match_id: int,
        summoner_name: str,
        champion_id: int,
        champion_name: Optional[str] = None,
        custom_session_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """
        Edita um pick já realizado no modal de confirmação.
        
        Args:
            match_id: ID da partida
            summoner_name: Nome do jogador
            champion_id: Novo campeão escolhido
            champion_name: Nome do campeão (opcional)
            
        Returns:
            pick_ban_data atualizado
            
        Raises:
            DraftNotFoundError: Draft não encontrado
            InvalidDraftActionError: Draft não está completo ou jogador não tem pick
        """
        async with self._lock:
            await self._ensure_player_session_owner(
                match_id, summoner_name, custom_session_id
            )

            draft = await state_manager.get_draft_state(match_id)
            if not draft:
                raise DraftNotFoundError(match_id)

            # Valida que draft está completo
            if not draft.is_complete:
                raise InvalidDraftActionError("Draft deve estar completo para editar picks")
            
            # Busca ação do jogador
            async with AsyncSessionLocal() as session:
                persistence_service = DraftPersistenceService(session)
                pick_ban_data = await persistence_service.get_pick_ban_data(match_id)
                
                if not pick_ban_data:
                    raise DraftNotFoundError(match_id)
                
                # Encontra ação do jogador
                actions = pick_ban_data.get("actions", [])
                player_action = None
                
                for action in actions:
                    if action.get("byPlayer") == summoner_name and action.get("type") == "pick":
                        player_action = action
                        break
                
                if not player_action:
                    raise InvalidDraftActionError(f"Jogador {summoner_name} não tem pick para editar")
                
                # Busca nome do campeão se não fornecido
                if not champion_name:
                    from app.infrastructure.external.champion_service import get_champion_service
                    champion_service = get_champion_service()
                    champion = await champion_service.get_by_id(champion_id)
                    champion_name = champion.name if champion else f"Champion_{champion_id}"
                
                # Valida campeão disponível (não pode estar banido ou pickado por outro)
                old_champion_id = player_action.get("championId")
                team = self._get_player_team(draft, summoner_name)
                
                # Remove campeão antigo da lista de unavailable temporariamente para validar
                if old_champion_id and team:
                    picks = draft.blue_picks if team == TeamSide.BLUE else draft.red_picks
                    if summoner_name in picks:
                        del picks[summoner_name]
                
                # Valida novo campeão disponível
                if champion_id in draft.unavailable_champions:
                    # Re-adiciona campeão antigo se estava disponível
                    if old_champion_id and team:
                        picks = draft.blue_picks if team == TeamSide.BLUE else draft.red_picks
                        picks[summoner_name] = old_champion_id
                    raise ChampionNotAvailableError(champion_id)
                
                # Atualiza ação no pick_ban_data
                player_action["championId"] = champion_id
                player_action["championName"] = champion_name
                
                # Atualiza pick no estado do draft
                team = self._get_player_team(draft, summoner_name)
                if team:
                    picks = draft.blue_picks if team == TeamSide.BLUE else draft.red_picks
                    picks[summoner_name] = champion_id
                
                # Atualiza player no teams
                teams = pick_ban_data.get("teams", {})
                team_key = "blue" if team == TeamSide.BLUE else "red"
                team_players = teams.get(team_key, {}).get("players", [])
                for player in team_players:
                    if player.get("summonerName") == summoner_name:
                        player["championId"] = champion_id
                        player["championName"] = champion_name
                        break
                
                # Recalcula unavailable_champions (já está atualizado no draft state)
                # Atualiza pick_ban_data
                await persistence_service._update_pick_ban_data(match_id, pick_ban_data)
                
                # Salva estado do draft
                await state_manager.update_draft(match_id, lambda d: None)
                
                # Broadcast atualização
                await self._broadcast_draft_update(match_id, "draft_action")
                
                logger.info(
                    f"[Draft] Pick editado: match_id={match_id} "
                    f"player={summoner_name} old_champion={old_champion_id} new_champion={champion_id}"
                )
                
                return pick_ban_data
    
    async def auto_pick_random(self, match_id: int) -> DraftActionResult:
        """
        Faz pick/ban automático quando timer expira.
        Seleciona campeão aleatório disponível.
        """
        draft = await state_manager.get_draft_state(match_id)
        if not draft or draft.is_complete:
            raise DraftNotFoundError(match_id)
        
        current_slot = DRAFT_ORDER[draft.current_action_index]
        team = current_slot.team
        action_type = current_slot.action_type

        resolved_player = await self._get_current_player_from_persistence(
            match_id,
            action_index=draft.current_action_index,
        )
        
        summoner_name = self._select_auto_player(
            draft,
            team,
            action_type,
            resolved_player,
        )
        
        # Seleciona campeão aleatório
        champion = self._get_random_available_champion(draft)
        
        logger.info(
            "[Draft] Auto-ação: match_id=%s action_index=%s action_type=%s player=%s",
            match_id,
            draft.current_action_index,
            action_type.value,
            summoner_name,
        )

        return await self.process_action(
            match_id=match_id,
            summoner_name=summoner_name,
            action_type=action_type,
            champion_id=champion["id"],
            champion_name=champion.get("name"),
            _bypass_session_check=True,
        )

    def _select_auto_player(
        self,
        draft: DraftState,
        team: TeamSide,
        action_type: DraftActionType,
        resolved_player: Optional[str],
    ) -> str:
        team_players = draft.blue_team if team == TeamSide.BLUE else draft.red_team

        if resolved_player and resolved_player in team_players:
            return resolved_player

        if action_type == DraftActionType.BAN:
            return list(team_players.keys())[0]

        picks = draft.blue_picks if team == TeamSide.BLUE else draft.red_picks
        for name in team_players.keys():
            if name not in picks:
                return name

        return list(team_players.keys())[0]
    
    async def get_draft_state(self, match_id: int) -> Optional[DraftStateResponse]:
        """Retorna estado do draft formatado para API."""
        draft = await state_manager.get_draft_state(match_id)
        if not draft:
            return None
        
        current_slot = DRAFT_ORDER[draft.current_action_index] if draft.current_action_index < self.TOTAL_ACTIONS else DRAFT_ORDER[-1]
        
        return DraftStateResponse(
            match_id=match_id,
            phase=draft.phase,
            current_team=draft.current_team,
            current_action_index=draft.current_action_index,
            current_action_type=current_slot.action_type,
            timer_seconds=draft.timer_remaining,
            blue_bans=draft.blue_bans,
            red_bans=draft.red_bans,
            blue_picks=self._format_picks(draft.blue_team, draft.blue_picks),
            red_picks=self._format_picks(draft.red_team, draft.red_picks),
            unavailable_champions=list(draft.unavailable_champions),
            is_complete=draft.is_complete,
        )
    
    async def get_available_champions(self, match_id: int) -> list[dict]:
        """Retorna lista de campeões disponíveis para pick/ban."""
        draft = await state_manager.get_draft_state(match_id)
        if not draft:
            return []
        
        unavailable = draft.unavailable_champions
        return [c for c in self._all_champions if c.get("id") not in unavailable]
    
    async def get_timer(self, match_id: int) -> int:
        """Retorna segundos restantes do timer."""
        draft = await state_manager.get_draft_state(match_id)
        return draft.timer_remaining if draft else 0
    
    async def get_active_drafts(self) -> list[dict]:
        """
        Retorna lista de drafts ativos.
        Usado pela task de timeout.
        """
        drafts = await state_manager.get_all_draft_states()
        return [
            self._build_active_draft_summary(draft)
            for draft in drafts
            if not draft.is_complete
        ]
    
    async def handle_timeout(self, match_id: int) -> int:
        """
        Processa timeout de uma ação de draft.
        Executa auto-pick aleatório.
        """
        await self.auto_pick_random(match_id)
        draft = await state_manager.get_draft_state(match_id)
        if not draft:
            return 0
        return draft.timer_remaining
    
    async def cancel_draft(
        self,
        match_id: int,
        reason: str = "cancelled",
        *,
        broadcast: bool = True,
    ) -> bool:
        """Cancela um draft em andamento."""
        if match_id in self._active_timers:
            self._active_timers[match_id].cancel()
            del self._active_timers[match_id]

        await self._cancel_bot_action(match_id)
        await self._cancel_bot_confirmation(match_id)
        
        removed = await state_manager.remove_draft(match_id)
        
        if removed and broadcast:
            recipients = await self._get_event_recipients(match_id)
            await event_bus.publish("draft.cancelled", {
                "match_id": match_id,
                "matchId": match_id,
                "reason": reason,
                "players": recipients,
                "recipients": recipients,
            })
        
        return removed
    
    # === Private Methods ===
    
    def _get_player_team(self, draft: DraftState, summoner_name: str) -> Optional[TeamSide]:
        """Retorna o time do jogador."""
        if summoner_name in draft.blue_team:
            return TeamSide.BLUE
        if summoner_name in draft.red_team:
            return TeamSide.RED
        return None
    
    def _apply_ban(
        self,
        draft: DraftState,
        team: TeamSide,
        champion_id: int,
    ) -> None:
        """Aplica um ban."""
        if team == TeamSide.BLUE:
            if champion_id not in draft.blue_bans:
                draft.blue_bans.append(champion_id)
        else:
            if champion_id not in draft.red_bans:
                draft.red_bans.append(champion_id)
        
        # CRÍTICO: unavailable_champions é uma @property calculada de all_bans + all_picks
        # Não precisa fazer nada aqui, pois já adicionamos à lista de bans acima
    
    def _apply_pick(
        self,
        draft: DraftState,
        summoner_name: str,
        team: TeamSide,
        champion_id: int,
        champion_name: Optional[str],
    ) -> None:
        """Aplica um pick."""
        picks = draft.blue_picks if team == TeamSide.BLUE else draft.red_picks
        team_players = draft.blue_team if team == TeamSide.BLUE else draft.red_team
        
        picks[summoner_name] = champion_id
        
        if summoner_name in team_players:
            team_players[summoner_name].champion_id = champion_id
            team_players[summoner_name].champion_name = champion_name
        
        # CRÍTICO: unavailable_champions é uma @property calculada de all_bans + all_picks.
        # O pick já foi adicionado em picks acima; a property já reflete isso. Nada a fazer.
    
    async def _update_draft_phase(self, match_id: int) -> None:
        """Atualiza a fase e time atual do draft."""
        draft = await state_manager.get_draft_state(match_id)
        if not draft or draft.current_action_index >= self.TOTAL_ACTIONS:
            return
        
        current_slot = DRAFT_ORDER[draft.current_action_index]
        draft.phase = current_slot.phase
        draft.current_team = current_slot.team
    
    async def _complete_draft(self, match_id: int) -> None:
        """Marca draft como completo."""
        from app.application.services.draft_confirmation_service import (
            DraftConfirmationService,
        )

        draft = await state_manager.get_draft_state(match_id)
        if not draft:
            return
        
        # Para o timer
        if match_id in self._active_timers:
            self._active_timers[match_id].cancel()
            del self._active_timers[match_id]

        await self._cancel_bot_action(match_id)
        await self._cancel_bot_confirmation(match_id)
        recipients = await self._get_event_recipients(match_id)
        
        await event_bus.publish("draft.completed", {
            "match_id": match_id,
            "matchId": match_id,
            "blue_picks": draft.blue_picks,
            "red_picks": draft.red_picks,
            "recipients": recipients,
        })
        await DraftConfirmationService().transition_if_ready(match_id)
        await self._schedule_bot_confirmation(match_id)

    async def _activate_timer_task(self, match_id: int) -> None:
        """Liga timer e autoacao de bot sem resetar timestamps persistidos."""
        await self._cancel_bot_action(match_id)
        timer_task = asyncio.create_task(self._timer_task(match_id))
        self._active_timers[match_id] = timer_task
        await self._schedule_bot_action(match_id)
    
    async def _start_timer(self, match_id: int) -> None:
        """
        Inicia timer para ação atual.
        
        CRÍTICO: Atualiza timer_started_at e agenda bot action.
        """
        draft = await state_manager.get_draft_state(match_id)
        if not draft:
            return
        
        # CRÍTICO: Atualiza timestamp do timer
        now = _utcnow()
        draft.timer_started_at = now
        draft.current_action_started_at = now

        await self._activate_timer_task(match_id)
    
    async def _restart_timer(self, match_id: int) -> None:
        """
        Reinicia timer para próxima ação.
        
        CRÍTICO: Cancela timer anterior e bot action, depois inicia novo timer.
        """
        # Cancela timer anterior
        if match_id in self._active_timers:
            old_timer = self._active_timers.pop(match_id, None)
            if old_timer:
                old_timer.cancel()
                with suppress(asyncio.CancelledError):
                    await old_timer
        
        # Cancela bot action pendente (se houver)
        await self._cancel_bot_action(match_id)
        
        # CRÍTICO: Atualiza timer_started_at no draft state antes de iniciar
        draft = await state_manager.get_draft_state(match_id)
        if draft:
            now = _utcnow()
            draft.timer_started_at = now
            draft.current_action_started_at = now
        
        # Inicia novo timer
        await self._start_timer(match_id)
        
        
        logger.debug(f"[Draft] Timer reiniciado para match {match_id}, action_index={draft.current_action_index if draft else 'N/A'}")
    
    async def _timer_task(self, match_id: int) -> None:
        """
        Task que gerencia o timer do draft.
        
        CRÍTICO: Verifica se ainda é a mesma ação antes de cada broadcast
        para evitar timer desincronizado após restart.
        """
        try:
            initial_action_index = None
            recipients = await self._get_event_recipients(match_id)
            
            # CRÍTICO: Usar timer_remaining calculado do DraftState para garantir sincronização
            # Broadcast a cada segundo usando timer_remaining calculado
            while True:
                # CRÍTICO: Verifica se ainda é a mesma ação (pode ter mudado após restart)
                draft = await state_manager.get_draft_state(match_id)
                if not draft:
                    return
                
                # Se é a primeira iteração, salva action_index inicial
                if initial_action_index is None:
                    initial_action_index = draft.current_action_index
                
                # Se action_index mudou, cancela timer (foi resetado)
                if draft.current_action_index != initial_action_index:
                    logger.debug(
                        f"[Draft] Timer cancelado: action_index mudou "
                        f"{initial_action_index} -> {draft.current_action_index}"
                    )
                    return
                
                # CRÍTICO: Usar timer_remaining calculado do DraftState (@property)
                remaining = draft.timer_remaining
                
                # Se timer expirou, sair do loop
                if remaining <= 0:
                    break
                
                # Publica timer atualizado
                await event_bus.publish("draft.timer", {
                    "match_id": match_id,
                    "matchId": match_id,
                    "seconds": remaining,
                    "timeRemaining": remaining,
                    "action_index": draft.current_action_index,
                    "recipients": recipients,
                })
                
                await asyncio.sleep(1)
            
            # Timer expirou - verifica novamente se ainda é a mesma ação
            draft = await state_manager.get_draft_state(match_id)
            if draft and draft.current_action_index == initial_action_index:
                # Auto-pick apenas se ainda for a mesma ação
                await self.auto_pick_random(match_id)
            
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.error(f"[Draft] Erro no timer task: {e}", exc_info=True)
            await event_bus.publish("draft.error", {
                "match_id": match_id,
                "matchId": match_id,
                "error": str(e),
                "recipients": await self._get_event_recipients(match_id),
            })

    async def _cancel_bot_action(self, match_id: int) -> None:
        """Cancela ação automática de bot pendente (se existir)."""
        task = self._active_bot_actions.pop(match_id, None)
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    async def _cancel_bot_confirmation(self, match_id: int) -> None:
        """Cancela auto-confirmacao de bots pendente (se existir)."""
        task = self._active_bot_confirmations.pop(match_id, None)
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    async def _schedule_bot_confirmation(self, match_id: int) -> None:
        """Agenda a auto-confirmacao final de bots quando o draft termina."""
        from app.application.services.draft_confirmation_service import (
            DraftConfirmationService,
        )

        confirmation_service = DraftConfirmationService()
        pending_bots = await confirmation_service.get_pending_bot_confirmations(match_id)
        if not pending_bots:
            return

        async def _run_auto_confirmation() -> None:
            try:
                await confirmation_service.auto_confirm_bots(match_id, delay_seconds=0.2)
            finally:
                self._active_bot_confirmations.pop(match_id, None)

        task = asyncio.create_task(_run_auto_confirmation())
        self._active_bot_confirmations[match_id] = task

    async def _schedule_bot_action(self, match_id: int) -> None:
        """Agenda ação automática para bots após pequeno delay."""
        draft = await state_manager.get_draft_state(match_id)
        if not draft or draft.is_complete:
            return

        current_player = await self._get_current_player_from_persistence(
            match_id,
            action_index=draft.current_action_index,
        )
        if not current_player:
            logger.info(
                "[Draft] Bot auto-ação ignorada: sem currentPlayer. match_id=%s action_index=%s",
                match_id,
                draft.current_action_index,
            )
            return

        if not self._is_bot_player(current_player):
            logger.info(
                "[Draft] Bot auto-ação ignorada: jogador humano. match_id=%s player=%s",
                match_id,
                current_player,
            )
            return

        # #region agent log
        try:
            # Pequena instrumentação para entender agendamentos de bot
            import json, time
            from pathlib import Path

            log_path = Path("d:/lol-fazenda-inhouse/.cursor/debug.log")
            payload = {
                "sessionId": "debug-session",
                "runId": "pre-fix",
                "hypothesisId": "H1",
                "location": "draft_service.py:_schedule_bot_action",
                "message": "schedule_bot_action",
                "data": {
                    "match_id": match_id,
                    "action_index": draft.current_action_index,
                    "current_player": current_player,
                    "phase": getattr(draft, "phase", None),
                },
                "timestamp": int(time.time() * 1000),
            }
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with log_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(payload, ensure_ascii=False) + "\n")
        except Exception:
            # Instrumentação não deve quebrar fluxo principal
            pass
        # #endregion agent log

        delay_seconds = max(0, int(getattr(settings, "DRAFT_BOT_ACTION_DELAY_SECONDS", 3)))
        action_index = draft.current_action_index
        logger.info(
            "[Draft] Bot auto-ação agendada. match_id=%s action_index=%s player=%s delay=%ss",
            match_id,
            action_index,
            current_player,
            delay_seconds,
        )
        self._active_bot_actions[match_id] = asyncio.create_task(
            self._delayed_bot_action(match_id, action_index, current_player, delay_seconds)
        )

    async def _delayed_bot_action(
        self,
        match_id: int,
        action_index: int,
        summoner_name: str,
        delay_seconds: int,
    ) -> None:
        """Executa a ação automática do bot após o delay."""
        try:
            await asyncio.sleep(delay_seconds)

            # #region agent log
            try:
                import json, time
                from pathlib import Path

                log_path = Path("d:/lol-fazenda-inhouse/.cursor/debug.log")
                payload = {
                    "sessionId": "debug-session",
                    "runId": "pre-fix",
                    "hypothesisId": "H2",
                    "location": "draft_service.py:_delayed_bot_action",
                    "message": "before_should_execute_bot_action",
                    "data": {
                        "match_id": match_id,
                        "action_index": action_index,
                        "summoner_name": summoner_name,
                        "delay_seconds": delay_seconds,
                    },
                    "timestamp": int(time.time() * 1000),
                }
                log_path.parent.mkdir(parents=True, exist_ok=True)
                with log_path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(payload, ensure_ascii=False) + "\n")
            except Exception:
                pass
            # #endregion agent log

            if not await self._should_execute_bot_action(match_id, action_index, summoner_name):
                logger.info(
                    "[Draft] Bot auto-ação cancelada: turno mudou. match_id=%s action_index=%s player=%s",
                    match_id,
                    action_index,
                    summoner_name,
                )
                return

            # CRÍTICO: Busca draft atualizado do banco para garantir que unavailable_champions está correto
            draft = await state_manager.get_draft_state(match_id)
            if not draft:
                logger.warning(f"[Draft] Draft state não encontrado para match {match_id}")
                return
            
            # CRÍTICO: Atualiza unavailable_champions do banco ANTES de escolher campeão
            # Isso garante que temos a lista mais atualizada de campeões banidos/pickados
            await self._sync_unavailable_champions_from_db(match_id, draft)
            
            
            # Log para debug
            logger.debug(
                f"[Draft] Bot escolhendo campeão: match_id={match_id} "
                f"action_index={action_index} unavailable={len(draft.unavailable_champions)}"
            )

            current_slot = DRAFT_ORDER[action_index]
            
            # CRÍTICO: Escolher campeão disponível com retry logic
            # Sincroniza ANTES de escolher para garantir estado atualizado
            max_retries = 3
            retry_count = 0
            champion = None
            
            while retry_count < max_retries:
                # CRÍTICO: Buscar draft state atualizado do state_manager a cada tentativa
                draft = await state_manager.get_draft_state(match_id)
                if not draft:
                    logger.warning(f"[Draft] Draft state não encontrado para match {match_id}")
                    break
                
                # CRÍTICO: Sincronizar unavailable_champions do banco ANTES de escolher
                await self._sync_unavailable_champions_from_db(match_id, draft)
                
                # Escolher campeão disponível
                champion = self._get_random_available_champion(draft)
                
                # Verificar se campeão escolhido está realmente disponível
                # CRÍTICO: Recalcular unavailable_champions para garantir que está atualizado
                unavailable_set = draft.unavailable_champions
                champion_id = champion.get("id") if champion else None
                
                
                if champion and champion_id not in unavailable_set:
                    # Campeão válido encontrado!
                    break
                
                # Campeão não disponível, tentar novamente
                logger.debug(
                    f"[Draft] Campeão {champion.get('id') if champion else 'None'} não disponível, "
                    f"tentando novamente ({retry_count + 1}/{max_retries})"
                )
                retry_count += 1
            
            if not draft:
                return
            if not champion or champion.get("id") in draft.unavailable_champions:
                logger.error(
                    "[Draft] Nenhum campeão disponível para bot após %d tentativas. match_id=%s action_index=%s player=%s unavailable=%s champion_chosen=%s",
                    max_retries,
                    match_id,
                    action_index,
                    summoner_name,
                    list(draft.unavailable_champions)[:10],
                    champion.get("id") if champion else None
                )
                return
            
            
            logger.info(
                "[Draft] Bot auto-ação executando. match_id=%s action_index=%s player=%s champion_id=%s champion_name=%s",
                match_id,
                action_index,
                summoner_name,
                champion.get("id"),
                champion.get("name"),
            )
            await self.process_action(
                match_id=match_id,
                summoner_name=summoner_name,
                action_type=current_slot.action_type,
                champion_id=champion["id"],
                champion_name=champion.get("name"),
                _bypass_session_check=True,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning(f"Falha ao executar ação automática do bot: {exc}", exc_info=True)

    async def _should_execute_bot_action(
        self,
        match_id: int,
        action_index: int,
        summoner_name: str,
    ) -> bool:
        """Verifica se ainda é turno do bot antes de executar a ação."""
        draft = await state_manager.get_draft_state(match_id)
        result = True

        if not draft or draft.is_complete:
            result = False
        elif draft.current_action_index != action_index:
            result = False
        else:
            latest_player = await self._get_current_player_from_persistence(
                match_id,
                action_index=action_index,
            )
            if latest_player and latest_player != summoner_name:
                result = False

        # #region agent log
        try:
            import json, time
            from pathlib import Path

            log_path = Path("d:/lol-fazenda-inhouse/.cursor/debug.log")
            payload = {
                "sessionId": "debug-session",
                "runId": "pre-fix",
                "hypothesisId": "H3",
                "location": "draft_service.py:_should_execute_bot_action",
                "message": "should_execute_bot_action_result",
                "data": {
                    "match_id": match_id,
                    "expected_action_index": action_index,
                    "draft_current_action_index": getattr(draft, "current_action_index", None) if draft else None,
                    "summoner_name": summoner_name,
                    "latest_player": latest_player if 'latest_player' in locals() else None,
                    "result": result,
                },
                "timestamp": int(time.time() * 1000),
            }
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with log_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(payload, ensure_ascii=False) + "\n")
        except Exception:
            pass
        # #endregion agent log

        return result

    async def _get_current_player_from_persistence(
        self,
        match_id: int,
        action_index: Optional[int] = None,
    ) -> Optional[str]:
        """Busca o jogador atual usando pick_ban_data persistido."""
        try:
            async with AsyncSessionLocal() as session:
                persistence_service = DraftPersistenceService(session)
                pick_ban_data = await persistence_service.get_pick_ban_data(match_id)
                if not pick_ban_data:
                    return None
                current_player = pick_ban_data.get("currentPlayer")
                if current_player:
                    return current_player

                if action_index is None:
                    return None

                return self._resolve_player_from_pick_ban_data(
                    pick_ban_data,
                    action_index,
                )
        except Exception:
            return None

    def _resolve_player_from_pick_ban_data(
        self,
        pick_ban_data: dict[str, Any],
        action_index: int,
    ) -> Optional[str]:
        """Resolve o jogador esperado para uma ação com base no pick_ban_data."""
        actions = pick_ban_data.get("actions") or []
        for action in actions:
            if action.get("index") == action_index:
                player = action.get("byPlayer")
                if player:
                    return player

        if action_index >= len(DRAFT_SEQUENCE):
            return None

        seq = DRAFT_SEQUENCE[action_index]
        team_key = "blue" if seq.get("team") == 1 else "red"
        team_players = (
            pick_ban_data.get("teams", {})
            .get(team_key, {})
            .get("players", [])
        )
        lane_index = DRAFT_PLAYER_MAPPING[action_index]
        if 0 <= lane_index < len(team_players):
            return team_players[lane_index].get("summonerName")
        return None

    def _is_bot_player(self, summoner_name: str) -> bool:
        """Detecta bot pelo nome do invocador."""
        lower_name = summoner_name.lower()
        bot_patterns = ["bot", "ai", "computer", "test"]
        return any(pattern in lower_name for pattern in bot_patterns)
    
    async def _sync_unavailable_champions_from_db(self, match_id: int, draft: DraftState) -> None:
        """
        Sincroniza unavailable_champions do banco de dados.
        
        CRÍTICO: unavailable_champions é uma propriedade calculada (@property),
        então precisamos atualizar blue_bans, red_bans, blue_picks e red_picks diretamente.
        """
        try:
            from app.infrastructure.database.session import AsyncSessionLocal
            from app.application.services.draft_persistence_service import DraftPersistenceService
            
            async with AsyncSessionLocal() as session:
                persistence_service = DraftPersistenceService(session)
                pick_ban_data = await persistence_service.get_pick_ban_data(match_id)
                
                if pick_ban_data:
                    # CRÍTICO: unavailable_champions é calculado de blue_bans + red_bans + picks
                    # Então precisamos atualizar essas listas diretamente
                    
                    # CRÍTICO: Sincroniza bans do banco
                    # Usa allBans que já contém todos os bans feitos até agora
                    blue_bans_db = pick_ban_data.get("teams", {}).get("blue", {}).get("allBans", [])
                    red_bans_db = pick_ban_data.get("teams", {}).get("red", {}).get("allBans", [])
                    
                    # CRÍTICO: Limpa e atualiza bans (garante sincronização completa)
                    draft.blue_bans.clear()
                    draft.blue_bans.extend([b for b in blue_bans_db if b])
                    draft.red_bans.clear()
                    draft.red_bans.extend([b for b in red_bans_db if b])
                    
                    # CRÍTICO: Sincroniza picks do banco
                    # Usa allPicks que já contém todos os picks feitos até agora
                    blue_players = pick_ban_data.get("teams", {}).get("blue", {}).get("players", [])
                    red_players = pick_ban_data.get("teams", {}).get("red", {}).get("players", [])
                    
                    # CRÍTICO: Limpa picks e atualiza do banco
                    draft.blue_picks.clear()
                    for player in blue_players:
                        champion_id = player.get("championId") or player.get("champion_id")
                        summoner_name = player.get("summonerName") or player.get("summoner_name")
                        if champion_id and summoner_name:
                            draft.blue_picks[summoner_name] = champion_id
                    
                    draft.red_picks.clear()
                    for player in red_players:
                        champion_id = player.get("championId") or player.get("champion_id")
                        summoner_name = player.get("summonerName") or player.get("summoner_name")
                        if champion_id and summoner_name:
                            draft.red_picks[summoner_name] = champion_id
                    
                    logger.debug(
                        f"[Draft] Sincronizado unavailable_champions: "
                        f"bans={len(draft.blue_bans + draft.red_bans)} "
                        f"picks={len(draft.blue_picks) + len(draft.red_picks)}"
                    )
        except Exception as e:
            logger.warning(f"[Draft] Erro ao sincronizar unavailable_champions: {e}", exc_info=True)
    
    def _get_random_available_champion(self, draft: DraftState) -> dict:
        """Retorna um campeão aleatório disponível."""
        
        if not self._all_champions:
            # Fallback extremo
            return {"id": 1, "name": "Annie"}
        
        available = [
            c for c in self._all_champions
            if c.get("id") not in draft.unavailable_champions
        ]
        
        
        if not available:
            logger.warning(
                f"[Draft] Nenhum campeão disponível! unavailable_champions={list(draft.unavailable_champions)[:10]}..."
            )
            # Fallback extremo - nunca deve acontecer
            return {"id": 1, "name": "Annie"}
        
        chosen = random.choice(available)
        
        
        return chosen

    async def _get_event_recipients(self, match_id: int) -> list[str]:
        """Resolve os destinatarios do draft para entrega via gRPC/Electron."""
        try:
            async with AsyncSessionLocal() as session:
                persistence_service = DraftPersistenceService(session)
                pick_ban_data = await persistence_service.get_pick_ban_data(match_id)
                if pick_ban_data:
                    recipients = build_recipients_from_pick_ban_data(pick_ban_data)
                    if recipients:
                        return recipients
        except Exception:
            logger.debug(
                "[Draft] Falha ao montar recipients via pick_ban_data. match_id=%s",
                match_id,
                exc_info=True,
            )

        draft = await state_manager.get_draft_state(match_id)
        if not draft:
            return []

        recipients: list[str] = []
        recipients.extend(draft.blue_team.keys())
        recipients.extend(draft.red_team.keys())
        return recipients

    def _build_teams_from_pick_ban_data(
        self,
        pick_ban_data: dict[str, Any],
    ) -> tuple[dict[str, Lane], dict[str, Lane]]:
        """Extrai os times e lanes persistidos do snapshot unificado."""
        teams = pick_ban_data.get("teams")
        if not isinstance(teams, dict):
            return {}, {}

        blue_team = self._extract_team_lanes(teams.get("blue"))
        red_team = self._extract_team_lanes(teams.get("red"))
        return blue_team, red_team

    def _extract_team_lanes(self, team_entry: Any) -> dict[str, Lane]:
        """Converte players persistidos em mapa `summoner -> lane`."""
        if not isinstance(team_entry, dict):
            return {}

        players = team_entry.get("players")
        if not isinstance(players, list):
            return {}

        team: dict[str, Lane] = {}
        for player in players:
            if not isinstance(player, dict):
                continue
            summoner_name = str(
                player.get("summonerName") or player.get("summoner_name") or ""
            ).strip()
            if not summoner_name:
                continue
            lane_value = player.get("assignedLane") or player.get("assigned_lane")
            team[summoner_name] = self._normalize_lane(lane_value)
        return team

    def _hydrate_picks_and_bans(
        self,
        draft: DraftState,
        pick_ban_data: dict[str, Any],
    ) -> None:
        """Restaura bans e picks completos a partir do snapshot persistido."""
        teams = pick_ban_data.get("teams")
        if not isinstance(teams, dict):
            return

        draft.blue_bans = self._coerce_int_list(
            teams.get("blue", {}).get("allBans") if isinstance(teams.get("blue"), dict) else []
        )
        draft.red_bans = self._coerce_int_list(
            teams.get("red", {}).get("allBans") if isinstance(teams.get("red"), dict) else []
        )

        for team_side, team_players in (
            (draft.blue_team, teams.get("blue", {}).get("players") if isinstance(teams.get("blue"), dict) else []),
            (draft.red_team, teams.get("red", {}).get("players") if isinstance(teams.get("red"), dict) else []),
        ):
            if not isinstance(team_players, list):
                continue
            for player in team_players:
                if not isinstance(player, dict):
                    continue
                summoner_name = str(
                    player.get("summonerName") or player.get("summoner_name") or ""
                ).strip()
                if not summoner_name or summoner_name not in team_side:
                    continue
                champion_id = self._coerce_optional_int(
                    player.get("championId") or player.get("champion_id"),
                    None,
                )
                champion_name = player.get("championName") or player.get("champion_name")
                if champion_id is None:
                    continue
                team_side[summoner_name].champion_id = champion_id
                team_side[summoner_name].champion_name = (
                    str(champion_name) if champion_name is not None else None
                )
                target_picks = (
                    draft.blue_picks if team_side is draft.blue_team else draft.red_picks
                )
                target_picks[summoner_name] = champion_id

    def _resolve_current_action_index(self, pick_ban_data: dict[str, Any]) -> int:
        """Resolve o ponteiro atual do draft a partir do snapshot persistido."""
        for candidate in (
            pick_ban_data.get("currentIndex"),
            pick_ban_data.get("currentAction"),
        ):
            value = self._coerce_optional_int(candidate, None)
            if value is not None:
                return max(0, min(value, self.TOTAL_ACTIONS))
        return 0

    def _normalize_lane(self, value: Any) -> Lane:
        """Normaliza lanes persistidas no formato aceito pelo dominio."""
        lane = str(value or Lane.FILL.value).strip().lower()
        if lane == "bot":
            lane = Lane.ADC.value
        try:
            return Lane(lane)
        except ValueError:
            return Lane.FILL

    def _coerce_int_list(self, value: Any) -> list[int]:
        """Converte arrays heterogeneos em lista de inteiros validos."""
        if not isinstance(value, list):
            return []

        result: list[int] = []
        for entry in value:
            resolved = self._coerce_optional_int(entry, None)
            if resolved is not None:
                result.append(resolved)
        return result

    def _coerce_optional_int(
        self,
        value: Any,
        default: Optional[int],
    ) -> Optional[int]:
        """Converte ints numericos persistidos em valor utilitario."""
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

    def _coerce_optional_datetime(self, value: Any) -> Optional[datetime]:
        """Converte timestamps persistidos para datetime UTC."""
        if isinstance(value, datetime):
            return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        if isinstance(value, bool):
            return None
        if isinstance(value, (int, float)):
            timestamp = float(value)
        elif isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return None
            try:
                timestamp = float(stripped)
            except ValueError:
                return None
        else:
            return None

        if timestamp > 1_000_000_000_000:
            timestamp /= 1000
        return datetime.fromtimestamp(timestamp, tz=timezone.utc)

    async def _get_pick_ban_data_snapshot(self, match_id: int) -> dict[str, Any]:
        """Busca snapshot persistido do draft para montar payload compatível com o frontend."""
        try:
            async with AsyncSessionLocal() as session:
                persistence_service = DraftPersistenceService(session)
                pick_ban_data = await persistence_service.get_pick_ban_data(match_id)
                if isinstance(pick_ban_data, dict):
                    return deepcopy(pick_ban_data)
        except Exception:
            logger.debug(
                "[Draft] Falha ao carregar pick_ban_data para evento. match_id=%s",
                match_id,
                exc_info=True,
            )
        return {}

    def _serialize_draft_state(self, state: DraftStateResponse) -> dict[str, Any]:
        """Serializa DraftStateResponse para dict JSON-safe."""
        return {
            "matchId": state.match_id,
            "match_id": state.match_id,
            "phase": state.phase.value if hasattr(state.phase, "value") else state.phase,
            "currentTeam": self._serialize_team_side(state.current_team),
            "currentAction": state.current_action_index,
            "currentActionIndex": state.current_action_index,
            "currentIndex": state.current_action_index,
            "currentActionType": (
                state.current_action_type.value
                if hasattr(state.current_action_type, "value")
                else state.current_action_type
            ),
            "timeRemaining": state.timer_seconds,
            "timerSeconds": state.timer_seconds,
            "blueBans": list(state.blue_bans),
            "redBans": list(state.red_bans),
            "bluePicks": deepcopy(state.blue_picks),
            "redPicks": deepcopy(state.red_picks),
            "unavailableChampions": list(state.unavailable_champions),
            "isComplete": state.is_complete,
            "currentPickOrder": deepcopy(state.current_pick_order),
        }

    async def _build_draft_event_payload(
        self,
        match_id: int,
        state: DraftStateResponse,
    ) -> dict[str, Any]:
        """Monta payload de draft achatado e compatível com Angular/Electron."""
        payload = await self._get_pick_ban_data_snapshot(match_id)
        serialized_state = self._serialize_draft_state(state)
        payload.update(serialized_state)
        payload.setdefault("status", "draft")
        payload.setdefault("phase", "draft")
        payload.setdefault("id", match_id)
        payload.setdefault("matchId", match_id)

        teams = payload.get("teams") or {}
        if teams and (teams.get("blue") or teams.get("red")):
            payload.setdefault("team1", deepcopy(teams.get("blue", {}).get("players", [])))
            payload.setdefault("team2", deepcopy(teams.get("red", {}).get("players", [])))

        payload["state"] = serialized_state
        return payload

    def _serialize_team_side(self, value: TeamSide | Any) -> Any:
        """Converte TeamSide do dominio para o formato esperado pelo frontend."""
        if value == TeamSide.BLUE or getattr(value, "value", None) == TeamSide.BLUE:
            return "blue"
        if value == TeamSide.RED or getattr(value, "value", None) == TeamSide.RED:
            return "red"
        if hasattr(value, "value"):
            return value.value
        return value

    def _build_active_draft_summary(self, draft: DraftState) -> dict:
        """Monta resumo de draft ativo para tarefas de timeout."""
        current_slot = (
            DRAFT_ORDER[draft.current_action_index]
            if draft.current_action_index < self.TOTAL_ACTIONS
            else None
        )
        if current_slot:
            action_info = {
                "type": current_slot.action_type.value,
                "team": current_slot.team.value,
                "started_at": draft.current_action_started_at,
            }
        else:
            action_info = {}

        return {
            "match_id": draft.match_id,
            "current_action": action_info,
        }
    
    def _format_picks(
        self,
        team_players: dict[str, DraftPlayerState],
        picks: dict[str, int],
    ) -> list[dict[str, Any]]:
        """Formata picks para resposta da API."""
        result = []
        for summoner_name, player in team_players.items():
            result.append({
                "summoner_name": summoner_name,
                "lane": player.lane.value if player.lane else None,
                "champion_id": picks.get(summoner_name),
                "champion_name": player.champion_name,
                "has_picked": summoner_name in picks,
            })
        return result
    
    async def _broadcast_draft_update(
        self,
        match_id: int,
        event_type: str,
    ) -> None:
        """
        Envia atualização de draft via WebSocket.
        
        CRÍTICO: Publica evento no event_bus que será capturado pelo event_bridge
        e enviado via WebSocket para o frontend.
        """
        
        logger.info(
            f"[Draft] _broadcast_draft_update: match_id={match_id} event_type={event_type} "
            f"event_name=draft.{event_type}"
        )
        
        state = await self.get_draft_state(match_id)
        if not state:
            logger.warning(f"[Draft] _broadcast_draft_update: draft state não encontrado para match_id={match_id}")
            return
        
        event_name = f"draft.{event_type}"
        recipients = await self._get_event_recipients(match_id)
        event_data = await self._build_draft_event_payload(match_id, state)
        event_data["recipients"] = recipients
        
        logger.info(
            f"[Draft] _broadcast_draft_update: publicando evento '{event_name}' "
            f"para match_id={match_id}"
        )
        
        await event_bus.publish(event_name, event_data)
        
        logger.info(
            f"[Draft] _broadcast_draft_update: evento '{event_name}' publicado com sucesso "
            f"para match_id={match_id}"
        )
        


# Factory function para dependency injection
_draft_service: Optional[DraftService] = None


def get_draft_service() -> DraftService:
    """Retorna instância singleton do DraftService."""
    global _draft_service
    if _draft_service is None:
        _draft_service = DraftService()
    return _draft_service
