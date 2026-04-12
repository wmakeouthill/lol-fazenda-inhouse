"""
Match Acceptance Service

Serviço de gerenciamento da aceitação de partidas.
Controla o fluxo de aceitar/recusar quando uma partida é encontrada.
"""

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional, Any, cast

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
from app.infrastructure.cache.concurrency import event_bus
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
        
        match_found_payload = await self._build_match_found_payload(
            match_id=match_id,
            player_names=player_names,
            timeout_seconds=timeout,
            player_session_ids=player_session_ids,
        )

        # CRÍTICO: dispara os dois caminhos ao mesmo tempo para todos os 10 jogadores.
        await asyncio.gather(
            self._notify_match_found(player_names, match_found_payload),
            event_bus.publish("match.found", match_found_payload),
        )
        
        # Inicia timer DEPOIS de notificar (para não bloquear)
        self._start_timer(match_id, timeout)

        # Auto-accept bots (se habilitado)
        if self._auto_accept_bots:
            await self._auto_accept_bot_players(match_id, player_names)
        
        return state

    async def restore_session(
        self,
        match_id: int,
        player_names: list[str],
        player_statuses: Optional[dict[str, Optional[bool]]] = None,
        started_at: Optional[datetime] = None,
        timeout_seconds: Optional[int] = None,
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
            existing_timer = self._active_timers.pop(match_id, None)
            if existing_timer:
                existing_timer.cancel()

            await state_manager.remove_acceptance(match_id)
            state = await state_manager.create_acceptance(
                match_id=match_id,
                player_names=player_names,
                timeout_seconds=timeout,
            )
            state.started_at = normalized_started_at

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

        return outcome
    
    async def accept(
        self,
        match_id: int,
        summoner_name: str,
        custom_session_id: Optional[str] = None,
    ) -> AcceptanceResult:
        """
        Registra aceitação de um jogador.
        
        Args:
            match_id: ID da partida
            summoner_name: Nome do jogador
        
        Returns:
            Resultado da aceitação
        """
        # #region agent log
        try:
            import json, time as _time
            with open(r"d:\lol-fazenda-inhouse\.cursor\debug.log", "a", encoding="utf-8") as _f:
                _f.write(json.dumps({
                    "sessionId": "debug-session",
                    "runId": "pre-fix",
                    "hypothesisId": "A1",
                    "location": "match_acceptance_service.accept:155",
                    "message": "accept called",
                    "data": {
                        "matchId": match_id,
                        "summonerName": summoner_name,
                    },
                    "timestamp": int(_time.time() * 1000),
                }) + "\n")
        except Exception:
            pass
        # #endregion agent log

        async with self._lock:
            state = await state_manager.get_acceptance_state(match_id)
            if not state:
                raise MatchNotFoundError(match_id)
            
            # Validações
            if not state:
                raise MatchNotFoundError(match_id)
            
            if summoner_name not in state.players:
                raise PlayerNotInMatchError(summoner_name, match_id)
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
            
            # Registra aceitação no banco (fonte de verdade)
            await self._record_acceptance(match_id, summoner_name, accepted=True)

            # Registra aceitação em memória
            await state_manager.accept_match(match_id, summoner_name)
            
            # Atualiza estado local
            state = await state_manager.get_acceptance_state(match_id)
            if not state:
                raise MatchNotFoundError(match_id)
            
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

            # #region agent log
            try:
                import json, time as _time
                with open(r"d:\lol-fazenda-inhouse\.cursor\debug.log", "a", encoding="utf-8") as _f:
                    _f.write(json.dumps({
                        "sessionId": "debug-session",
                        "runId": "pre-fix",
                        "hypothesisId": "A2",
                        "location": "match_acceptance_service.accept:193",
                        "message": "accept state after update",
                        "data": {
                            "matchId": match_id,
                            "summonerName": summoner_name,
                            "acceptedCount": accepted_count,
                            "totalCount": total_count,
                            "allAccepted": state.all_accepted,
                            "pendingPlayers": pending,
                        },
                        "timestamp": int(_time.time() * 1000),
                    }) + "\n")
            except Exception:
                pass
            # #endregion agent log
            
            # CRÍTICO: Notifica atualização de aceitação IMEDIATAMENTE (em tempo real)
            # Isso garante que cada aceitação seja propagada individualmente
            await event_bus.publish("match.player_accepted", {
                "match_id": match_id,
                "summoner_name": summoner_name,
                "accepted_count": accepted_count,
                "total_count": total_count,
                "all_accepted": state.all_accepted,
                "customSessionId": custom_session_id,
            })
            
            logger.info(
                f"[Acceptance] ✅ {summoner_name} aceitou match {match_id} "
                f"({accepted_count}/{total_count}) - propagando em tempo real"
            )
            
            # Se todos aceitaram, finaliza (FORA do lock para evitar deadlock)
            if state.all_accepted:
                # IMPORTANTE: Aguarda sair do lock antes de completar
                # para evitar deadlock com outros locks (banco, draft, etc)
                # Task é mantida pelo event loop, não precisa de referência explícita
                _ = asyncio.create_task(self._complete_acceptance(match_id, success=True))
            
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
            
            if summoner_name not in state.players:
                raise PlayerNotInMatchError(summoner_name, match_id)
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
            await self._record_acceptance(match_id, summoner_name, accepted=False)

            # Registra recusa em memória
            await state_manager.decline_match(match_id, summoner_name)
            
            # Atualiza estado local
            state = await state_manager.get_acceptance_state(match_id)
            if not state:
                raise MatchNotFoundError(match_id)
            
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
    ) -> None:
        expected_session_id = state.player_session_ids.get(summoner_name)
        normalized_session_id = str(custom_session_id or "").strip()

        if expected_session_id:
            if expected_session_id != normalized_session_id:
                raise PlayerNotInMatchError(summoner_name, match_id)
            return

        if not self._is_bot_player(summoner_name):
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
        if match_id in self._active_timers:
            self._active_timers[match_id].cancel()
            del self._active_timers[match_id]
        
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
            
            # Cancela a match no banco
            from app.infrastructure.database.session import AsyncSessionLocal
            from app.infrastructure.repositories.match_repository_impl import SQLAlchemyMatchRepository
            
            async with AsyncSessionLocal() as session:
                match_repo = SQLAlchemyMatchRepository(session)
                match = await match_repo.get_by_id(match_id)
                if match:
                    match.cancel()
                    await match_repo.update(match)
                    await session.commit()
                    logger.info(f"[Timeout] Match {match_id} cancelada no banco")
            
            # Retorna jogadores que aceitaram à fila
            if accepted_players:
                participants_data = match.participants_data if match else None
                pick_ban_data = match.pick_ban_data if match else None
                await self._return_players_to_queue(
                    accepted_players,
                    participants_data=participants_data,
                    pick_ban_data=pick_ban_data,
                )
            
            # Aplica penalidade
            await self._apply_dodge_penalty(declined_players + pending_players)
            
            # Publica eventos
            await event_bus.publish("match.acceptance_timeout", {
                "match_id": match_id,
                "not_accepted": not_accepted,
                "accepted": accepted_players,
                "declined": declined_players,
                "pending": pending_players,
            })
            
            await self._complete_acceptance(
                match_id, 
                success=False, 
                timed_out=True,
                not_accepted=not_accepted
            )
    
    async def _return_players_to_queue(
        self,
        summoner_names: list[str],
        participants_data: list[dict[str, object]] | None = None,
        pick_ban_data: dict | None = None,
    ) -> None:
        """
        Retorna jogadores à fila após timeout.
        
        Args:
            summoner_names: Lista de jogadores que aceitaram
        """
        from app.infrastructure.database.session import AsyncSessionLocal
        from app.infrastructure.repositories.queue_player_repository_impl import SQLAlchemyQueuePlayerRepository
        from app.infrastructure.repositories.player_repository_impl import SQLAlchemyPlayerRepository
        from app.domain.entities.queue_player import QueuePlayer
        from app.domain.enums.player_state import PlayerState
        
        participant_map = self._build_participant_map(
            participants_data,
            pick_ban_data,
        )

        async with AsyncSessionLocal() as session:
            queue_repo = SQLAlchemyQueuePlayerRepository(session)
            player_repo = SQLAlchemyPlayerRepository(session)
            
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
                )
                await queue_repo.add(queue_player)
                
                # Volta estado para IN_QUEUE
                await player_repo.update_state(name, PlayerState.IN_QUEUE)
            
            await session.commit()
            
            logger.info(
                f"[Timeout] ✅ {len(summoner_names)} jogadores retornados à fila: {summoner_names}"
            )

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
        bot_names = [name for name in player_names if self._is_bot_player(name)]
        
        async def _delayed_accept(bot_name: str, delay: float) -> None:
            try:
                # CRÍTICO: Delay escalonado para cada bot (0.5s entre cada)
                await asyncio.sleep(delay)
                await self.accept(match_id, bot_name)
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

    def _is_bot_player(self, summoner_name: str) -> bool:
        """Detecta bot pelo nome do invocador."""
        lower_name = summoner_name.lower()
        bot_patterns = ["bot", "ai", "computer", "test"]
        return any(pattern in lower_name for pattern in bot_patterns)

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
    ) -> None:
        """Registra aceitação/recusa no banco com proteção de duplicidade."""
        from app.infrastructure.database.session import AsyncSessionLocal
        from app.domain.entities.match_acceptance import MatchAcceptance
        from sqlalchemy.dialects.postgresql import insert

        async with AsyncSessionLocal() as session:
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
                await session.commit()
            except IntegrityError:
                await session.rollback()
                result = None

            if result is not None and (result.rowcount or 0) > 0:
                return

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

        # Cancela timer
        if match_id in self._active_timers:
            self._active_timers[match_id].cancel()
            del self._active_timers[match_id]
        
        if success:
            logger.info(f"[Acceptance] ✅ Match {match_id} - Todos aceitaram! Iniciando draft...")
            
            # PASSO 1: Atualiza banco PRIMEIRO (fonte de verdade)
            await self._update_match_status_to_draft(match_id)
            # #region agent log
            try:
                import json, time as _time
                with open(r"d:\lol-fazenda-inhouse\.cursor\debug.log", "a", encoding="utf-8") as _f:
                    _f.write(json.dumps({
                        "sessionId": "debug-session",
                        "runId": "pre-fix",
                        "hypothesisId": "A3",
                        "location": "match_acceptance_service._complete_acceptance:858",
                        "message": "after update_match_status_to_draft",
                        "data": {
                            "matchId": match_id,
                        },
                        "timestamp": int(_time.time() * 1000),
                    }) + "\n")
            except Exception:
                pass
            # #endregion agent log
            
            # PASSO 2: Notifica que todos aceitaram (via WebSocket)
            await event_bus.publish("match.all_accepted", {
                "match_id": match_id,
                "matchId": match_id,
                "allAccepted": True,
                "players": player_names,
                "recipients": player_names,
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
            
            # Atualiza banco PRIMEIRO
            await self._cancel_match_in_db(match_id, reason)
            
            # Depois propaga via WebSocket
            await event_bus.publish("match.cancelled", {
                "match_id": match_id,
                "matchId": match_id,
                "reason": reason,
                "declined_by": declined_by,
                "not_accepted": not_accepted or [],
                "players": player_names,
                "recipients": player_names,
            })
        
        # Remove estado de aceitação (após atualizar banco)
        await state_manager.remove_acceptance(match_id)
    
    async def _update_match_status_to_draft(self, match_id: int) -> None:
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
                return
            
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
                return
            
            # Atualiza estado dos jogadores para IN_DRAFT (seguindo regras do Spring backend)
            all_players = (
                list(match.team1_players) + 
                list(match.team2_players)
            )
            for player_name in all_players:
                await player_repo.update_state(player_name, PlayerState.IN_DRAFT)
            
            await session.commit()
            
            logger.info(
                f"[Acceptance] ✅ Match {match_id} e {len(all_players)} jogadores "
                f"atualizados para DRAFT no banco (fonte de verdade)"
            )
    
    async def _cancel_match_in_db(self, match_id: int, reason: str) -> None:
        """Cancela match no banco e retorna jogadores para IDLE."""
        from app.infrastructure.database.session import AsyncSessionLocal
        from app.infrastructure.repositories.match_repository_impl import SQLAlchemyMatchRepository
        from app.infrastructure.repositories.player_repository_impl import SQLAlchemyPlayerRepository
        from app.domain.enums.player_state import PlayerState
        from app.domain.enums.match_status import MatchStatus
        
        async with AsyncSessionLocal() as session:
            match_repo = SQLAlchemyMatchRepository(session)
            player_repo = SQLAlchemyPlayerRepository(session)
            
            match = await match_repo.get_by_id(match_id)
            if match:
                match.match_status = MatchStatus.CANCELLED
                await match_repo.update(match)
                
                # Retorna jogadores para IDLE
                all_players = (
                    list(match.team1_players) + 
                    list(match.team2_players)
                )
                for player_name in all_players:
                    await player_repo.update_state(player_name, PlayerState.IDLE)
                
                await session.commit()
                logger.info(f"[Acceptance] Match {match_id} cancelada no banco: {reason}")
    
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
