"""
Match Service

Serviço de gerenciamento de partidas.
"""

from datetime import datetime, timezone
from typing import Optional

from app.domain.entities.match import Match
from app.domain.enums.match_status import MatchStatus
from app.domain.enums.player_state import PlayerState
from app.domain.exceptions import (
    InvalidMatchStatusError,
    MatchAlreadyStartedError,
    MatchNotFoundError,
    PlayerNotInMatchError,
)
from app.domain.repositories.match_repository import MatchRepository
from app.domain.repositories.player_repository import PlayerRepository
from app.domain.schemas.match_schema import (
    MatchCreate,
    MatchHistory,
    MatchResponse,
    MatchUpdate,
)


class MatchService:
    """
    Serviço de gerenciamento de partidas.
    
    Responsável por:
    - Consultas de partidas
    - Transições de status
    - Cancelamento/finalização
    """
    
    def __init__(
        self,
        match_repo: MatchRepository,
        player_repo: PlayerRepository,
    ):
        self._match_repo = match_repo
        self._player_repo = player_repo
    
    async def get_by_id(self, match_id: int) -> MatchResponse:
        """
        Busca partida pelo ID.
        
        Raises:
            MatchNotFoundError: Partida não encontrada
        """
        match = await self._match_repo.get_by_id(match_id)
        
        if not match:
            raise MatchNotFoundError(match_id)
        
        return self._to_response(match)
    
    async def get_active(self) -> list[MatchResponse]:
        """Lista partidas ativas (não finalizadas)."""
        matches = await self._match_repo.get_active()
        return [self._to_response(m) for m in matches]
    
    async def get_all(
        self,
        skip: int = 0,
        limit: int = 20,
        status: Optional[MatchStatus] = None,
    ) -> list[MatchResponse]:
        """Lista partidas com paginação e filtro."""
        if status:
            matches = await self._match_repo.get_by_status(status)
            matches = list(matches)[skip:skip + limit]
        else:
            matches = await self._match_repo.get_all(skip=skip, limit=limit)
        
        return [self._to_response(m) for m in matches]
    
    async def get_player_matches(
        self,
        summoner_name: str,
        limit: int = 50,
    ) -> list[MatchResponse]:
        """Lista partidas de um jogador."""
        matches = await self._match_repo.get_by_player(summoner_name, limit=limit)
        return [self._to_response(m) for m in matches]
    
    async def get_current_match(
        self,
        summoner_name: str,
    ) -> Optional[MatchResponse]:
        """Busca partida ativa do jogador."""
        match = await self._match_repo.get_current_match_for_player(summoner_name)
        return self._to_response(match) if match else None
    
    async def start_draft(self, match_id: int) -> MatchResponse:
        """
        Inicia fase de draft da partida.
        
        Transição: ACCEPTING -> DRAFT
        
        Raises:
            MatchNotFoundError: Partida não encontrada
            InvalidMatchStatusError: Status não permite transição
        """
        match = await self._match_repo.get_by_id(match_id)
        
        if not match:
            raise MatchNotFoundError(match_id)
        
        if match.match_status != MatchStatus.ACCEPTING:
            raise InvalidMatchStatusError(
                match_id,
                str(match.status),
                MatchStatus.ACCEPTING.value,
            )

        match.match_status = MatchStatus.DRAFT
        updated = await self._match_repo.update(match)

        # Limpa estados voláteis relacionados (aceitação/draft)
        try:
            from app.application.services.match_acceptance_service import (
                get_match_acceptance_service,
            )
            from app.infrastructure.cache.state_manager import state_manager

            acceptance_service = get_match_acceptance_service()
            await acceptance_service.cancel(match_id, reason or "cancelled")
            await state_manager.remove_draft(match_id)
        except Exception:
            # Não bloqueia cancelamento se cache falhar
            pass
        
        # Atualiza estado dos jogadores
        await self._update_players_state(match, PlayerState.IN_DRAFT)
        
        return self._to_response(updated)
    
    async def start_game(self, match_id: int) -> MatchResponse:
        """
        Inicia a partida (após draft).
        
        Transição: DRAFT -> IN_PROGRESS
        
        Raises:
            MatchNotFoundError: Partida não encontrada
            InvalidMatchStatusError: Status não permite transição
        """
        match = await self._match_repo.get_by_id(match_id)
        
        if not match:
            raise MatchNotFoundError(match_id)
        
        if match.match_status != MatchStatus.DRAFT:
            raise InvalidMatchStatusError(
                match_id,
                str(match.status),
                MatchStatus.DRAFT.value,
            )

        match.match_status = MatchStatus.IN_PROGRESS
        updated = await self._match_repo.update(match)
        
        # Atualiza estado dos jogadores
        await self._update_players_state(match, PlayerState.IN_GAME)
        
        return self._to_response(updated)
    
    async def end_match(
        self,
        match_id: int,
        winner_team: int,
    ) -> MatchResponse:
        """
        Finaliza a partida com resultado.
        
        Transição: IN_PROGRESS -> COMPLETED
        
        Args:
            match_id: ID da partida
            winner_team: "blue" ou "red"
            
        Raises:
            MatchNotFoundError: Partida não encontrada
            InvalidMatchStatusError: Status não permite transição
        """
        match = await self._match_repo.get_by_id(match_id)
        
        if not match:
            raise MatchNotFoundError(match_id)
        
        if match.match_status != MatchStatus.IN_PROGRESS:
            raise InvalidMatchStatusError(
                match_id,
                str(match.status),
                MatchStatus.IN_PROGRESS.value,
            )
        
        # Define vencedor
        match.winner_team = winner_team
        match.match_status = MatchStatus.COMPLETED
        match.completed_at = datetime.now(timezone.utc)
        
        updated = await self._match_repo.update(match)
        
        # Atualiza estatísticas dos jogadores
        await self._update_player_stats(match, winner_team)
        
        # Libera jogadores
        await self._update_players_state(match, PlayerState.IDLE)
        
        return self._to_response(updated)
    
    async def cancel(
        self,
        match_id: int,
        reason: Optional[str] = None,
    ) -> MatchResponse:
        """
        Cancela uma partida.
        
        Transição: * -> CANCELLED (exceto COMPLETED)
        
        Raises:
            MatchNotFoundError: Partida não encontrada
            MatchAlreadyStartedError: Não pode cancelar partida finalizada
        """
        match = await self._match_repo.get_by_id(match_id)
        
        if not match:
            raise MatchNotFoundError(match_id)
        
        if match.match_status == MatchStatus.COMPLETED:
            raise MatchAlreadyStartedError(match_id)

        if reason and not match.description:
            match.description = reason

        match.match_status = MatchStatus.CANCELLED
        match.completed_at = datetime.now(timezone.utc)
        
        updated = await self._match_repo.update(match)
        
        # Libera jogadores
        await self._update_players_state(match, PlayerState.IDLE)
        
        return self._to_response(updated)
    
    async def cleanup_stale(self, older_than_minutes: int = 60) -> int:
        """
        Limpa partidas travadas.
        
        Returns:
            Número de partidas limpas
        """
        stale = await self._match_repo.get_stale_matches(older_than_minutes)
        
        count = 0
        for match in stale:
            if match.match_status not in (MatchStatus.COMPLETED, MatchStatus.CANCELLED):
                match.match_status = MatchStatus.CANCELLED
                match.completed_at = datetime.now(timezone.utc)
                await self._match_repo.update(match)
                await self._update_players_state(match, PlayerState.IDLE)
                try:
                    from app.application.services.match_acceptance_service import (
                        get_match_acceptance_service,
                    )
                    from app.infrastructure.cache.state_manager import state_manager

                    acceptance_service = get_match_acceptance_service()
                    await acceptance_service.cancel(match.id, "stale_cleanup")
                    await state_manager.remove_draft(match.id)
                except Exception:
                    pass
                count += 1
        
        return count

    async def create(self, data: MatchCreate) -> MatchResponse:
        """Cria uma partida manualmente."""
        match = Match(
            status=MatchStatus.PENDING.value,
            created_by=data.created_by,
            game_mode=data.game_mode,
        )
        match.team1_players = data.team1_players
        match.team2_players = data.team2_players

        saved = await self._match_repo.add(match)
        return self._to_response(saved)

    async def update(
        self,
        match_id: int,
        data: MatchUpdate,
    ) -> MatchResponse:
        """Atualiza uma partida."""
        match = await self._match_repo.get_by_id(match_id)
        if not match:
            raise MatchNotFoundError(match_id)

        if data.title is not None:
            match.title = data.title
        if data.description is not None:
            match.description = data.description
        if data.status is not None:
            match.match_status = MatchStatus(data.status.lower())
        if data.winner_team is not None:
            match.winner_team = data.winner_team
        if data.lcu_game_id is not None:
            match.riot_game_id = str(data.lcu_game_id)

        updated = await self._match_repo.update(match)
        return self._to_response(updated)

    async def get_history(self, match_id: int) -> MatchHistory:
        """Retorna histórico resumido da partida."""
        match = await self._match_repo.get_by_id(match_id)
        if not match:
            raise MatchNotFoundError(match_id)

        return MatchHistory(
            id=match.id or 0,
            title=match.title,
            status=match.status,
            winner_team=match.winner_team,
            team1_players=match.team1_players,
            team2_players=match.team2_players,
            created_at=match.created_at.isoformat() if match.created_at else "",
            completed_at=match.completed_at.isoformat() if match.completed_at else None,
            duration=match.duration,
        )

    async def remake(self, match_id: int) -> MatchResponse:
        """Cria uma nova partida baseada em uma anterior."""
        match = await self._match_repo.get_by_id(match_id)
        if not match:
            raise MatchNotFoundError(match_id)

        remake = Match(
            status=MatchStatus.PENDING.value,
            created_by=match.created_by,
            game_mode=match.game_mode,
            title=f"{match.title or 'Match'} (remake)",
            description=match.description,
        )
        remake.team1_players = match.team1_players
        remake.team2_players = match.team2_players

        saved = await self._match_repo.add(remake)
        return self._to_response(saved)
    
    async def _update_players_state(
        self,
        match: Match,
        new_state: PlayerState,
    ) -> None:
        """Atualiza estado de todos os jogadores da partida."""
        all_players = match.all_players
        await self._player_repo.bulk_update_state(all_players, new_state)
    
    async def _update_player_stats(
        self,
        match: Match,
        winner_team: int,
    ) -> None:
        """Atualiza estatísticas dos jogadores após partida."""
        team1_players = match.team1_players
        team2_players = match.team2_players

        # Define vencedores e perdedores
        if winner_team == 1:
            winners = team1_players
            losers = team2_players
        else:
            winners = team2_players
            losers = team1_players
        
        # Adiciona vitórias
        for name in winners:
            player = await self._player_repo.get_by_summoner_name(name)
            if player:
                player.add_win()
                await self._player_repo.update(player)
        
        # Adiciona derrotas
        for name in losers:
            player = await self._player_repo.get_by_summoner_name(name)
            if player:
                player.add_loss()
                await self._player_repo.update(player)
    
    def _to_response(self, match: Match) -> MatchResponse:
        """Converte entidade para DTO."""
        status = self._parse_status(match.status)
        return MatchResponse(
            id=match.id or 0,
            status=status,
            team1_players=match.team1_players,
            team2_players=match.team2_players,
            winner_team=match.winner_team,
            average_mmr_team1=match.average_mmr_team1,
            average_mmr_team2=match.average_mmr_team2,
            duration=match.duration,
            created_at=match.created_at,
            completed_at=match.completed_at,
            title=match.title,
            description=match.description,
            created_by=match.created_by,
            match_leader=match.match_leader,
            game_mode=match.game_mode,
            lp_changes=match.lp_changes,
            mmr_changes=match.mmr_changes,
            participants_data=match.participants_data,
            pick_ban_data=match.pick_ban_data,
            riot_game_id=match.riot_game_id,
            detected_by_lcu=match.detected_by_lcu,
            actual_winner=match.actual_winner,
        )

    def _parse_status(self, status: str) -> MatchStatus:
        """Converte status string para enum, com fallback seguro."""
        try:
            return MatchStatus(status)
        except ValueError:
            return MatchStatus(status.lower())
