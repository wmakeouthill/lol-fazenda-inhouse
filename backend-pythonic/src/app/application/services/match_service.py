"""
Match Service

Serviço de gerenciamento de partidas.
"""

from copy import deepcopy
from datetime import datetime, timezone
import logging
from typing import Any, Optional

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
from app.infrastructure.cache.concurrency import DistributedLock, event_bus, match_stage_lock

logger = logging.getLogger(__name__)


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
            await acceptance_service.cancel(match_id, "draft_started")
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
        # linha travada: um cancelamento junto não é sobrescrito
        match = await self._match_repo.get_by_id_for_update(match_id)
        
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

        # Publica evento para que o Discord bridge limpe os canais temporários
        await event_bus.publish("game.ended", {
            "match_id": match_id,
            "matchId": match_id,
            "winner": winner_team,
        })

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
        await self._match_repo.commit()  # sem conexão presa enquanto espera a trava
        # formação em curso termina antes: o match.found não sai depois do cancelamento
        async with DistributedLock("formation").acquire():
            match = await self._match_repo.get_by_id(match_id)
        
            if not match:
                raise MatchNotFoundError(match_id)

            if match.match_status == MatchStatus.COMPLETED:
                raise MatchAlreadyStartedError(match_id)

            if match.match_status == MatchStatus.CANCELLED:
                return self._to_response(match)

            cancel_reason = reason or "cancelled"

            if match.match_status == MatchStatus.ACCEPTING:
                from app.application.services.match_acceptance_service import (
                    get_match_acceptance_service,
                )

                acceptance = get_match_acceptance_service()
                await self._match_repo.commit()  # solta a conexão antes de abrir outra
                cancelled = await acceptance.cancel_while_accepting(match_id, cancel_reason)
                if cancelled is not None:
                    # avisa antes de remover o aceite: o aviso usa as sessões guardadas nele
                    await self.publish_cancel_event(
                        cancelled, MatchStatus.ACCEPTING, cancel_reason
                    )
                    await acceptance.cancel(match_id, cancel_reason)
                    return self._to_response(cancelled)
                # saiu do aceite nesse meio tempo: cancela a etapa em que está agora

        async with match_stage_lock(match_id).acquire():
            match = await self._match_repo.get_by_id_for_update(match_id)
            if not match:
                raise MatchNotFoundError(match_id)
            previous_status = match.match_status
            if previous_status == MatchStatus.COMPLETED:
                raise MatchAlreadyStartedError(match_id)
            if previous_status == MatchStatus.CANCELLED:
                return self._to_response(match)

            self._mark_match_as_cancelled(match, cancel_reason)
            match.match_status = MatchStatus.CANCELLED
            match.completed_at = datetime.now(timezone.utc)
            match.bump_version()
            updated = await self._match_repo.update(match)
            await self._update_players_state(match, PlayerState.IDLE)
            await self._match_repo.commit()

        # só depois de gravado: quem consultar ao receber o aviso já vê cancelada
        await self._cleanup_runtime_state(match_id, previous_status, cancel_reason)
        await self.publish_cancel_event(updated, previous_status, cancel_reason)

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
                await self.cancel(match.id, "stale_cleanup")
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

    async def _cleanup_runtime_state(
        self,
        match_id: int,
        status: MatchStatus,
        reason: str,
    ) -> None:
        try:
            if status in (MatchStatus.PENDING, MatchStatus.ACCEPTING):
                from app.application.services.match_acceptance_service import (
                    get_match_acceptance_service,
                )

                await get_match_acceptance_service().cancel(match_id, reason)
                return

            if status == MatchStatus.DRAFT:
                from app.application.services.draft_service import get_draft_service

                await get_draft_service().cancel_draft(
                    match_id,
                    reason=reason,
                    broadcast=False,
                )
                return

            if status == MatchStatus.IN_PROGRESS:
                from app.application.services.game_monitoring_service import (
                    get_game_monitoring_service,
                )

                await get_game_monitoring_service().stop_monitoring(match_id)
        except Exception:
            logger.warning(
                "[MatchService] Falha ao limpar estado runtime da partida %s",
                match_id,
                exc_info=True,
            )

    def _mark_match_as_cancelled(self, match: Match, reason: str) -> None:
        if reason and not match.description:
            match.description = reason

        pick_ban_data = deepcopy(match.pick_ban_data or {})
        if not isinstance(pick_ban_data, dict):
            return

        pick_ban_data["status"] = MatchStatus.CANCELLED.value
        pick_ban_data["phase"] = MatchStatus.CANCELLED.value
        pick_ban_data["matchId"] = match.id
        pick_ban_data["cancelReason"] = reason
        if not isinstance(pick_ban_data.get("teams"), dict):
            pick_ban_data["teams"] = self._build_fallback_teams_payload(match)
        match.pick_ban_data = pick_ban_data

    async def publish_cancel_event(
        self,
        match: Match,
        previous_status: MatchStatus,
        reason: str,
    ) -> None:
        await event_bus.publish(
            self._resolve_cancel_event_type(previous_status),
            self._build_cancel_event_payload(match, reason),
        )

    def _build_cancel_event_payload(
        self,
        match: Match,
        reason: str,
    ) -> dict[str, Any]:
        teams = self._build_cancel_teams_payload(match)
        players = list(match.all_players)
        pick_ban_data = deepcopy(match.pick_ban_data or {})
        if isinstance(pick_ban_data, dict):
            pick_ban_data.setdefault("teams", deepcopy(teams))
            pick_ban_data["status"] = MatchStatus.CANCELLED.value
            pick_ban_data["phase"] = MatchStatus.CANCELLED.value
            pick_ban_data["matchId"] = match.id

        return {
            "match_id": match.id,
            "matchId": match.id,
            "reason": reason,
            "version": int((match.pick_ban_data or {}).get("version") or 0),
            "status": MatchStatus.CANCELLED.value,
            "players": players,
            "recipients": players,
            "team1": deepcopy(teams["blue"]["players"]),
            "team2": deepcopy(teams["red"]["players"]),
            "teams": teams,
            "pickBanData": pick_ban_data,
        }

    def _build_cancel_teams_payload(self, match: Match) -> dict[str, Any]:
        pick_ban_data = match.pick_ban_data or {}
        teams = pick_ban_data.get("teams") if isinstance(pick_ban_data, dict) else None
        if isinstance(teams, dict):
            blue_players = teams.get("blue", {}).get("players")
            red_players = teams.get("red", {}).get("players")
            if isinstance(blue_players, list) and isinstance(red_players, list):
                return {
                    "blue": {"players": deepcopy(blue_players)},
                    "red": {"players": deepcopy(red_players)},
                }

        return self._build_fallback_teams_payload(match)

    def _build_fallback_teams_payload(self, match: Match) -> dict[str, Any]:
        return {
            "blue": {"players": list(match.team1_players)},
            "red": {"players": list(match.team2_players)},
        }

    @staticmethod
    def _resolve_cancel_event_type(status: MatchStatus) -> str:
        if status == MatchStatus.DRAFT:
            return "draft.cancelled"
        if status == MatchStatus.IN_PROGRESS:
            return "game.cancelled"
        return "match.cancelled"
    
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
            lcu_match_data=match.lcu_match_data,
            actual_winner=match.actual_winner,
        )

    def _parse_status(self, status: str) -> MatchStatus:
        """Converte status string para enum, com fallback seguro."""
        try:
            return MatchStatus(status)
        except ValueError:
            return MatchStatus(status.lower())
