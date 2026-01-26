"""
Match Acceptance Service

Serviço de gerenciamento da aceitação de partidas.
Controla o fluxo de aceitar/recusar quando uma partida é encontrada.
"""

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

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
    
    async def create_acceptance(
        self,
        match_id: int,
        player_names: list[str],
        timeout_seconds: Optional[int] = None,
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
        )
        
        # Inicia timer
        self._start_timer(match_id, timeout)
        
        # Notifica match found
        await event_bus.publish("match.found", {
            "match_id": match_id,
            "players": player_names,
            "timeout_seconds": timeout,
        })
        
        return state
    
    async def accept(
        self,
        match_id: int,
        summoner_name: str,
    ) -> AcceptanceResult:
        """
        Registra aceitação de um jogador.
        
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
            
            if summoner_name not in state.players:
                raise PlayerNotInMatchError(summoner_name, match_id)
            
            if state.is_expired:
                raise AcceptanceExpiredError(match_id)
            
            current_status = state.players[summoner_name]
            if current_status is not None:
                raise AcceptanceAlreadyProcessedError(
                    summoner_name, 
                    "accepted" if current_status else "declined"
                )
            
            # Registra aceitação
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
            
            # Notifica
            await event_bus.publish("match.player_accepted", {
                "match_id": match_id,
                "summoner_name": summoner_name,
                "accepted_count": accepted_count,
                "total_count": total_count,
                "all_accepted": state.all_accepted,
            })
            
            # Se todos aceitaram, finaliza
            if state.all_accepted:
                await self._complete_acceptance(match_id, success=True)
            
            return result
    
    async def decline(
        self,
        match_id: int,
        summoner_name: str,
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
            
            if state.is_expired:
                raise AcceptanceExpiredError(match_id)
            
            current_status = state.players[summoner_name]
            if current_status is not None:
                raise AcceptanceAlreadyProcessedError(
                    summoner_name,
                    "accepted" if current_status else "declined"
                )
            
            # Registra recusa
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
            })
            
            # Recusa cancela a partida
            await self._complete_acceptance(match_id, success=False, declined_by=summoner_name)
            
            return result
    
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
                await event_bus.publish("match.acceptance_timer", {
                    "match_id": match_id,
                    "seconds": remaining,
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
        """Trata timeout da aceitação."""
        state = await state_manager.get_acceptance_state(match_id)
        if not state:
            return
        
        # Lista quem não aceitou
        not_accepted = [
            name for name, accepted in state.players.items()
            if accepted is not True
        ]
        
        await event_bus.publish("match.acceptance_timeout", {
            "match_id": match_id,
            "not_accepted": not_accepted,
        })
        
        await self._complete_acceptance(
            match_id, 
            success=False, 
            timed_out=True,
            not_accepted=not_accepted
        )
    
    async def _complete_acceptance(
        self,
        match_id: int,
        success: bool,
        declined_by: Optional[str] = None,
        timed_out: bool = False,
        not_accepted: Optional[list[str]] = None,
    ) -> None:
        """Finaliza processo de aceitação."""
        # Cancela timer
        if match_id in self._active_timers:
            self._active_timers[match_id].cancel()
            del self._active_timers[match_id]
        
        if success:
            # Todos aceitaram - inicia draft
            await event_bus.publish("match.all_accepted", {
                "match_id": match_id,
            })
        else:
            # Partida cancelada
            reason = "timeout" if timed_out else f"declined_by_{declined_by}"
            
            await event_bus.publish("match.cancelled", {
                "match_id": match_id,
                "reason": reason,
                "declined_by": declined_by,
                "not_accepted": not_accepted or [],
            })
        
        # Remove estado de aceitação
        await state_manager.remove_acceptance(match_id)


# Factory function para dependency injection
_acceptance_service: Optional[MatchAcceptanceService] = None


def get_match_acceptance_service() -> MatchAcceptanceService:
    """Retorna instância singleton do MatchAcceptanceService."""
    global _acceptance_service
    if _acceptance_service is None:
        _acceptance_service = MatchAcceptanceService()
    return _acceptance_service
