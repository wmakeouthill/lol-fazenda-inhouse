"""
Match Vote Service

Serviço de votação para vincular partidas do sistema com jogos do LCU.
"""

import asyncio
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from app.domain.names import normalize_identity
from app.domain.enums.team_side import TeamSide
from app.domain.exceptions import (
    MatchNotFoundError,
    PlayerNotInMatchError,
    ValidationError,
)
from app.infrastructure.cache.concurrency import event_bus


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class Vote:
    """Um voto individual."""
    
    summoner_name: str
    lcu_game_id: int
    weight: float = 1.0
    timestamp: datetime = field(default_factory=_utcnow)


@dataclass
class VoteSession:
    """Sessão de votação para uma partida."""
    
    match_id: int
    players: set[str]
    votes: dict[str, Vote] = field(default_factory=dict)  # summoner -> vote
    started_at: datetime = field(default_factory=_utcnow)
    timeout_seconds: int = 120
    threshold_percentage: float = 0.6  # 60% dos votos concordam
    
    @property
    def is_expired(self) -> bool:
        elapsed = (_utcnow() - self.started_at).total_seconds()
        return elapsed > self.timeout_seconds
    
    @property
    def vote_count(self) -> int:
        return len(self.votes)
    
    @property
    def total_voters(self) -> int:
        return len(self.players)

    @property
    def required_votes(self) -> int:
        return max(1, math.ceil(self.total_voters * self.threshold_percentage))
    
    def get_vote_distribution(self) -> dict[int, float]:
        """Retorna distribuição de votos por game_id (soma de pesos)."""
        distribution: dict[int, float] = {}
        for vote in self.votes.values():
            game_id = vote.lcu_game_id
            distribution[game_id] = distribution.get(game_id, 0) + vote.weight
        return distribution
    
    def get_winning_game_id(self) -> Optional[int]:
        """
        Retorna game_id vencedor se atingiu threshold.
        
        Returns:
            game_id vencedor ou None se não atingiu threshold
        """
        if not self.votes:
            return None
        
        distribution = self.get_vote_distribution()
        required_votes = self.required_votes
        eligible = [
            game_id
            for game_id, weight in distribution.items()
            if weight >= required_votes
        ]
        if eligible:
            return max(eligible, key=lambda game_id: distribution[game_id])

        return None


@dataclass
class VoteResult:
    """Resultado de um voto."""
    
    success: bool
    match_id: int
    summoner_name: str
    lcu_game_id: int
    current_votes: int
    total_players: int
    has_consensus: bool
    vote_weight: float = 1.0
    current_weighted_votes: float = 0.0
    required_votes: int = 0
    winning_game_id: Optional[int] = None
    vote_distribution: dict[int, float] = field(default_factory=dict)
    voted_players: list[str] = field(default_factory=list)
    error: Optional[str] = None


class MatchVoteService:
    """
    Serviço de votação para vinculação de partidas.
    
    Responsabilidades:
    - Criar sessão de votação
    - Processar votos com peso
    - Detectar consenso
    - Vincular partida ao game_id vencedor
    """
    
    DEFAULT_TIMEOUT_SECONDS = 120
    DEFAULT_THRESHOLD = 0.6
    
    # Pesos de voto
    NORMAL_VOTE_WEIGHT = 1.0
    SPECIAL_USER_WEIGHT = 6.0
    SPECIAL_USER_AUTO_LINK_THRESHOLD = 6.0
    
    def __init__(
        self,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
        threshold: float = DEFAULT_THRESHOLD,
    ):
        self._timeout_seconds = timeout_seconds
        self._threshold = threshold
        self._sessions: dict[int, VoteSession] = {}
        self._special_users: set[str] = set()
        self._lock = asyncio.Lock()
        self._timeout_tasks: dict[int, asyncio.Task] = {}
    
    def add_special_user(self, summoner_name: str) -> None:
        """Adiciona usuário especial (voto com peso maior)."""
        self._special_users.add(summoner_name)
    
    def remove_special_user(self, summoner_name: str) -> None:
        """Remove usuário especial."""
        self._special_users.discard(summoner_name)
    
    def set_special_users(self, summoner_names: list[str]) -> None:
        """Define lista de usuários especiais."""
        self._special_users = set(summoner_names)
    
    async def create_session(
        self,
        match_id: int,
        players: list[str],
        timeout_seconds: Optional[int] = None,
        threshold: Optional[float] = None,
    ) -> VoteSession:
        """
        Cria sessão de votação para uma partida.
        
        Args:
            match_id: ID da partida
            players: Lista de jogadores que podem votar
            timeout_seconds: Timeout customizado
            threshold: Threshold customizado para consenso
        
        Returns:
            Sessão de votação criada
        """
        async with self._lock:
            existing = self._sessions.get(match_id)
            if existing:
                return existing

            session = VoteSession(
                match_id=match_id,
                players=set(players),
                timeout_seconds=timeout_seconds or self._timeout_seconds,
                threshold_percentage=threshold or self._threshold,
            )
            
            self._sessions[match_id] = session
            
            # Inicia timeout task
            task = asyncio.create_task(self._timeout_task(match_id))
            self._timeout_tasks[match_id] = task
            
            await event_bus.publish("vote.session_created", {
                "match_id": match_id,
                "players": list(players),
                "timeout_seconds": session.timeout_seconds,
            })
            
            return session
    
    async def vote(
        self,
        match_id: int,
        summoner_name: str,
        lcu_game_id: int,
        vote_weight: Optional[float] = None,
    ) -> VoteResult:
        """
        Registra um voto.
        
        Args:
            match_id: ID da partida
            summoner_name: Nome do votante
            lcu_game_id: ID do jogo no LCU
        
        Returns:
            Resultado do voto
        """
        async with self._lock:
            session = self._sessions.get(match_id)
            
            # Validações
            if not session:
                raise MatchNotFoundError(match_id)

            player_name = self._resolve_player_name(session, summoner_name)
            if player_name is None:
                raise PlayerNotInMatchError(summoner_name, match_id)
            
            if session.is_expired:
                raise ValidationError(f"Sessão de votação expirada para partida {match_id}")
            
            # Determina peso do voto
            weight = (
                float(vote_weight)
                if vote_weight is not None
                else (
                    self.SPECIAL_USER_WEIGHT
                    if player_name in self._special_users
                    else self.NORMAL_VOTE_WEIGHT
                )
            )
            
            # Registra voto (sobrescreve se já votou)
            session.votes[player_name] = Vote(
                summoner_name=player_name,
                lcu_game_id=lcu_game_id,
                weight=weight,
            )

            distribution = session.get_vote_distribution()
            current_weighted_votes = distribution.get(lcu_game_id, 0.0)
            required_votes = session.required_votes
            winning_game_id = session.get_winning_game_id()
            has_consensus = winning_game_id is not None

            if (
                not has_consensus
                and self._should_auto_link_special_vote(weight)
            ):
                # Paridade com o fluxo legado: voto especial suficientemente
                # forte encerra a votação imediatamente para viabilizar
                # testes/admin sem depender de mais jogadores.
                winning_game_id = lcu_game_id
                has_consensus = True
                required_votes = int(self.SPECIAL_USER_AUTO_LINK_THRESHOLD)
            
            result = VoteResult(
                success=True,
                match_id=match_id,
                summoner_name=player_name,
                lcu_game_id=lcu_game_id,
                current_votes=session.vote_count,
                total_players=session.total_voters,
                has_consensus=has_consensus,
                vote_weight=weight,
                current_weighted_votes=current_weighted_votes,
                required_votes=required_votes,
                winning_game_id=winning_game_id,
                vote_distribution=distribution,
                voted_players=list(session.votes.keys()),
            )
            
            # Notifica
            await event_bus.publish("vote.received", {
                "match_id": match_id,
                "summoner_name": player_name,
                "lcu_game_id": lcu_game_id,
                "weight": weight,
                "current_votes": session.vote_count,
                "current_weighted_votes": current_weighted_votes,
                "required_votes": required_votes,
                "vote_distribution": distribution,
                "has_consensus": has_consensus,
            })
            
            # Se tem consenso, finaliza sessão
            if has_consensus:
                await self._finalize_session(match_id, winning_game_id)
            
            return result
    
    async def get_session(self, match_id: int) -> Optional[VoteSession]:
        """Retorna sessão de votação."""
        async with self._lock:
            return self._sessions.get(match_id)
    
    async def get_vote_status(self, match_id: int) -> Optional[dict]:
        """Retorna status atual da votação."""
        async with self._lock:
            session = self._sessions.get(match_id)
        if not session:
            return None
        
        distribution = session.get_vote_distribution()
        winning = session.get_winning_game_id()
        
        # Calcula tempo restante
        elapsed = (_utcnow() - session.started_at).total_seconds()
        remaining = max(0, int(session.timeout_seconds - elapsed))
        
        return {
            "match_id": match_id,
            "votes_count": session.vote_count,
            "total_players": session.total_voters,
            "required_votes": session.required_votes,
            "distribution": distribution,
            "winning_game_id": winning,
            "has_consensus": winning is not None,
            "seconds_remaining": remaining,
            "is_expired": session.is_expired,
            "voted_players": list(session.votes.keys()),
            "pending_players": [
                p for p in session.players if p not in session.votes
            ],
        }
    
    async def cancel_session(self, match_id: int, reason: str = "cancelled") -> bool:
        """Cancela sessão de votação."""
        async with self._lock:
            if match_id not in self._sessions:
                return False
            
            # Cancela timeout task
            if match_id in self._timeout_tasks:
                self._timeout_tasks[match_id].cancel()
                del self._timeout_tasks[match_id]
            
            del self._sessions[match_id]
            
            await event_bus.publish("vote.session_cancelled", {
                "match_id": match_id,
                "reason": reason,
            })
            
            return True
    
    async def force_link(
        self,
        match_id: int,
        lcu_game_id: int,
        by_admin: str,
    ) -> bool:
        """
        Força vinculação sem votação (admin only).
        
        Args:
            match_id: ID da partida
            lcu_game_id: ID do jogo no LCU
            by_admin: Nome do admin
        
        Returns:
            True se vinculou com sucesso
        """
        await event_bus.publish("vote.force_link", {
            "match_id": match_id,
            "lcu_game_id": lcu_game_id,
            "by_admin": by_admin,
        })
        
        # Finaliza sessão se existir
        if match_id in self._sessions:
            await self._finalize_session(match_id, lcu_game_id, forced=True)
        
        return True
    
    # === Private Methods ===
    
    async def _timeout_task(self, match_id: int) -> None:
        """Task que gerencia timeout da votação."""
        session = self._sessions.get(match_id)
        if not session:
            return
        
        await asyncio.sleep(session.timeout_seconds)
        
        # Verifica se ainda existe
        session = self._sessions.get(match_id)
        if not session:
            return
        
        # Timeout - tenta usar voto majoritário
        winning = session.get_winning_game_id()
        
        if winning:
            await self._finalize_session(match_id, winning, timed_out=True)
        else:
            # Sem consenso - notifica e mantém sessão aberta para link manual
            await event_bus.publish("vote.timeout_no_consensus", {
                "match_id": match_id,
                "distribution": session.get_vote_distribution(),
            })
    
    async def _finalize_session(
        self,
        match_id: int,
        winning_game_id: int,
        timed_out: bool = False,
        forced: bool = False,
    ) -> None:
        """Finaliza sessão de votação."""
        # Cancela timeout se existir
        if match_id in self._timeout_tasks:
            self._timeout_tasks[match_id].cancel()
            del self._timeout_tasks[match_id]
        
        # Remove sessão
        session = self._sessions.pop(match_id, None)
        
        await event_bus.publish("vote.session_completed", {
            "match_id": match_id,
            "winning_game_id": winning_game_id,
            "timeout": timed_out,
            "forced": forced,
            "final_votes": session.vote_count if session else 0,
        })

    def _resolve_player_name(
        self,
        session: VoteSession,
        summoner_name: str,
    ) -> Optional[str]:
        if summoner_name in session.players:
            return summoner_name

        normalized = normalize_identity(summoner_name)
        for player_name in session.players:
            if normalize_identity(player_name) == normalized:
                return player_name
        return None

    def _should_auto_link_special_vote(self, weight: float) -> bool:
        """Replica o bypass de fechamento usado para special user no legado."""
        return float(weight) >= self.SPECIAL_USER_AUTO_LINK_THRESHOLD


# Factory function para dependency injection
_vote_service: Optional[MatchVoteService] = None


def get_match_vote_service() -> MatchVoteService:
    """Retorna instância singleton do MatchVoteService."""
    global _vote_service
    if _vote_service is None:
        _vote_service = MatchVoteService()
    return _vote_service
