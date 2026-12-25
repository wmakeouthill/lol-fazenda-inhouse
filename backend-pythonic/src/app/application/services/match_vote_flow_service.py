"""
Match Vote Flow Service

Orquestra o fluxo de voto de vinculacao de partida:
- valida jogador da partida
- registra voto ponderado
- publica eventos de progresso
- vincula a partida ao LCU quando houver consenso
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from collections.abc import Sequence
from typing import Any, Optional
import logging

from app.domain.names import normalize_identity
from app.application.services.game_monitoring_service import GameMonitoringService
from app.application.services.match_completion_service import MatchCompletionService
from app.application.services.match_vote_service import (
    GameReport,
    VoteResult,
    decide,
    player_key,
    read_game,
    tally,
    waiting_reason,
)
from app.application.services.session_ownership_service import is_custom_session_owner
from app.application.services.special_user_service import SpecialUserService
from app.domain.entities.match import Match
from app.domain.entities.match_vote import MatchVote
from app.domain.enums import MatchStatus
from app.domain.exceptions import MatchNotFoundError, PlayerNotInMatchError, ValidationError
from app.domain.repositories.match_repository import MatchRepository
from app.domain.repositories.match_vote_repository import MatchVoteRepository
from app.infrastructure.cache.concurrency import event_bus

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class MatchLinkResult:
    linked: bool
    lcu_game_id: int
    winner: Optional[str] = None
    actual_winner: Optional[int] = None
    reason: Optional[str] = None
    lcu_match_data: Optional[dict[str, Any]] = None


@dataclass(frozen=True)
class MatchVoteFlowResult:
    match: Match
    voter_name: str
    vote_weight: int
    vote_result: VoteResult
    should_link: bool
    linked: bool
    linked_winner: Optional[str] = None
    link_reason: Optional[str] = None


class MatchVoteFlowService:
    """Caso de uso para voto + consenso + vinculacao com LCU."""

    def __init__(
        self,
        match_repository: MatchRepository,
        vote_repository: MatchVoteRepository,
        special_user_service: SpecialUserService,
        *,
        completion_service: MatchCompletionService,
        monitoring_service: Optional[GameMonitoringService] = None,
    ) -> None:
        self._match_repository = match_repository
        self._vote_repository = vote_repository
        self._special_user_service = special_user_service
        self._monitoring_service = monitoring_service
        self._completion_service = completion_service

    async def submit_vote(
        self,
        match_id: int,
        summoner_name: str,
        lcu_game_id: int,
        custom_session_id: Optional[str] = None,
        *,
        game: Optional[dict[str, Any]] = None,
        automatic: bool = False,
    ) -> MatchVoteFlowResult:
        """Grava o voto e conclui a partida quando houver consenso."""
        # linha travada: voto, conclusão e cancelamento entram um de cada vez
        match = await self._match_repository.get_by_id_for_update(match_id)
        if not match:
            raise MatchNotFoundError(match_id)

        voter_name = self._resolve_match_player(match, summoner_name)
        if voter_name is None:
            raise PlayerNotInMatchError(summoner_name, match_id)

        # Valida que a sessao Electron pertence ao jogador que esta votando.
        # Bots nao votam via REST, entao a ausencia de session_id e sempre
        # rejeitada (voto e acao de jogador real).
        normalized_session = str(custom_session_id or "").strip()
        if not normalized_session or not is_custom_session_owner(
            match, voter_name, normalized_session
        ):
            logger.warning(
                "[MatchVoteFlow] Session ownership falhou: match=%s voter=%s session=%s",
                match_id,
                voter_name,
                "<vazio>" if not normalized_session else "<mismatch>",
            )
            raise PlayerNotInMatchError(summoner_name, match_id)

        finished = match.match_status == MatchStatus.COMPLETED
        if finished and match.riot_game_id != str(lcu_game_id):
            raise ValidationError(f"Partida {match_id} já foi encerrada")
        if not finished and match.match_status != MatchStatus.IN_PROGRESS:
            raise ValidationError(f"Partida {match_id} não está em andamento")

        # partida simulada ou monitorada: o servidor já tem o jogo, que pode ser anterior a ela
        server_data = bool(match.lcu_match_data) and not finished
        report = None
        if game is not None and not finished:
            if not (server_data and match.riot_game_id == str(lcu_game_id)):
                report = read_game(match, lcu_game_id, game)
        # relato automático vale sempre 1, também para administrador
        vote_weight = (
            1 if automatic else await self._special_user_service.get_vote_weight(voter_name)
        )
        # com o jogo já no servidor, nada de encerrar sem alguém escolher
        if not finished and not (server_data and automatic):
            await self._store_vote(match, voter_name, lcu_game_id, vote_weight, report, automatic)
        votes = await self._vote_repository.get_by_match_id(match_id)
        vote_result = tally(match, votes, voter_name, lcu_game_id, vote_weight)

        link_result = MatchLinkResult(linked=finished, lcu_game_id=lcu_game_id)
        should_link = finished
        if not finished:
            link_result = self._link_match(match, votes, vote_result)
            should_link = link_result.linked and link_result.actual_winner is not None
            if should_link:
                should_link = await self._complete(match, link_result, linked_by=voter_name)

        await self._match_repository.commit()  # aviso só sai do que já está gravado

        event_payload = self._build_vote_event_payload(
            match=match,
            voter_name=voter_name,
            requested_game_id=lcu_game_id,
            vote_weight=vote_weight,
            vote_result=vote_result,
            link_result=link_result,
            should_link=should_link,
        )
        await event_bus.publish("match_vote_update", event_payload)
        await event_bus.publish("match_vote_progress", event_payload)

        if link_result.linked and link_result.winner:
            await event_bus.publish(
                "match_linked",
                self._build_match_linked_payload(
                    match=match,
                    voter_name=voter_name,
                    link_result=link_result,
                ),
            )

        return MatchVoteFlowResult(
            match=match,
            voter_name=voter_name,
            vote_weight=vote_weight,
            vote_result=vote_result,
            should_link=should_link,
            linked=link_result.linked,
            linked_winner=link_result.winner,
            link_reason=link_result.reason,
        )

    async def _store_vote(
        self,
        match: Match,
        voter_name: str,
        lcu_game_id: int,
        weight: int,
        report: Optional[GameReport],
        automatic: bool,
    ) -> None:
        """Um voto por jogador e partida: votar de novo troca."""
        match_id = match.id or 0
        key = player_key(match, voter_name)
        vote = await self._vote_repository.get_by_match_and_player(match_id, key)
        previous = (vote.result or {}) if vote else {}
        manual_before = vote is not None and not previous.get("automatic", False)
        same_game = vote is not None and vote.lcu_game_id == lcu_game_id

        if automatic and manual_before:
            if not same_game:
                return  # o que a pessoa escolheu à mão fica
            automatic, weight = False, vote.weight

        stored: dict[str, Any] = {"automatic": automatic}
        winner_team = None
        if report is not None:
            stored["game"] = report.game
            winner_team = report.winner_team
            stored["closes"] = winner_team is not None and (
                not automatic or (report.complete and not report.remake)
            )
        elif same_game and previous.get("game"):
            stored["game"] = previous["game"]
            winner_team = vote.winner_team
            stored["closes"] = winner_team is not None

        if vote is None:
            vote = MatchVote(match_id=match_id, player_id=key, lcu_game_id=lcu_game_id)
        vote.lcu_game_id = lcu_game_id
        vote.weight = weight
        vote.winner_team = winner_team
        vote.result = stored
        if vote.id is None:
            await self._vote_repository.add(vote)
        else:
            await self._vote_repository.update(vote)

    def _link_match(
        self,
        match: Match,
        votes: Sequence[MatchVote],
        vote_result: VoteResult,
    ) -> MatchLinkResult:
        """Qual jogo encerra a partida: pelos relatos dos apps ou pelo que o servidor já tem."""
        decision = decide(match, votes)
        if decision is not None:
            game_id, actual_winner, lcu_match_data = decision
        else:
            game_id = vote_result.winning_game_id
            if game_id is None:
                return MatchLinkResult(linked=False, lcu_game_id=vote_result.lcu_game_id)
            # dados que o próprio servidor gravou (partida simulada ou monitorada)
            if match.riot_game_id != str(game_id) or not match.lcu_match_data:
                return MatchLinkResult(
                    linked=False,
                    lcu_game_id=game_id,
                    reason=waiting_reason(match, votes, game_id),
                )
            lcu_match_data = match.lcu_match_data
            actual_winner = self._extract_winner(lcu_match_data)
            if actual_winner is None:
                actual_winner = match.actual_winner

        if match.riot_game_id and match.riot_game_id != str(game_id):
            raise ValidationError(
                f"Partida {match.id} ja esta vinculada ao jogo {match.riot_game_id}"
            )
        return MatchLinkResult(
            linked=True,
            lcu_game_id=game_id,
            winner={1: "blue", 2: "red"}.get(actual_winner),
            actual_winner=actual_winner,
            lcu_match_data=lcu_match_data,
        )

    async def _complete(self, match: Match, link: MatchLinkResult, *, linked_by: str) -> bool:
        match.detected_by_lcu = True
        match.linked_results = {
            "linkedAt": _utcnow().isoformat(),
            "linkedBy": linked_by,
            "lcuGameId": link.lcu_game_id,
            "winner": link.winner,
        }
        match.actual_winner = link.actual_winner
        await self._match_repository.update(match)

        if self._monitoring_service is not None:
            try:
                await self._monitoring_service.link_lcu_game(match.id or 0, link.lcu_game_id)
            except Exception:
                logger.debug(
                    "[MatchVoteFlow] nao foi possivel atualizar game monitoring match=%s game=%s",
                    match.id,
                    link.lcu_game_id,
                    exc_info=True,
                )

        result = await self._completion_service.complete_match(
            match_id=match.id or 0,
            winner=link.actual_winner,
            reported_by=linked_by,
            source="match_vote_consensus",
            lcu_match_data=link.lcu_match_data,
            lcu_game_id=link.lcu_game_id,
        )
        return result.completed

    def _build_vote_event_payload(
        self,
        *,
        match: Match,
        voter_name: str,
        requested_game_id: int,
        vote_weight: int,
        vote_result: VoteResult,
        link_result: MatchLinkResult,
        should_link: bool,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "matchId": match.id,
            "team1": match.team1_players,
            "team2": match.team2_players,
            "recipients": match.all_players,
            "playerName": voter_name,
            "voterName": voter_name,
            "lcuGameId": requested_game_id,
            "voteCounts": self._serialize_vote_counts(vote_result.vote_distribution),
            "voteCount": self._coerce_vote_count(vote_result.current_weighted_votes),
            "votedCount": len(vote_result.voted_players),
            "totalPlayers": len(match.all_players),
            "requiredVotes": vote_result.required_votes,
            "voteWeight": self._coerce_vote_count(vote_result.vote_weight),
            "specialUserVote": vote_weight > 1,
            "votedPlayers": vote_result.voted_players,
            "hasConsensus": vote_result.has_consensus,
            "shouldLink": should_link,
            "linked": link_result.linked,
            "matchStatus": match.status,
            "status": "voted",
        }
        if link_result.winner:
            payload["winner"] = link_result.winner
            payload["winnerTeam"] = link_result.winner
            payload["votedFor"] = link_result.winner
        if link_result.reason:
            payload["linkReason"] = link_result.reason
        return payload

    def _build_match_linked_payload(
        self,
        *,
        match: Match,
        voter_name: str,
        link_result: MatchLinkResult,
    ) -> dict[str, Any]:
        return {
            "matchId": match.id,
            "team1": match.team1_players,
            "team2": match.team2_players,
            "recipients": match.all_players,
            "linked": True,
            "shouldLink": match.status == "completed",
            "lcuGameId": link_result.lcu_game_id,
            "winner": link_result.winner,
            "actualWinner": link_result.actual_winner,
            "linkedBy": voter_name,
            "matchStatus": match.status,
        }

    @staticmethod
    def _resolve_match_player(match: Match, summoner_name: str) -> Optional[str]:
        normalized = normalize_identity(summoner_name)
        for player_name in match.all_players:
            if normalize_identity(player_name) == normalized:
                return player_name
        return None

    @staticmethod
    def _extract_winner(lcu_match_data: dict[str, Any]) -> Optional[int]:
        winners = [
            team.get("teamId")
            for team in lcu_match_data.get("teams", [])
            if team.get("win") == "Win" or bool(team.get("isWinner"))
        ]
        for participant in lcu_match_data.get("participants", []):
            stats = participant.get("stats") if isinstance(participant.get("stats"), dict) else {}
            # o formato varia por versão do LCU
            if bool(participant.get("win")) or bool(stats.get("win")):
                winners.append(participant.get("teamId"))
        for team_id in winners:
            if team_id in (100, 1, "100", "1"):
                return 1
            if team_id in (200, 2, "200", "2"):
                return 2
        return None

    @staticmethod
    def _serialize_vote_counts(distribution: dict[int, float]) -> dict[str, int | float]:
        serialized: dict[str, int | float] = {}
        for game_id, weight in distribution.items():
            numeric_weight = float(weight)
            serialized[str(game_id)] = (
                int(numeric_weight)
                if numeric_weight.is_integer()
                else numeric_weight
            )
        return serialized

    @staticmethod
    def _coerce_vote_count(value: float) -> int | float:
        numeric_value = float(value)
        return int(numeric_value) if numeric_value.is_integer() else numeric_value
