"""
Game Monitoring Service

Serviço de monitoramento de partidas em andamento.
Detecta fim de jogo e atualiza resultados.
"""

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable, Optional

from app.domain.enums.match_status import MatchStatus
from app.domain.enums.team_side import TeamSide
from app.domain.exceptions import (
    MatchNotFoundError,
    GameAlreadyFinishedError,
    InvalidMatchStatusError,
)
from app.infrastructure.cache.concurrency import event_bus


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class GamePhase(str, Enum):
    """Fases do jogo no cliente do LoL."""
    
    NONE = "None"
    LOBBY = "Lobby"
    MATCHMAKING = "Matchmaking"
    READY_CHECK = "ReadyCheck"
    CHAMP_SELECT = "ChampSelect"
    GAME_START = "GameStart"
    IN_PROGRESS = "InProgress"
    WAITING_FOR_STATS = "WaitingForStats"
    PRE_END_OF_GAME = "PreEndOfGame"
    END_OF_GAME = "EndOfGame"
    TERMINATED_IN_ERROR = "TerminatedInError"


@dataclass
class GameState:
    """Estado de um jogo em andamento."""
    
    match_id: int
    lcu_game_id: Optional[int] = None
    phase: GamePhase = GamePhase.NONE
    started_at: Optional[datetime] = None
    ended_at: Optional[datetime] = None
    winner: Optional[TeamSide] = None
    blue_team_stats: Optional[dict] = None
    red_team_stats: Optional[dict] = None
    is_monitoring: bool = False


@dataclass
class GameEndResult:
    """Resultado do fim de jogo."""
    
    match_id: int
    lcu_game_id: int
    winner: TeamSide
    duration_seconds: int
    blue_kills: int
    red_kills: int
    ended_at: datetime


class GameMonitoringService:
    """
    Serviço de monitoramento de partidas.
    
    Responsabilidades:
    - Monitorar partidas em andamento
    - Detectar fim de jogo via polling do LCU
    - Atualizar resultado da partida
    - Notificar sistema para cálculo de LP
    """
    
    POLLING_INTERVAL_SECONDS = 5
    MAX_GAME_DURATION_SECONDS = 7200  # 2 horas
    
    def __init__(self):
        self._active_games: dict[int, GameState] = {}
        self._monitoring_tasks: dict[int, asyncio.Task] = {}
        self._lock = asyncio.Lock()
        
        # Callback para buscar dados do LCU (injetado externamente)
        self._lcu_fetcher: Optional[Callable[[int], Any]] = None
    
    def set_lcu_fetcher(self, fetcher: Callable[[int], Any]) -> None:
        """Define função para buscar dados do LCU."""
        self._lcu_fetcher = fetcher
    
    async def start_monitoring(
        self,
        match_id: int,
        lcu_game_id: Optional[int] = None,
    ) -> GameState:
        """
        Inicia monitoramento de uma partida.
        
        Args:
            match_id: ID da partida no sistema
            lcu_game_id: ID do jogo no LCU (opcional, pode ser vinculado depois)
        
        Returns:
            Estado inicial do jogo
        """
        async with self._lock:
            if match_id in self._active_games:
                return self._active_games[match_id]
            
            state = GameState(
                match_id=match_id,
                lcu_game_id=lcu_game_id,
                phase=GamePhase.IN_PROGRESS,
                started_at=_utcnow(),
                is_monitoring=True,
            )
            
            self._active_games[match_id] = state
            
            # Inicia task de monitoramento
            task = asyncio.create_task(self._monitoring_task(match_id))
            self._monitoring_tasks[match_id] = task
            
            await event_bus.publish("game.monitoring_started", {
                "match_id": match_id,
                "lcu_game_id": lcu_game_id,
            })
            
            return state
    
    async def stop_monitoring(self, match_id: int) -> bool:
        """Para monitoramento de uma partida."""
        async with self._lock:
            if match_id not in self._active_games:
                return False
            
            # Cancela task
            if match_id in self._monitoring_tasks:
                self._monitoring_tasks[match_id].cancel()
                del self._monitoring_tasks[match_id]
            
            # Remove estado
            state = self._active_games.pop(match_id)
            state.is_monitoring = False
            
            await event_bus.publish("game.monitoring_stopped", {
                "match_id": match_id,
            })
            
            return True
    
    async def link_lcu_game(self, match_id: int, lcu_game_id: int) -> bool:
        """
        Vincula um jogo do LCU a uma partida do sistema.
        
        Chamado após votação dos jogadores.
        """
        async with self._lock:
            if match_id not in self._active_games:
                return False
            
            self._active_games[match_id].lcu_game_id = lcu_game_id
            
            await event_bus.publish("game.lcu_linked", {
                "match_id": match_id,
                "lcu_game_id": lcu_game_id,
            })
            
            return True
    
    async def finalize_game(
        self,
        match_id: int,
        winner: TeamSide,
        stats: Optional[dict] = None,
    ) -> GameEndResult:
        """
        Finaliza uma partida manualmente.
        
        Útil quando não há integração com LCU ou para correções.
        """
        async with self._lock:
            state = self._active_games.get(match_id)
            
            if not state:
                # Cria estado mínimo
                state = GameState(
                    match_id=match_id,
                    started_at=_utcnow(),
                )
            
            if state.ended_at is not None:
                raise GameAlreadyFinishedError(match_id)
            
            state.winner = winner
            state.ended_at = _utcnow()
            state.is_monitoring = False
            
            # Calcula duração
            duration = 0
            if state.started_at:
                duration = int((state.ended_at - state.started_at).total_seconds())
            
            result = GameEndResult(
                match_id=match_id,
                lcu_game_id=state.lcu_game_id or 0,
                winner=winner,
                duration_seconds=duration,
                blue_kills=stats.get("blue_kills", 0) if stats else 0,
                red_kills=stats.get("red_kills", 0) if stats else 0,
                ended_at=state.ended_at,
            )
            
            # Para monitoramento se ativo
            if match_id in self._monitoring_tasks:
                self._monitoring_tasks[match_id].cancel()
                del self._monitoring_tasks[match_id]
            
            # Remove do tracking
            if match_id in self._active_games:
                del self._active_games[match_id]
            
            # Notifica
            await event_bus.publish("game.ended", {
                "match_id": match_id,
                "winner": winner.value,
                "duration_seconds": duration,
            })
            
            return result
    
    async def get_game_state(self, match_id: int) -> Optional[GameState]:
        """Retorna estado atual de um jogo."""
        async with self._lock:
            return self._active_games.get(match_id)
    
    async def update_phase(self, match_id: int, phase: GamePhase) -> bool:
        """Atualiza fase do jogo."""
        if match_id not in self._active_games:
            return False
        
        self._active_games[match_id].phase = phase
        
        await event_bus.publish("game.phase_changed", {
            "match_id": match_id,
            "phase": phase.value,
        })
        
        return True
    
    # === Private Methods ===
    
    async def _monitoring_task(self, match_id: int) -> None:
        """Task que monitora uma partida."""
        try:
            while True:
                state = self._active_games.get(match_id)
                if not state or not state.is_monitoring:
                    return
                
                if await self._handle_timeout_if_needed(state):
                    return
                
                await self._fetch_lcu_if_available(match_id, state)
                await self._broadcast_status(state)
                await asyncio.sleep(self.POLLING_INTERVAL_SECONDS)
                
        except asyncio.CancelledError:
            raise
        except Exception as e:
            await event_bus.publish("game.monitoring_error", {
                "match_id": match_id,
                "error": str(e),
            })

    async def _handle_timeout_if_needed(self, state: GameState) -> bool:
        """Verifica timeout e trata se necessário."""
        if state.started_at is None:
            return False

        elapsed = (_utcnow() - state.started_at).total_seconds()
        if elapsed <= self.MAX_GAME_DURATION_SECONDS:
            return False

        await self._handle_timeout(state.match_id)
        return True

    async def _fetch_lcu_if_available(self, match_id: int, state: GameState) -> None:
        """Busca dados do LCU se disponível."""
        if not self._lcu_fetcher or not state.lcu_game_id:
            return

        try:
            lcu_data = await self._lcu_fetcher(state.lcu_game_id)
            if lcu_data:
                await self._process_lcu_data(match_id, lcu_data)
        except Exception as e:
            await event_bus.publish("game.lcu_fetch_error", {
                "match_id": match_id,
                "error": str(e),
            })

    async def _broadcast_status(self, state: GameState) -> None:
        """Publica status de jogo."""
        await event_bus.publish("game.status", {
            "match_id": state.match_id,
            "phase": state.phase.value,
            "lcu_game_id": state.lcu_game_id,
        })
    
    async def _process_lcu_data(self, match_id: int, lcu_data: dict) -> None:
        """Processa dados recebidos do LCU."""
        state = self._active_games.get(match_id)
        if not state:
            return
        
        # Extrai fase do jogo
        phase_str = lcu_data.get("gamePhase", "")
        try:
            phase = GamePhase(phase_str)
            if phase != state.phase:
                await self.update_phase(match_id, phase)
        except ValueError:
            pass
        
        # Verifica se jogo terminou
        if phase_str in ["EndOfGame", "PreEndOfGame", "WaitingForStats"]:
            await self._detect_game_end(match_id, lcu_data)
    
    async def _detect_game_end(self, match_id: int, lcu_data: dict) -> None:
        """Detecta e processa fim de jogo."""
        state = self._active_games.get(match_id)
        if not state:
            return
        
        # Extrai resultado
        # Estrutura esperada do LCU varia, este é um exemplo simplificado
        winner_team = lcu_data.get("winningTeam")
        
        if winner_team:
            winner = TeamSide.BLUE if winner_team == 100 else TeamSide.RED
            
            stats = {
                "blue_kills": lcu_data.get("teams", [{}])[0].get("kills", 0),
                "red_kills": lcu_data.get("teams", [{}, {}])[1].get("kills", 0),
            }
            
            await self.finalize_game(match_id, winner, stats)
    
    async def _handle_timeout(self, match_id: int) -> None:
        """Trata timeout de partida muito longa."""
        await event_bus.publish("game.timeout", {
            "match_id": match_id,
            "max_duration_seconds": self.MAX_GAME_DURATION_SECONDS,
        })
        
        # Para monitoramento mas não finaliza
        await self.stop_monitoring(match_id)
    
    async def get_active_games(self) -> list[dict]:
        """
        Retorna lista de jogos sendo monitorados.
        Usado pela task de monitoramento.
        """
        async with self._lock:
            return [
                {
                    "match_id": state.match_id,
                    "started_at": state.started_at,
                    "phase": state.phase.value,
                    "lcu_game_id": state.lcu_game_id,
                }
                for state in self._active_games.values()
                if state.is_monitoring
            ]
    
    async def check_game_status(self, match_id: int) -> dict:
        """
        Verifica status de uma partida.
        Retorna informações sobre estado atual e se completou.
        """
        state = self._active_games.get(match_id)
        if not state:
            return {"completed": False, "error": "Game not found"}
        
        # Se não há fetcher LCU, retorna estado atual
        if not self._lcu_fetcher or not state.lcu_game_id:
            return {
                "completed": False,
                "phase": state.phase.value,
                "match_id": match_id,
            }
        
        # Tenta buscar do LCU
        try:
            lcu_data = await self._lcu_fetcher(state.lcu_game_id)
            if not lcu_data:
                return {"completed": False, "phase": state.phase.value}
            
            phase = lcu_data.get("gamePhase", "")
            completed = phase in ["EndOfGame", "PreEndOfGame", "WaitingForStats"]
            
            if completed:
                winner_team = lcu_data.get("winningTeam")
                winner_label = None
                if winner_team == 100:
                    winner_label = "blue"
                elif winner_team:
                    winner_label = "red"

                return {
                    "completed": True,
                    "winner_team": winner_label,
                    "game_data": lcu_data,
                    "duration": lcu_data.get("gameDuration", 0),
                }
            
            return {"completed": False, "phase": phase}
            
        except Exception as e:
            return {"completed": False, "error": str(e)}
    
    async def process_game_result(
        self, 
        match_id: int, 
        winner_team: str,
        game_data: Optional[dict] = None,
    ) -> None:
        """
        Processa resultado do jogo.
        Chamado pela task quando detecta fim de partida.
        """
        winner = TeamSide.BLUE if winner_team == "blue" else TeamSide.RED
        
        stats = {}
        if game_data:
            teams = game_data.get("teams", [{}, {}])
            stats["blue_kills"] = teams[0].get("kills", 0) if teams else 0
            stats["red_kills"] = teams[1].get("kills", 0) if len(teams) > 1 else 0
        
        await self.finalize_game(match_id, winner, stats)
    
    async def handle_timeout(self, match_id: int) -> None:
        """
        Processa timeout de partida.
        Método público para a task de monitoramento.
        """
        await self._handle_timeout(match_id)


# Factory function para dependency injection
_game_monitoring_service: Optional[GameMonitoringService] = None


def get_game_monitoring_service() -> GameMonitoringService:
    """Retorna instância singleton do GameMonitoringService."""
    global _game_monitoring_service
    if _game_monitoring_service is None:
        _game_monitoring_service = GameMonitoringService()
    return _game_monitoring_service
