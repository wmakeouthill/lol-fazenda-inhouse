"""
State Manager

Gerenciador de estado da aplicação para dados voláteis.
Mantém estado de filas, partidas ativas, drafts em memória.
"""

import asyncio
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

from app.domain.names import stored_name
from app.domain.session_identity import same_installation
from app.domain.enums.draft_action_type import DraftPhase, TeamSide
from app.domain.enums.lane import Lane
from app.infrastructure.cache.concurrency import DistributedLock, event_bus


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class QueueState:
    """Estado da fila de jogadores."""
    
    players: dict[str, "QueuePlayerState"] = field(default_factory=dict)
    last_pop_time: Optional[datetime] = None
    is_popping: bool = False
    
    @property
    def count(self) -> int:
        return len(self.players)
    
    @property
    def player_list(self) -> list[str]:
        return sorted(
            self.players.keys(),
            key=lambda name: self.players[name].joined_at
        )


@dataclass
class QueuePlayerState:
    """Estado de um jogador na fila."""
    
    summoner_name: str
    primary_lane: Optional[Lane] = None
    secondary_lane: Optional[Lane] = None
    fill: bool = False
    joined_at: datetime = field(default_factory=_utcnow)
    accepted: Optional[bool] = None
    accepted_at: Optional[datetime] = None


@dataclass
class AcceptanceState:
    """Estado de aceitação de uma partida."""
    
    match_id: int
    players: dict[str, Optional[bool]]  # summoner_name -> accepted
    player_session_ids: dict[str, str] = field(default_factory=dict)
    started_at: datetime = field(default_factory=_utcnow)
    timeout_seconds: int = 30
    version: int = 0
    
    @property
    def all_accepted(self) -> bool:
        return all(self.players.values())
    
    @property
    def any_declined(self) -> bool:
        return any(v is False for v in self.players.values() if v is not None)
    
    @property
    def pending_players(self) -> list[str]:
        return [name for name, accepted in self.players.items() if accepted is None]
    
    @property
    def is_expired(self) -> bool:
        elapsed = (_utcnow() - self.started_at).total_seconds()
        return elapsed > self.timeout_seconds
    
    @property
    def expires_at(self) -> datetime:
        """Retorna timestamp de expiração."""
        from datetime import timedelta
        return self.started_at + timedelta(seconds=self.timeout_seconds)


@dataclass
class DraftPlayerState:
    """Estado de um jogador no draft."""
    
    summoner_name: str
    team: TeamSide
    lane: Lane
    champion_id: Optional[int] = None
    champion_name: Optional[str] = None
    is_ready: bool = False


@dataclass
class DraftState:
    """Estado completo de um draft."""
    
    match_id: int
    phase: DraftPhase = DraftPhase.BAN_PHASE_1
    current_team: TeamSide = TeamSide.BLUE
    current_action_index: int = 0
    timer_started_at: Optional[datetime] = None
    timer_seconds: int = 45  # ✅ Aumentado de 30 para 45 segundos (consistência com DEFAULT_TIMER_SECONDS)
    current_action_started_at: Optional[datetime] = None  # Para verificação de timeout
    version: int = 0  # última `version` gravada no pick_ban_data
    
    # Jogadores por time
    blue_team: dict[str, DraftPlayerState] = field(default_factory=dict)
    red_team: dict[str, DraftPlayerState] = field(default_factory=dict)
    
    # Picks e bans
    blue_bans: list[int] = field(default_factory=list)
    red_bans: list[int] = field(default_factory=list)
    blue_picks: dict[str, int] = field(default_factory=dict)  # summoner -> champion_id
    red_picks: dict[str, int] = field(default_factory=dict)
    
    # Ordem do draft (League of Legends style)
    # Ban Phase 1: B-R-B-R-B-R (3 bans each)
    # Pick Phase 1: B-RR-BB-R
    # Ban Phase 2: R-B-R-B (2 bans each)
    # Pick Phase 2: R-BB-R
    
    @property
    def all_bans(self) -> list[int]:
        return self.blue_bans + self.red_bans
    
    @property
    def all_picks(self) -> list[int]:
        return list(self.blue_picks.values()) + list(self.red_picks.values())
    
    @property
    def unavailable_champions(self) -> set[int]:
        return set(self.all_bans + self.all_picks)
    
    @property
    def is_complete(self) -> bool:
        return (
            len(self.blue_picks) == 5 and
            len(self.red_picks) == 5
        )
    
    @property
    def timer_remaining(self) -> int:
        if self.timer_started_at is None:
            return self.timer_seconds
        elapsed = (_utcnow() - self.timer_started_at).total_seconds()
        # arredonda para cima: truncar fazia o prazo vencer até 1 s antes
        return max(0, math.ceil(self.timer_seconds - elapsed))


class StateManager:
    """
    Gerenciador central de estado em memória.
    
    Thread-safe para uso com asyncio.
    Mantém estado volátil que não precisa ser persistido.
    """
    
    def __init__(self):
        self._lock = asyncio.Lock()
        
        # Estado da fila
        self._queue = QueueState()
        
        # Aceitações ativas (match_id -> state)
        self._acceptances: dict[int, AcceptanceState] = {}
        
        # Drafts ativos (match_id -> state)
        self._drafts: dict[int, DraftState] = {}
        
        # Locks por recurso
        self._resource_locks: dict[str, asyncio.Lock] = {}
    
    # === Queue Management ===
    
    async def add_to_queue(
        self,
        summoner_name: str,
        primary_lane: Optional[Lane] = None,
        secondary_lane: Optional[Lane] = None,
        fill: bool = False,
    ) -> bool:
        """Adiciona jogador à fila."""
        async with self._lock:
            if summoner_name in self._queue.players:
                return False
            
            self._queue.players[summoner_name] = QueuePlayerState(
                summoner_name=summoner_name,
                primary_lane=primary_lane,
                secondary_lane=secondary_lane,
                fill=fill,
            )
            
            # Notifica via event bus
            await event_bus.publish_nowait("queue.player_joined", {
                "summoner_name": summoner_name,
                "queue_size": self._queue.count,
            })
            
            return True
    
    async def remove_from_queue(self, summoner_name: str) -> bool:
        """Remove jogador da fila."""
        async with self._lock:
            if summoner_name not in self._queue.players:
                return False
            
            del self._queue.players[summoner_name]
            
            await event_bus.publish_nowait("queue.player_left", {
                "summoner_name": summoner_name,
                "queue_size": self._queue.count,
            })
            
            return True
    
    async def get_queue_state(self) -> QueueState:
        """Retorna cópia do estado da fila."""
        async with self._lock:
            return QueueState(
                players=dict(self._queue.players),
                last_pop_time=self._queue.last_pop_time,
                is_popping=self._queue.is_popping,
            )
    
    async def is_in_queue(self, summoner_name: str) -> bool:
        """Verifica se jogador está na fila."""
        async with self._lock:
            return summoner_name in self._queue.players
    
    async def pop_queue(self, count: int = 10) -> list[str]:
        """
        Remove e retorna os primeiros N jogadores da fila.
        
        Thread-safe com lock para evitar race conditions.
        """
        async with self._lock:
            if self._queue.count < count:
                return []
            
            self._queue.is_popping = True
            
            # Pega os primeiros N por ordem de entrada
            player_list = self._queue.player_list[:count]
            
            # Remove da fila
            for name in player_list:
                del self._queue.players[name]
            
            self._queue.last_pop_time = _utcnow()
            self._queue.is_popping = False
            
            await event_bus.publish_nowait("queue.popped", {
                "players": player_list,
                "remaining": self._queue.count,
            })
            
            return player_list
    
    async def clear_queue(self) -> int:
        """Limpa toda a fila."""
        async with self._lock:
            count = self._queue.count
            self._queue.players.clear()
            return count
    
    # === Acceptance Management ===
    
    async def rebind_acceptance_session(self, summoner_name: str, session_id: str) -> None:
        """Troca a sessão do jogador nos aceites em andamento (mesma instalação)."""
        async with self._lock:
            for state in self._acceptances.values():
                gravado = stored_name(state.player_session_ids, summoner_name)
                current = state.player_session_ids.get(gravado) if gravado else None
                if current and same_installation(current, session_id):
                    state.player_session_ids[gravado] = session_id

    async def create_acceptance(
        self,
        match_id: int,
        player_names: list[str],
        timeout_seconds: int = 30,
        player_session_ids: Optional[dict[str, str]] = None,
    ) -> AcceptanceState:
        """Cria estado de aceitação para uma partida."""
        async with self._lock:
            state = AcceptanceState(
                match_id=match_id,
                players=dict.fromkeys(player_names, None),
                player_session_ids=dict(player_session_ids or {}),
                timeout_seconds=timeout_seconds,
            )
            self._acceptances[match_id] = state
            
            await event_bus.publish_nowait("acceptance.created", {
                "match_id": match_id,
                "players": player_names,
                "customSessionIds": list((player_session_ids or {}).values()),
            })
            
            return state
    
    async def accept_match(
        self,
        match_id: int,
        summoner_name: str,
    ) -> Optional[AcceptanceState]:
        """Registra aceitação de um jogador."""
        async with self._lock:
            state = self._acceptances.get(match_id)
            if not state or summoner_name not in state.players:
                return None
            
            state.players[summoner_name] = True
            
            await event_bus.publish_nowait("acceptance.player_accepted", {
                "match_id": match_id,
                "summoner_name": summoner_name,
                "all_accepted": state.all_accepted,
            })
            
            return state
    
    async def decline_match(
        self,
        match_id: int,
        summoner_name: str,
    ) -> Optional[AcceptanceState]:
        """Registra recusa de um jogador."""
        async with self._lock:
            state = self._acceptances.get(match_id)
            if not state or summoner_name not in state.players:
                return None
            
            state.players[summoner_name] = False
            
            await event_bus.publish_nowait("acceptance.player_declined", {
                "match_id": match_id,
                "summoner_name": summoner_name,
            })
            
            return state
    
    async def get_acceptance_state(
        self,
        match_id: int,
    ) -> Optional[AcceptanceState]:
        """Retorna estado de aceitação."""
        async with self._lock:
            return self._acceptances.get(match_id)
    
    async def remove_acceptance(self, match_id: int) -> bool:
        """Remove estado de aceitação."""
        async with self._lock:
            if match_id in self._acceptances:
                del self._acceptances[match_id]
                return True
            return False
    
    async def get_all_acceptance_states(self) -> list[AcceptanceState]:
        """Retorna todas as sessões de aceitação ativas."""
        async with self._lock:
            return list(self._acceptances.values())
    
    # === Draft Management ===
    
    async def create_draft(
        self,
        match_id: int,
        blue_team: dict[str, Lane],  # summoner_name -> lane
        red_team: dict[str, Lane],
        timer_seconds: int = 45,  # ✅ Aumentado de 30 para 45 segundos (consistência com DEFAULT_TIMER_SECONDS)
    ) -> DraftState:
        """Cria estado de draft para uma partida."""
        async with self._lock:
            state = DraftState(
                match_id=match_id,
                timer_seconds=timer_seconds,
            )
            
            # Configura jogadores
            for name, lane in blue_team.items():
                state.blue_team[name] = DraftPlayerState(
                    summoner_name=name,
                    team=TeamSide.BLUE,
                    lane=lane,
                )
            
            for name, lane in red_team.items():
                state.red_team[name] = DraftPlayerState(
                    summoner_name=name,
                    team=TeamSide.RED,
                    lane=lane,
                )
            
            self._drafts[match_id] = state
            
            await event_bus.publish_nowait("draft.created", {
                "match_id": match_id,
            })
            
            return state
    
    async def get_draft_state(self, match_id: int) -> Optional[DraftState]:
        """Retorna estado do draft."""
        async with self._lock:
            return self._drafts.get(match_id)
    
    async def update_draft(
        self,
        match_id: int,
        update_fn: Any,  # Callable[[DraftState], None]
    ) -> Optional[DraftState]:
        """
        Atualiza draft atomicamente.
        
        Args:
            match_id: ID da partida
            update_fn: Função que modifica o estado
        """
        async with self._lock:
            state = self._drafts.get(match_id)
            if not state:
                return None
            
            update_fn(state)
            return state
    
    async def remove_draft(self, match_id: int) -> bool:
        """Remove estado de draft."""
        async with self._lock:
            if match_id in self._drafts:
                del self._drafts[match_id]
                return True
            return False
    
    async def get_all_draft_states(self) -> list[DraftState]:
        """Retorna todos os drafts ativos."""
        async with self._lock:
            return list(self._drafts.values())
    
    # === Utilities ===
    
    async def get_player_state(self, summoner_name: str) -> dict[str, Any]:
        """
        Retorna estado completo de um jogador.
        
        Verifica fila, aceitação e draft.
        """
        result = {
            "summoner_name": summoner_name,
            "in_queue": False,
            "in_acceptance": False,
            "in_draft": False,
            "match_id": None,
        }
        
        async with self._lock:
            # Verifica fila
            if summoner_name in self._queue.players:
                result["in_queue"] = True
                result["queue_position"] = self._queue.player_list.index(summoner_name) + 1
            
            # Verifica aceitações
            for match_id, acceptance in self._acceptances.items():
                if summoner_name in acceptance.players:
                    result["in_acceptance"] = True
                    result["match_id"] = match_id
                    result["accepted"] = acceptance.players[summoner_name]
                    break
            
            # Verifica drafts
            for match_id, draft in self._drafts.items():
                if summoner_name in draft.blue_team or summoner_name in draft.red_team:
                    result["in_draft"] = True
                    result["match_id"] = match_id
                    break
        
        return result
    
    def get_stats(self) -> dict[str, Any]:
        """Retorna estatísticas do state manager."""
        return {
            "queue_size": self._queue.count,
            "active_acceptances": len(self._acceptances),
            "active_drafts": len(self._drafts),
        }


# Singleton global
_state_manager: Optional[StateManager] = None


def get_state_manager() -> StateManager:
    """Retorna instância singleton do state manager."""
    global _state_manager
    if _state_manager is None:
        _state_manager = StateManager()
    return _state_manager


state_manager = get_state_manager()
