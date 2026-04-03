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
        self._match_completer: Optional[Callable[[int, TeamSide, dict[str, Any]], Any]] = None
    
    def set_lcu_fetcher(self, fetcher: Callable[[int], Any]) -> None:
        """Define função para buscar dados do LCU."""
        self._lcu_fetcher = fetcher

    def set_match_completer(
        self,
        completer: Callable[[int, TeamSide, dict[str, Any]], Any],
    ) -> None:
        """Define callback para concluir partida persistindo resultado."""
        self._match_completer = completer
    
    async def start_monitoring(
        self,
        match_id: int,
        lcu_game_id: Optional[int] = None,
        started_at: Optional[datetime] = None,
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
                started_at=started_at or _utcnow(),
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
                monitoring_task = self._monitoring_tasks[match_id]
                if monitoring_task is not asyncio.current_task():
                    monitoring_task.cancel()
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
        publish_event: bool = False,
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
                monitoring_task = self._monitoring_tasks[match_id]
                if monitoring_task is not asyncio.current_task():
                    monitoring_task.cancel()
                del self._monitoring_tasks[match_id]
            
            # Remove do tracking
            if match_id in self._active_games:
                del self._active_games[match_id]
            
            if publish_event:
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
        if not state.is_monitoring:
            return

        tracked_state = self._active_games.get(state.match_id)
        if tracked_state is not state:
            return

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
        if phase_str in ["EndOfGame", "PreEndOfGame", "WaitingForStats"] or self._extract_completed_result(lcu_data):
            await self._detect_game_end(match_id, lcu_data)
    
    async def _detect_game_end(self, match_id: int, lcu_data: dict) -> None:
        """Detecta e processa fim de jogo."""
        state = self._active_games.get(match_id)
        if not state:
            return
        
        # Extrai resultado
        # Estrutura esperada do LCU varia, este é um exemplo simplificado
        completed_result = self._extract_completed_result(lcu_data)
        if not completed_result:
            return

        if self._match_completer is not None:
            try:
                await self._match_completer(
                    match_id,
                    completed_result["winner"],
                    lcu_data,
                )
                return
            except Exception as exc:
                await event_bus.publish(
                    "game.completion_error",
                    {
                        "match_id": match_id,
                        "error": str(exc),
                    },
                )
                return

        await self.finalize_game(
            match_id,
            completed_result["winner"],
            completed_result["stats"],
            publish_event=True,
        )
    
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
            
            phase = lcu_data.get("gamePhase", state.phase.value)
            completed_result = self._extract_completed_result(lcu_data)
            completed = (
                phase in ["EndOfGame", "PreEndOfGame", "WaitingForStats"]
                or completed_result is not None
            )
            
            if completed:
                winner_label = (
                    completed_result["winner_label"]
                    if completed_result is not None
                    else None
                )
                duration = (
                    completed_result["duration"]
                    if completed_result is not None
                    else self._coerce_duration(lcu_data.get("gameDuration"))
                )

                return {
                    "completed": True,
                    "winner_team": winner_label,
                    "game_data": lcu_data,
                    "duration": duration,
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
            completed_result = self._extract_completed_result(game_data)
            if completed_result:
                stats = completed_result["stats"]
        
        await self.finalize_game(match_id, winner, stats, publish_event=True)
    
    async def handle_timeout(self, match_id: int) -> None:
        """
        Processa timeout de partida.
        Método público para a task de monitoramento.
        """
        await self._handle_timeout(match_id)


    @staticmethod
    def _extract_completed_result(lcu_data: dict[str, Any]) -> Optional[dict[str, Any]]:
        """Extrai vencedor e estatisticas de payloads live ou match-history do LCU."""
        winner = GameMonitoringService._extract_winner_side(lcu_data)
        if winner is None:
            return None

        blue_kills, red_kills = GameMonitoringService._extract_team_kills(lcu_data)
        return {
            "winner": winner,
            "winner_label": "blue" if winner == TeamSide.BLUE else "red",
            "duration": GameMonitoringService._coerce_duration(
                lcu_data.get("gameDuration", lcu_data.get("gameLength", 0))
            ),
            "stats": {
                "blue_kills": blue_kills,
                "red_kills": red_kills,
            },
        }

    @staticmethod
    def _extract_winner_side(lcu_data: dict[str, Any]) -> Optional[TeamSide]:
        """Resolve o vencedor em formatos diferentes de payload do LCU."""
        winner = GameMonitoringService._normalize_team_side(
            lcu_data.get("winningTeam")
        )
        if winner is not None:
            return winner

        for team in lcu_data.get("teams", []):
            if team.get("win") == "Win" or bool(team.get("isWinner")):
                return GameMonitoringService._normalize_team_side(team.get("teamId"))

        for participant in lcu_data.get("participants", []):
            stats = participant.get("stats", {})
            if stats.get("win") is True or participant.get("win") is True:
                return GameMonitoringService._normalize_team_side(
                    participant.get("teamId")
                )

        return None

    @staticmethod
    def _extract_team_kills(lcu_data: dict[str, Any]) -> tuple[int, int]:
        """Extrai kills por lado, com fallback para somar participants."""
        kills_by_side = {
            TeamSide.BLUE: 0,
            TeamSide.RED: 0,
        }
        found_team_kills = False

        for index, team in enumerate(lcu_data.get("teams", [])):
            team_side = GameMonitoringService._normalize_team_side(team.get("teamId"))
            if team_side is None and index < 2:
                team_side = TeamSide.BLUE if index == 0 else TeamSide.RED

            kills = team.get("kills")
            if team_side is None or not isinstance(kills, (int, float)):
                continue

            kills_by_side[team_side] = int(kills)
            found_team_kills = True

        if found_team_kills:
            return (
                kills_by_side[TeamSide.BLUE],
                kills_by_side[TeamSide.RED],
            )

        for participant in lcu_data.get("participants", []):
            team_side = GameMonitoringService._normalize_team_side(
                participant.get("teamId")
            )
            if team_side is None:
                continue

            participant_stats = participant.get("stats", {})
            kills = participant_stats.get("kills", participant.get("kills"))
            if isinstance(kills, (int, float)):
                kills_by_side[team_side] += int(kills)

        return (
            kills_by_side[TeamSide.BLUE],
            kills_by_side[TeamSide.RED],
        )

    @staticmethod
    def _normalize_team_side(team_id: Any) -> Optional[TeamSide]:
        """Normaliza teamId do LCU para TeamSide interno."""
        if team_id in (100, 1, "100", "1"):
            return TeamSide.BLUE
        if team_id in (200, 2, "200", "2"):
            return TeamSide.RED
        return None

    @staticmethod
    def _coerce_duration(value: Any) -> int:
        """Converte duracao retornada pelo LCU para inteiro seguro."""
        if isinstance(value, bool):
            return 0
        if isinstance(value, (int, float)):
            return int(value)
        if isinstance(value, str):
            try:
                return int(float(value))
            except ValueError:
                return 0
        return 0


# Factory function para dependency injection
_game_monitoring_service: Optional[GameMonitoringService] = None


def get_game_monitoring_service() -> GameMonitoringService:
    """Retorna instância singleton do GameMonitoringService."""
    global _game_monitoring_service
    if _game_monitoring_service is None:
        _game_monitoring_service = GameMonitoringService()
    return _game_monitoring_service
