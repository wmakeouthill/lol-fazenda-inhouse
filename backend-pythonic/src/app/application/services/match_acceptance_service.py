"""
Match Acceptance Service

Serviço de gerenciamento da aceitação de partidas.
Controla o fluxo de aceitar/recusar quando uma partida é encontrada.
"""

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional, cast

from app.domain.bots import is_system_bot
from app.domain.names import stored_name
from app.domain.enums.lane import Lane
from app.domain.enums.match_status import MatchStatus
from app.domain.exceptions import (
    MatchNotFoundError,
    PlayerNotInMatchError,
    AcceptanceExpiredError,
    AcceptanceAlreadyProcessedError,
)
from app.infrastructure.cache.state_manager import (
    AcceptanceState,
    state_manager,
)
from app.infrastructure.cache.concurrency import (
    DistributedLock,
    event_bus,
    match_stage_lock,
)
from app.infrastructure.config.settings import settings
from sqlalchemy.exc import IntegrityError
from sqlalchemy import select
from sqlalchemy.engine import CursorResult


logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class AcceptanceResult:
    """Resultado de uma ação de aceitação."""
    
    success: bool
    match_id: int
    summoner_name: str
    action: str  # "accepted" | "declined"
    accepted_count: int
    total_count: int
    pending_players: list[str]
    all_accepted: bool
    any_declined: bool
    error: Optional[str] = None


@dataclass
class AcceptanceStatus:
    """Status atual da aceitação."""
    
    match_id: int
    players: dict[str, Optional[bool]]
    accepted_count: int
    declined_count: int
    pending_count: int
    total_count: int
    is_complete: bool
    is_expired: bool
    seconds_remaining: int


class MatchAcceptanceService:
    """
    Serviço de aceitação de partidas.
    
    Responsabilidades:
    - Criar sessão de aceitação quando match é encontrada
    - Processar aceitações/recusas
    - Gerenciar timeout (30s por padrão)
    - Auto-accept para bots (se configurado)
    - Notificar via WebSocket
    """
    
    DEFAULT_TIMEOUT_SECONDS = 30
    
    def __init__(
        self,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
        auto_accept_bots: bool = False,
    ):
        self._timeout_seconds = timeout_seconds
        self._auto_accept_bots = auto_accept_bots
        self._active_timers: dict[int, asyncio.Task] = {}
        self._background_tasks: set[asyncio.Task] = set()
        self._lock = asyncio.Lock()

    @property
    def default_timeout_seconds(self) -> int:
        """Expõe o timeout padrão para fluxos de recuperação."""
        return self._timeout_seconds
    
    async def create_acceptance(
        self,
        match_id: int,
        player_names: list[str],
        timeout_seconds: Optional[int] = None,
        player_session_ids: Optional[dict[str, str]] = None,
    ) -> AcceptanceState:
        """
        Cria sessão de aceitação para uma partida.
        
        Args:
            match_id: ID da partida
            player_names: Lista de jogadores que devem aceitar
            timeout_seconds: Timeout customizado (opcional)
        
        Returns:
            Estado inicial da aceitação
        """
        timeout = timeout_seconds or self._timeout_seconds
        
        # Cria estado
        state = await state_manager.create_acceptance(
            match_id=match_id,
            player_names=player_names,
            timeout_seconds=timeout,
            player_session_ids=player_session_ids,
        )
        
        try:
            await self._announce_match_found(
                match_id, player_names, timeout, player_session_ids
            )
        finally:
            # liga mesmo que o aviso falhe: sem ele a partida nunca venceria
            self._start_timer(match_id, timeout)

        self._schedule_bot_accepts(match_id, player_names)
        
        return state

    async def _announce_match_found(
        self,
        match_id: int,
        player_names: list[str],
        timeout_seconds: int,
        player_session_ids: Optional[dict[str, str]],
    ) -> None:
        payload = await self._build_match_found_payload(
            match_id=match_id,
            player_names=player_names,
            timeout_seconds=timeout_seconds,
            player_session_ids=player_session_ids,
        )

        # CRÍTICO: dispara os dois caminhos ao mesmo tempo para todos os 10 jogadores.
        await asyncio.gather(
            self._notify_match_found(player_names, payload),
            event_bus.publish("match.found", payload),
        )

    def is_live(self, match_id: int) -> bool:
        """A partida em aceite tem um cronômetro andando."""
        timer = self._active_timers.get(match_id)
        return timer is not None and not timer.done()

    async def restore_session(
        self,
        match_id: int,
        player_names: list[str],
        player_statuses: Optional[dict[str, Optional[bool]]] = None,
        started_at: Optional[datetime] = None,
        timeout_seconds: Optional[int] = None,
        player_session_ids: Optional[dict[str, str]] = None,
        version: int = 0,
        announce_if_new: bool = False,
    ) -> str:
        """
        Reconstroi sessao de aceitacao em memoria a partir do estado persistido.

        Nao reenfileira `match_found`; apenas religa timer ou reconcilia o estado
        terminal que ficou salvo no banco apos um restart.
        """
        timeout = timeout_seconds or self._timeout_seconds
        normalized_started_at = started_at or _utcnow()
        if normalized_started_at.tzinfo is None:
            normalized_started_at = normalized_started_at.replace(tzinfo=timezone.utc)

        outcome = "restored"
        declined_by: Optional[str] = None

        async with self._lock:
            self._stop_timer(match_id)

            nunca_avisada = await state_manager.get_acceptance_state(match_id) is None
            await state_manager.remove_acceptance(match_id)
            state = await state_manager.create_acceptance(
                match_id=match_id,
                player_names=player_names,
                timeout_seconds=timeout,
                player_session_ids=player_session_ids,
            )
            state.started_at = normalized_started_at
            state.version = version

            for player_name, accepted in (player_statuses or {}).items():
                if player_name in state.players:
                    state.players[player_name] = accepted

            if state.all_accepted:
                outcome = "completed"
            elif state.any_declined:
                outcome = "declined"
                declined_by = next(
                    (
                        player_name
                        for player_name, accepted in state.players.items()
                        if accepted is False
                    ),
                    None,
                )
            elif state.is_expired:
                outcome = "timed_out"
            else:
                elapsed = (_utcnow() - state.started_at).total_seconds()
                remaining_seconds = max(1, int(state.timeout_seconds - elapsed))
                self._start_timer(match_id, remaining_seconds)

        if outcome == "completed":
            await self._complete_acceptance(match_id, success=True)
        elif outcome == "declined":
            await self._complete_acceptance(
                match_id,
                success=False,
                declined_by=declined_by,
            )
        elif outcome == "timed_out":
            await self._handle_timeout(match_id)
        else:
            if announce_if_new and nunca_avisada:
                await self._announce_match_found(
                    match_id, player_names, timeout, player_session_ids
                )
            self._schedule_bot_accepts(
                match_id, [n for n, ok in state.players.items() if ok is None]
            )

        return outcome
    
    async def accept(
        self,
        match_id: int,
        summoner_name: str,
        custom_session_id: Optional[str] = None,
        _internal: bool = False,
    ) -> AcceptanceResult:
        """
        Registra aceitação de um jogador.

        `_internal` é só do servidor, para aceitar pelos bots.
        
        Args:
            match_id: ID da partida
            summoner_name: Nome do jogador
        
        Returns:
            Resultado da aceitação
        """

        async with self._lock:
            state = await state_manager.get_acceptance_state(match_id)
            if not state:
                raise MatchNotFoundError(match_id)
            
            # Validações
            if not state:
                raise MatchNotFoundError(match_id)
            
            gravado = stored_name(state.players, summoner_name)
            if gravado is None:
                raise PlayerNotInMatchError(summoner_name, match_id)
            summoner_name = gravado
            self._ensure_acceptance_session_owner(
                state,
                match_id,
                summoner_name,
                custom_session_id,
                internal=_internal,
            )
            
            if state.is_expired:
                raise AcceptanceExpiredError(match_id)
            
            current_status = state.players[summoner_name]
            if current_status is not None:
                raise AcceptanceAlreadyProcessedError(
                    summoner_name, 
                    "accepted" if current_status else "declined"
                )
            
            # Registra aceitação no banco (fonte de verdade)
            version = await self._record_acceptance(match_id, summoner_name, accepted=True)

            # Registra aceitação em memória
            await state_manager.accept_match(match_id, summoner_name)
            
            # Atualiza estado local
            state = await state_manager.get_acceptance_state(match_id)
            if not state:
                raise MatchNotFoundError(match_id)
            state.version = version
            
            # Calcula status
            accepted_count = sum(1 for v in state.players.values() if v is True)
            total_count = len(state.players)
            pending = state.pending_players
            
            result = AcceptanceResult(
                success=True,
                match_id=match_id,
                summoner_name=summoner_name,
                action="accepted",
                accepted_count=accepted_count,
                total_count=total_count,
                pending_players=pending,
                all_accepted=state.all_accepted,
                any_declined=state.any_declined,
            )

            
            # CRÍTICO: Notifica atualização de aceitação IMEDIATAMENTE (em tempo real)
            # Isso garante que cada aceitação seja propagada individualmente
            await event_bus.publish("match.player_accepted", {
                "match_id": match_id,
                "summoner_name": summoner_name,
                "accepted_count": accepted_count,
                "total_count": total_count,
                "all_accepted": state.all_accepted,
                "customSessionId": custom_session_id,
                "version": version,
            })
            
            logger.info(
                f"[Acceptance] ✅ {summoner_name} aceitou match {match_id} "
                f"({accepted_count}/{total_count}) - propagando em tempo real"
            )
            
            # Se todos aceitaram, finaliza (FORA do lock para evitar deadlock)
            if state.all_accepted:
                # IMPORTANTE: Aguarda sair do lock antes de completar
                # para evitar deadlock com outros locks (banco, draft, etc)
                task = asyncio.create_task(self._complete_acceptance(match_id, success=True))
                # o event loop só guarda referência fraca da task
                self._background_tasks.add(task)
                task.add_done_callback(self._background_tasks.discard)
            
            return result
    
    async def decline(
        self,
        match_id: int,
        summoner_name: str,
        custom_session_id: Optional[str] = None,
    ) -> AcceptanceResult:
        """
        Registra recusa de um jogador.
        
        Args:
            match_id: ID da partida
            summoner_name: Nome do jogador
        
        Returns:
            Resultado da recusa
        """
        async with self._lock:
            state = await state_manager.get_acceptance_state(match_id)
            
            # Validações
            if not state:
                raise MatchNotFoundError(match_id)
            
            gravado = stored_name(state.players, summoner_name)
            if gravado is None:
                raise PlayerNotInMatchError(summoner_name, match_id)
            summoner_name = gravado
            self._ensure_acceptance_session_owner(
                state,
                match_id,
                summoner_name,
                custom_session_id,
            )
            
            if state.is_expired:
                raise AcceptanceExpiredError(match_id)
            
            current_status = state.players[summoner_name]
            if current_status is not None:
                raise AcceptanceAlreadyProcessedError(
                    summoner_name,
                    "accepted" if current_status else "declined"
                )
            
            # Registra recusa no banco (fonte de verdade)
            version = await self._record_acceptance(match_id, summoner_name, accepted=False)

            # Registra recusa em memória
            await state_manager.decline_match(match_id, summoner_name)
            
            # Atualiza estado local
            state = await state_manager.get_acceptance_state(match_id)
            if not state:
                raise MatchNotFoundError(match_id)
            state.version = version
            
            # Calcula status
            accepted_count = sum(1 for v in state.players.values() if v is True)
            total_count = len(state.players)
            pending = state.pending_players
            
            result = AcceptanceResult(
                success=True,
                match_id=match_id,
                summoner_name=summoner_name,
                action="declined",
                accepted_count=accepted_count,
                total_count=total_count,
                pending_players=pending,
                all_accepted=False,
                any_declined=True,
            )
            
            # Notifica
            await event_bus.publish("match.player_declined", {
                "match_id": match_id,
                "summoner_name": summoner_name,
                "customSessionId": custom_session_id,
                "version": version,
            })
            
            # Recusa cancela a partida
            await self._complete_acceptance(match_id, success=False, declined_by=summoner_name)
            
            return result

    def _ensure_acceptance_session_owner(
        self,
        state: AcceptanceState,
        match_id: int,
        summoner_name: str,
        custom_session_id: Optional[str],
        internal: bool = False,
    ) -> None:
        expected_session_id = state.player_session_ids.get(summoner_name)
        normalized_session_id = str(custom_session_id or "").strip()

        if expected_session_id:
            if expected_session_id != normalized_session_id:
                raise PlayerNotInMatchError(summoner_name, match_id)
            return

        # bot não tem sessão: só o próprio servidor responde por ele
        if not (internal and is_system_bot(summoner_name)):
            raise PlayerNotInMatchError(summoner_name, match_id)
    
    async def get_status(self, match_id: int) -> Optional[AcceptanceStatus]:
        """Retorna status atual da aceitação."""
        state = await state_manager.get_acceptance_state(match_id)
        if not state:
            return None
        
        accepted_count = sum(1 for v in state.players.values() if v is True)
        declined_count = sum(1 for v in state.players.values() if v is False)
        pending_count = sum(1 for v in state.players.values() if v is None)
        total_count = len(state.players)
        
        # Calcula tempo restante
        elapsed = (_utcnow() - state.started_at).total_seconds()
        seconds_remaining = max(0, int(state.timeout_seconds - elapsed))
        
        is_complete = state.all_accepted or state.any_declined or state.is_expired
        
        return AcceptanceStatus(
            match_id=match_id,
            players=state.players,
            accepted_count=accepted_count,
            declined_count=declined_count,
            pending_count=pending_count,
            total_count=total_count,
            is_complete=is_complete,
            is_expired=state.is_expired,
            seconds_remaining=seconds_remaining,
        )
    
    async def cancel(self, match_id: int, reason: str = "cancelled") -> bool:
        """Cancela uma sessão de aceitação."""
        self._stop_timer(match_id)
        
        removed = await state_manager.remove_acceptance(match_id)
        
        if removed:
            await event_bus.publish("match.acceptance_cancelled", {
                "match_id": match_id,
                "reason": reason,
            })
        
        return removed
    
    async def get_active_sessions(self) -> list[dict]:
        """
        Retorna lista de sessões de aceitação ativas.
        Usado pela task de timeout.
        """
        sessions = await state_manager.get_all_acceptance_states()
        return [
            {
                "match_id": session.match_id,
                "players": session.players,
                "expires_at": session.expires_at,
            }
            for session in sessions
            if not session.is_expired and not session.all_accepted and not session.any_declined
        ]
    
    async def handle_timeout(self, match_id: int) -> None:
        """
        Processa timeout de aceitação.
        Método público para a task de timeout.
        """
        await self._handle_timeout(match_id)
    
    # === Private Methods ===
    
    def _stop_timer(self, match_id: int) -> None:
        """
        Para o timer da partida.

        Quando quem encerra é o próprio timer (tempo esgotado), ele não pode se
        cancelar: o próximo await morreria antes do aviso de cancelamento sair.
        """
        task = self._active_timers.pop(match_id, None)
        if task and task is not asyncio.current_task():
            task.cancel()

    def _start_timer(self, match_id: int, timeout_seconds: int) -> None:
        """Inicia timer de timeout."""
        task = asyncio.create_task(self._timer_task(match_id, timeout_seconds))
        self._active_timers[match_id] = task
    
    async def _timer_task(self, match_id: int, timeout_seconds: int) -> None:
        """Task que gerencia o timer de aceitação."""
        try:
            # Broadcast a cada segundo
            for remaining in range(timeout_seconds, -1, -1):
                state = await state_manager.get_acceptance_state(match_id)
                if not state:
                    return
                recipients = list(state.players.keys())
                await event_bus.publish("match.acceptance_timer", {
                    "match_id": match_id,
                    "matchId": match_id,
                    "seconds": remaining,
                    "secondsRemaining": remaining,
                    "timeRemaining": remaining,
                    "timeoutSeconds": state.timeout_seconds,
                    "players": recipients,
                    "recipients": recipients,
                    "version": state.version,
                })
                
                if remaining > 0:
                    await asyncio.sleep(1)
                    
                    # Verifica se já completou
                    state = await state_manager.get_acceptance_state(match_id)
                    if not state or state.all_accepted or state.any_declined:
                        return
            
            # Timer expirou
            await self._handle_timeout(match_id)
            
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.exception("[Acceptance] Erro no timer. match_id=%s", match_id)
            await event_bus.publish("match.acceptance_error", {
                "match_id": match_id,
                "error": str(e),
            })
    
    async def _handle_timeout(self, match_id: int) -> None:
        """
        Trata timeout da aceitação.
        
        Fluxo:
        1. Verifica estado atual
        2. Se já completou, ignora
        3. Separa jogadores (aceitos vs recusados/pending)
        4. Cancela match no banco
        5. Retorna jogadores que aceitaram à fila
        6. Aplica penalidade em quem recusou/não respondeu
        """
        async with self._lock:
            state = await state_manager.get_acceptance_state(match_id)
            if not state:
                return
            
            # Se já completou, não faz nada
            if state.all_accepted:
                logger.info(f"[Timeout] Match {match_id} aceita a tempo, ignorando timeout")
                return
            
            logger.warning(
                f"[Timeout] ⏰ Match {match_id} expirou! "
                f"Aceitos: {sum(1 for v in state.players.values() if v is True)}/{len(state.players)}"
            )
            
            # Separa jogadores
            accepted_players = [
                name for name, status in state.players.items() 
                if status is True
            ]
            declined_players = [
                name for name, status in state.players.items()
                if status is False
            ]
            pending_players = [
                name for name, status in state.players.items()
                if status is None
            ]
            
            not_accepted = declined_players + pending_players
            
            # Aplica penalidade
            await self._apply_dodge_penalty(declined_players + pending_players)
            
            # Publica eventos
            await event_bus.publish("match.acceptance_timeout", {
                "match_id": match_id,
                "not_accepted": not_accepted,
                "accepted": accepted_players,
                "declined": declined_players,
                "pending": pending_players,
                "version": state.version,
            })
            
            await self._complete_acceptance(
                match_id, 
                success=False, 
                timed_out=True,
                not_accepted=not_accepted
            )
    
    async def _requeue(
        self,
        queue_repo: Any,
        player_repo: Any,
        summoner_names: list[str],
        participants_data: list[dict[str, object]] | None = None,
        pick_ban_data: dict | None = None,
    ) -> None:
        """Devolve à fila quem aceitou, com as rotas e o lugar de antes. Sem commit."""
        from app.domain.entities.queue_player import QueuePlayer
        from app.domain.enums.player_state import PlayerState

        participant_map = self._build_participant_map(
            participants_data,
            pick_ban_data,
        )

        for name in summoner_names:
            entry = participant_map.get(name.lower()) or {}
            player = await player_repo.get_by_summoner_name(name)
            primary_lane = self._normalize_lane(
                entry.get("primaryLane") or entry.get("primary_lane")
            )
            secondary_lane = self._normalize_lane(
                entry.get("secondaryLane") or entry.get("secondary_lane")
            )
            custom_lp = int(player.custom_lp or 0) if player else self._coerce_int(
                entry.get("customLp") or entry.get("custom_lp"),
                0,
            )
            custom_mmr = (
                int(player.custom_mmr)
                if player and player.custom_mmr
                else self._coerce_int(
                    entry.get("mmr") or entry.get("customMmr") or entry.get("custom_mmr"),
                    1000,
                )
            )

            # Cria entrada na fila novamente
            queue_player = QueuePlayer(
                summoner_name=name,
                primary_lane=primary_lane,
                secondary_lane=secondary_lane,
                custom_lp=custom_lp,
                custom_mmr=custom_mmr,
                custom_session_id=entry.get("customSessionId"),
            )
            if entry.get("joinTime"):  # quem não teve culpa mantém o lugar
                queue_player.join_time = datetime.fromisoformat(str(entry["joinTime"]))
            await queue_repo.remove_by_summoner_name(name)
            await queue_repo.add(queue_player)
            
            # Volta estado para IN_QUEUE
            await player_repo.update_state(name, PlayerState.IN_QUEUE)

    @staticmethod
    def _normalize_lane(value: object | None) -> str:
        if not value:
            return "fill"
        lane = str(value).lower().strip()
        return "adc" if lane == "bot" else lane

    @staticmethod
    def _coerce_int(value: object | None, default: int) -> int:
        if value is None:
            return default
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, (int, float)):
            return int(value)
        if isinstance(value, str):
            try:
                return int(float(value))
            except ValueError:
                return default
        return default

    @classmethod
    def _build_participant_map(
        cls,
        participants_data: list[dict[str, object]] | None,
        pick_ban_data: dict | None,
    ) -> dict[str, dict[str, object]]:
        participant_map: dict[str, dict[str, object]] = {}
        if participants_data:
            cls._add_participants(participant_map, participants_data)
            return participant_map

        if pick_ban_data and isinstance(pick_ban_data, dict):
            cls._add_participants_from_pick_ban_data(participant_map, pick_ban_data)

        return participant_map

    @staticmethod
    def _add_participants(
        participant_map: dict[str, dict[str, object]],
        participants_data: list[dict[str, object]],
    ) -> None:
        for entry in participants_data:
            name = str(entry.get("summonerName") or entry.get("summoner_name") or "").strip()
            if name:
                participant_map[name.lower()] = entry

    @staticmethod
    def _add_participants_from_pick_ban_data(
        participant_map: dict[str, dict[str, object]],
        pick_ban_data: dict,
    ) -> None:
        teams = pick_ban_data.get("teams")
        if not isinstance(teams, dict):
            return

        for side in ("blue", "red"):
            team_entry = teams.get(side)
            players = team_entry.get("players") if isinstance(team_entry, dict) else None
            if not isinstance(players, list):
                continue

            for entry in players:
                if not isinstance(entry, dict):
                    continue
                name = str(entry.get("summonerName") or entry.get("summoner_name") or "").strip()
                if name:
                    participant_map[name.lower()] = entry
    
    async def _apply_dodge_penalty(self, summoner_names: list[str]) -> None:
        """
        Aplica penalidade por dodge (recusar/timeout).
        
        Args:
            summoner_names: Lista de jogadores que recusaram ou não responderam
        """
        if not summoner_names:
            return
        
        # Penalidade mínima: jogador volta para IDLE após dodge/timeout.
        
        from app.infrastructure.database.session import AsyncSessionLocal
        from app.infrastructure.repositories.player_repository_impl import SQLAlchemyPlayerRepository
        from app.domain.enums.player_state import PlayerState
        
        async with AsyncSessionLocal() as session:
            player_repo = SQLAlchemyPlayerRepository(session)
            
            for name in summoner_names:
                # Por enquanto, apenas volta para IDLE
                await player_repo.update_state(name, PlayerState.IDLE)
            
            await session.commit()
        
        logger.warning(
            f"[Penalty] ⚠️ {len(summoner_names)} jogadores com dodge: {summoner_names}"
        )

    def _schedule_bot_accepts(self, match_id: int, player_names: list[str]) -> None:
        """Aceita pelos bots em segundo plano, se habilitado."""
        if not self._auto_accept_bots:
            return
        tarefa = asyncio.create_task(
            self._auto_accept_bot_players(match_id, player_names)
        )
        self._background_tasks.add(tarefa)
        tarefa.add_done_callback(self._background_tasks.discard)

    async def _auto_accept_bot_players(
        self,
        match_id: int,
        player_names: list[str],
    ) -> None:
        """
        Auto-aceita jogadores identificados como bots.
        
        CRÍTICO: Cada bot aceita com delay escalonado para garantir
        que cada aceitação seja propagada individualmente em tempo real.
        """
        base_delay = max(0, int(getattr(settings, "MATCH_ACCEPTANCE_BOT_DELAY_SECONDS", 3)))
        bot_names = [name for name in player_names if is_system_bot(name)]
        
        async def _delayed_accept(bot_name: str, delay: float) -> None:
            try:
                # CRÍTICO: Delay escalonado para cada bot (0.5s entre cada)
                await asyncio.sleep(delay)
                await self.accept(match_id, bot_name, _internal=True)
                logger.debug(f"[Acceptance] Bot {bot_name} aceitou após {delay:.1f}s")
            except Exception as e:
                logger.warning(f"Erro ao auto-aceitar bot {bot_name}: {e}")

        # CRÍTICO: Cria tasks com delays escalonados (não paralelo)
        # Isso garante que cada aceitação seja propagada individualmente
        tasks = [
            asyncio.create_task(_delayed_accept(name, base_delay + (i * 0.5)))
            for i, name in enumerate(bot_names)
        ]

        if tasks:
            # Executa em paralelo mas com delays diferentes
            # Cada aceitação será propagada individualmente via WebSocket
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _build_match_found_payload(
        self,
        match_id: int,
        player_names: list[str],
        timeout_seconds: int,
        player_session_ids: Optional[dict[str, str]] = None,
    ) -> dict[str, Any]:
        """Monta payload completo de match_found reutilizado por gRPC e WebSocket."""
        from app.infrastructure.database.session import AsyncSessionLocal
        from app.infrastructure.repositories.match_repository_impl import SQLAlchemyMatchRepository
        from app.infrastructure.repositories.player_repository_impl import SQLAlchemyPlayerRepository
        from app.domain.schemas.unified_match_data_mapper import UnifiedMatchDataMapper

        fallback_payload = {
            "match_id": match_id,
            "matchId": match_id,
            "phase": "match_found",
            "status": "match_found",
            "timeout_seconds": timeout_seconds,
            "timeoutSeconds": timeout_seconds,
            "acceptedCount": 0,
            "acceptedPlayers": [],
            "pendingPlayers": list(player_names),
            "totalPlayers": len(player_names),
            "players": list(player_names),
            "recipients": list(player_names),
            "customSessionIds": list((player_session_ids or {}).values()),
        }

        async with AsyncSessionLocal() as session:
            match_repo = SQLAlchemyMatchRepository(session)
            player_repo = SQLAlchemyPlayerRepository(session)
            match = await match_repo.get_by_id(match_id)
            if not match:
                return fallback_payload

            pick_ban_data = match.pick_ban_data

            if not pick_ban_data:
                team1_entities = [
                    player
                    for player in await asyncio.gather(
                        *[
                            player_repo.get_by_summoner_name(name)
                            for name in match.team1_players
                        ]
                    )
                    if player
                ]
                team2_entities = [
                    player
                    for player in await asyncio.gather(
                        *[
                            player_repo.get_by_summoner_name(name)
                            for name in match.team2_players
                        ]
                    )
                    if player
                ]

                unified_match = UnifiedMatchDataMapper.to_unified_dto(
                    match,
                    team1_entities,
                    team2_entities,
                    phase="match_found",
                )
                pick_ban_data = unified_match.to_json_dict()
                UnifiedMatchDataMapper._add_legacy_team_arrays(pick_ban_data)

        if not isinstance(pick_ban_data, dict):
            return fallback_payload

        payload = dict(pick_ban_data)
        payload.setdefault("match_id", match_id)
        payload.setdefault("matchId", match_id)
        payload.setdefault("phase", "match_found")
        payload.setdefault("status", "match_found")
        payload["timeout_seconds"] = timeout_seconds
        payload["timeoutSeconds"] = timeout_seconds
        payload.setdefault("acceptedCount", 0)
        payload.setdefault("acceptedPlayers", [])
        payload.setdefault("pendingPlayers", list(player_names))
        payload.setdefault("totalPlayers", len(player_names))
        payload["players"] = list(player_names)
        payload["recipients"] = list(player_names)
        payload["customSessionIds"] = list((player_session_ids or {}).values())
        return payload

    async def _notify_match_found(
        self,
        player_names: list[str],
        payload: dict[str, Any],
    ) -> None:
        """
        Envia payload completo de match_found para os jogadores via WebSocket.
        
        CRÍTICO: Otimizado para ser o mais rápido possível.
        Usa asyncio.gather com return_exceptions para não bloquear.
        """
        try:
            from app.interfaces.websocket.connection_manager import (
                WebSocketMessage,
                WebSocketMessageType,
                ws_manager,
            )

            message = WebSocketMessage(
                type=WebSocketMessageType.MATCH_FOUND,
                data=payload,
            )

            await asyncio.gather(
                *[
                    ws_manager.send_to_summoner(summoner_name, message)
                    for summoner_name in player_names
                ],
                return_exceptions=True,
            )

            match_id = payload.get("matchId") or payload.get("match_id")
            logger.info(
                "[MatchFound] ✅ Notificação enviada para %s jogadores (match %s)",
                len(player_names),
                match_id,
            )
        except Exception as e:
            logger.error(f"[MatchFound] ❌ Falha ao notificar jogadores: {e}", exc_info=True)

    async def _record_acceptance(
        self,
        match_id: int,
        summoner_name: str,
        accepted: bool,
    ) -> int:
        """Registra aceitação/recusa no banco e devolve a nova versão da partida."""
        from app.infrastructure.database.session import AsyncSessionLocal
        from app.domain.entities.match_acceptance import MatchAcceptance
        from sqlalchemy.dialects.postgresql import insert

        from app.domain.entities.match import Match

        async with AsyncSessionLocal() as session:
            match = await session.scalar(
                select(Match).where(Match.id == match_id).with_for_update()
            )
            if not match or match.status != MatchStatus.ACCEPTING.value:
                raise AcceptanceExpiredError(match_id)

            stmt = (
                insert(MatchAcceptance)
                .values(
                    match_id=match_id,
                    summoner_name=summoner_name,
                    accepted=accepted,
                )
                .on_conflict_do_nothing(
                    index_elements=["match_id", "summoner_name"],
                )
            )

            try:
                result = cast(CursorResult[Any], await session.execute(stmt))
                if (result.rowcount or 0) > 0:
                    version = match.bump_version()
                    await session.commit()
                    return version
                await session.rollback()
            except IntegrityError:
                await session.rollback()

            existing = await session.execute(
                select(MatchAcceptance).where(
                    MatchAcceptance.match_id == match_id,
                    MatchAcceptance.summoner_name == summoner_name,
                )
            )
            existing_record = existing.scalars().first()
            if existing_record:
                raise AcceptanceAlreadyProcessedError(
                    summoner_name,
                    "accepted" if existing_record.accepted else "declined",
                )

            raise AcceptanceAlreadyProcessedError(
                summoner_name,
                "accepted" if accepted else "declined",
            )
    
    async def _complete_acceptance(
        self,
        match_id: int,
        success: bool,
        declined_by: Optional[str] = None,
        timed_out: bool = False,
        not_accepted: Optional[list[str]] = None,
    ) -> None:
        """
        Finaliza processo de aceitação.
        
        CRÍTICO: Garante que banco seja fonte de verdade:
        1. Atualiza banco PRIMEIRO
        2. Depois propaga via WebSocket
        3. Usa locks adequados para evitar race conditions
        """
        state = await state_manager.get_acceptance_state(match_id)
        player_names = list(state.players.keys()) if state else []

        self._stop_timer(match_id)
        
        if success:
            logger.info(f"[Acceptance] ✅ Match {match_id} - Todos aceitaram! Iniciando draft...")
            
            # etapa travada até o draft sair: um cancelamento junto entra depois
            async with match_stage_lock(match_id).acquire():
                # PASSO 1: Atualiza banco PRIMEIRO (fonte de verdade)
                version = await self._update_match_status_to_draft(match_id)
                if version is not None:
                    # PASSO 2: Notifica que todos aceitaram (via WebSocket)
                    await event_bus.publish("match.all_accepted", {
                        "match_id": match_id,
                        "matchId": match_id,
                        "allAccepted": True,
                        "players": player_names,
                        "recipients": player_names,
                        "version": version,
                    })
                    
                    # PASSO 3: Inicia draft (que também atualiza banco e propaga via WebSocket)
                    await self._start_draft_phase(match_id)
        else:
            # Partida cancelada
            reason = "timeout" if timed_out else f"declined_by_{declined_by}"
            
            logger.warning(
                f"[Acceptance] ❌ Match {match_id} cancelada - "
                f"Motivo: {reason}, Não aceitaram: {not_accepted or []}"
            )
            
            # Atualiza banco PRIMEIRO; se outro já cancelou, ele já avisou
            match = await self.cancel_while_accepting(match_id, reason)
            if match is None:
                await state_manager.remove_acceptance(match_id)
                return
            
            # Depois propaga via WebSocket
            await event_bus.publish("match.cancelled", {
                "match_id": match_id,
                "matchId": match_id,
                "reason": reason,
                "declined_by": declined_by,
                "not_accepted": not_accepted or [],
                "players": player_names,
                "recipients": player_names,
                "version": int((match.pick_ban_data or {}).get("version") or 0),
            })
        
        # Remove estado de aceitação (após atualizar banco)
        await state_manager.remove_acceptance(match_id)
    
    async def _update_match_status_to_draft(self, match_id: int) -> Optional[int]:
        """
        Atualiza status da match para DRAFT no banco (fonte de verdade).
        
        CRÍTICO: Deve ser chamado ANTES de iniciar draft para garantir consistência.
        """
        from app.infrastructure.database.session import AsyncSessionLocal
        from app.infrastructure.repositories.match_repository_impl import SQLAlchemyMatchRepository
        from app.infrastructure.repositories.player_repository_impl import SQLAlchemyPlayerRepository
        from app.domain.enums.player_state import PlayerState
        from app.domain.enums.match_status import MatchStatus
        
        async with AsyncSessionLocal() as session:
            match_repo = SQLAlchemyMatchRepository(session)
            player_repo = SQLAlchemyPlayerRepository(session)
            from sqlalchemy import update
            from app.domain.entities.match import Match
            
            # Carrega match completa
            match = await match_repo.get_by_id(match_id)
            if not match:
                logger.error(f"[Acceptance] Match {match_id} não encontrada para atualizar status")
                return None
            
            # Atualiza status da match para DRAFT somente se estiver ACCEPTING
            result = cast(CursorResult[Any], await session.execute(
                update(Match)
                .where(Match.id == match_id)
                .where(Match.status == MatchStatus.ACCEPTING.value)
                .values(status=MatchStatus.DRAFT.value)
            ))
            if (result.rowcount or 0) == 0:
                logger.warning(
                    f"[Acceptance] Match {match_id} já não está em ACCEPTING, ignorando transição"
                )
                return None
            
            # Atualiza estado dos jogadores para IN_DRAFT (seguindo regras do Spring backend)
            all_players = (
                list(match.team1_players) + 
                list(match.team2_players)
            )
            for player_name in all_players:
                await player_repo.update_state(player_name, PlayerState.IN_DRAFT)
            
            # o update acima travou a linha: relê antes de somar a versão
            await session.refresh(match)
            version = match.bump_version()
            await session.commit()
            
            logger.info(
                f"[Acceptance] ✅ Match {match_id} e {len(all_players)} jogadores "
                f"atualizados para DRAFT no banco (fonte de verdade)"
            )
            return version
    
    async def cancel_while_accepting(self, match_id: int, reason: str) -> Any:
        """
        Cancela a partida que ainda está em aceite e devolve à fila quem aceitou.

        Retorna a partida cancelada, ou None se ela já tinha saído do aceite.
        """
        from app.domain.entities.match_acceptance import MatchAcceptance

        async def aceitaram(session: Any, match: Any) -> list[str]:
            return list(await session.scalars(
                select(MatchAcceptance.summoner_name)
                .where(MatchAcceptance.match_id == match.id)
                .where(MatchAcceptance.accepted.is_(True))
                .order_by(MatchAcceptance.id)
            ))

        match = await self.cancel_and_requeue(
            match_id, reason, MatchStatus.ACCEPTING, aceitaram
        )
        if match is not None:
            self._stop_timer(match_id)
        return match

    async def cancel_and_requeue(
        self,
        match_id: int,
        reason: str,
        from_status: MatchStatus,
        returning: Callable[[Any, Any], Awaitable[Optional[list[str]]]],
    ) -> Any:
        """
        Cancela a partida que está em `from_status`: libera os 10 e devolve à fila
        os nomes que `returning` indicar, tudo na mesma transação.

        Retorna a partida cancelada, ou None se ela já saiu dessa etapa ou se
        `returning` respondeu None (não há o que cancelar).
        """
        from app.infrastructure.database.session import AsyncSessionLocal
        from app.infrastructure.repositories.player_repository_impl import SQLAlchemyPlayerRepository
        from app.infrastructure.repositories.queue_player_repository_impl import (
            SQLAlchemyQueuePlayerRepository,
        )
        from app.application.services.queue_service import QueueService, publish_queue_update
        from app.domain.entities.match import Match
        from app.domain.enums.player_state import PlayerState

        fila = None
        async with DistributedLock("queue").acquire():
            async with AsyncSessionLocal() as session:
                player_repo = SQLAlchemyPlayerRepository(session)
                queue_repo = SQLAlchemyQueuePlayerRepository(session)

                match = await session.scalar(
                    select(Match).where(Match.id == match_id).with_for_update()
                )
                if not match or match.status != from_status.value:
                    return None
                accepted = await returning(session, match)
                if accepted is None:
                    return None

                match.cancel()
                match.pick_ban_data = {
                    **(match.pick_ban_data or {}),
                    "status": MatchStatus.CANCELLED.value,
                    "phase": MatchStatus.CANCELLED.value,
                    "cancelReason": reason,
                }
                match.bump_version()
                for player_name in [*match.team1_players, *match.team2_players]:
                    await player_repo.update_state(player_name, PlayerState.IDLE)
                await self._requeue(
                    queue_repo,
                    player_repo,
                    accepted,
                    participants_data=match.participants_data,
                    pick_ban_data=match.pick_ban_data,
                )
                await session.commit()
                logger.info(
                    f"[Acceptance] Match {match_id} cancelada no banco: {reason}; "
                    f"de volta à fila: {accepted}"
                )

                # só depois de gravado; falha aqui não desfaz nem cala o cancelamento
                try:
                    fila = await QueueService(player_repo, queue_repo).get_queue_state()
                except Exception:
                    logger.exception("[Acceptance] Falha ao ler a fila. match_id=%s", match_id)

        if fila is not None:
            await publish_queue_update(fila, [p.summoner_name for p in fila.players])
        return match
    
    async def _start_draft_phase(self, match_id: int) -> None:
        """Inicia a fase de draft após todos aceitarem."""
        # ✅ CRÍTICO: Garantir que os campeões sejam carregados antes de iniciar o draft
        from app.infrastructure.external.champion_service import get_champion_service
        from app.application.services.draft_service import get_draft_service
        """
        Inicia fase de draft após aceitação completa.
        
        IMPORTANTE: Assume que banco já foi atualizado por _update_match_status_to_draft.
        """
        from app.infrastructure.database.session import AsyncSessionLocal
        from app.infrastructure.repositories.match_repository_impl import SQLAlchemyMatchRepository
        from app.application.services.draft_service import get_draft_service
        
        try:
            # Carrega match do banco (fonte de verdade)
            async with AsyncSessionLocal() as session:
                match_repo = SQLAlchemyMatchRepository(session)
                match = await match_repo.get_by_id(match_id)
                if not match:
                    logger.error(f"[Draft] Match {match_id} não encontrada")
                    return
                
                blue_team, red_team = self._build_draft_teams_from_match(match)
            
            # ✅ CRÍTICO: Carregar campeões antes de iniciar o draft
            from app.infrastructure.external.champion_service import get_champion_service
            champion_service = get_champion_service()
            champions = await champion_service.get_all()
            
            # Inicia draft service (que também atualiza banco e propaga via WebSocket)
            draft_service = get_draft_service()
            # ✅ CRÍTICO: Carregar lista de campeões no draft service antes de iniciar
            draft_service.set_champions_list([
                {
                    "id": c.id,
                    "name": c.name,
                    "key": c.key,
                }
                for c in champions
            ])
            
            await draft_service.start_draft(
                match_id=match_id,
                blue_team=blue_team,
                red_team=red_team,
            )
            
            logger.info(f"[Draft] 🎮 Draft iniciado para match {match_id}")
            
        except Exception as e:
            logger.error(f"[Draft] Erro ao iniciar draft para match {match_id}: {e}", exc_info=True)

    def _build_draft_teams_from_match(self, match: Any) -> tuple[dict[str, Lane], dict[str, Lane]]:
        """Extrai lanes persistidas para iniciar o draft sem perder a distribuicao."""
        pick_ban_data = match.pick_ban_data if isinstance(match.pick_ban_data, dict) else {}
        teams = pick_ban_data.get("teams") if isinstance(pick_ban_data, dict) else {}

        blue_team = self._extract_team_lanes(
            teams.get("blue") if isinstance(teams, dict) else None,
            list(match.team1_players),
        )
        red_team = self._extract_team_lanes(
            teams.get("red") if isinstance(teams, dict) else None,
            list(match.team2_players),
        )
        return blue_team, red_team

    def _extract_team_lanes(
        self,
        team_entry: Any,
        fallback_players: list[str],
    ) -> dict[str, Lane]:
        """Converte players persistidos em mapa `summoner -> lane`."""
        lanes_by_player: dict[str, Lane] = {}
        if isinstance(team_entry, dict):
            players = team_entry.get("players")
            if isinstance(players, list):
                for player in players:
                    if not isinstance(player, dict):
                        continue
                    summoner_name = str(
                        player.get("summonerName") or player.get("summoner_name") or ""
                    ).strip()
                    if not summoner_name:
                        continue
                    lane_value = (
                        player.get("assignedLane")
                        or player.get("assigned_lane")
                        or player.get("primaryLane")
                        or player.get("primary_lane")
                    )
                    lanes_by_player[summoner_name] = self._normalize_lane(lane_value)

        return {
            summoner_name: lanes_by_player.get(summoner_name, Lane.FILL)
            for summoner_name in fallback_players
        }

    def _normalize_lane(self, value: Any) -> Lane:
        """Normaliza lane persistida para o enum de dominio."""
        lane = str(value or Lane.FILL.value).strip().lower()
        if lane == "bot":
            lane = Lane.ADC.value
        try:
            return Lane(lane)
        except ValueError:
            return Lane.FILL


# Factory function para dependency injection
_acceptance_service: Optional[MatchAcceptanceService] = None


def get_match_acceptance_service() -> MatchAcceptanceService:
    """Retorna instância singleton do MatchAcceptanceService."""
    global _acceptance_service
    if _acceptance_service is None:
        _acceptance_service = MatchAcceptanceService(
            timeout_seconds=settings.MATCH_ACCEPTANCE_TIMEOUT_SECONDS,
            auto_accept_bots=True,
        )
    return _acceptance_service
