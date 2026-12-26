"""
Match Vote Flow Service

Orquestra o fluxo de voto de vinculacao de partida:
- valida jogador da partida
- registra voto ponderado
- publica eventos de progresso
- vincula a partida ao LCU quando houver consenso
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from collections.abc import Sequence
from typing import Any, Optional
import logging

from app.domain.names import normalize_identity
from app.application.services.game_monitoring_service import GameMonitoringService
from app.application.services.match_completion_service import MatchCompletionService
from app.application.services.match_service import MatchService
from app.application.services.match_vote_service import (
    VOTES_TO_CLOSE,
    GameReport,
    VoteResult,
    decide,
    decision_board,
    distribution,
    player_key,
    read_game,
    server_has_game,
    tally,
    voted_players,
    waiting_reason,
)
from app.application.services.session_ownership_service import is_custom_session_owner
from app.application.services.special_user_service import SpecialUserService
from app.domain.entities.match import Match
from app.domain.entities.match_vote import MatchVote
from app.domain.enums import MatchStatus
from app.domain.exceptions import (
    CancelVoteRegisteredError,
    MatchNotFoundError,
    PlayerNotInMatchError,
    ValidationError,
)
from app.domain.repositories.match_repository import MatchRepository
from app.domain.repositories.player_repository import PlayerRepository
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
    link_game_id: Optional[int] = None  # só com motivo (E465)
    decision_votes: Optional[dict[str, Any]] = None


@dataclass(frozen=True)
class DecisionResult:
    match: Match
    voter_name: str
    weight: int
    choice: Optional[str]
    board: dict[str, Any]
    closed: bool


class MatchVoteFlowService:
    """Caso de uso para voto + consenso + vinculacao com LCU."""

    def __init__(
        self,
        match_repository: MatchRepository,
        vote_repository: MatchVoteRepository,
        special_user_service: SpecialUserService,
        *,
        completion_service: MatchCompletionService,
        player_repository: PlayerRepository,
        monitoring_service: Optional[GameMonitoringService] = None,
    ) -> None:
        self._match_repository = match_repository
        self._vote_repository = vote_repository
        self._special_user_service = special_user_service
        self._monitoring_service = monitoring_service
        self._completion_service = completion_service
        self._player_repository = player_repository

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
        # encerrada à mão, sem os dados do LoL: o relato que chega depois ainda preenche
        late = (
            finished
            and game is not None
            and not match.lcu_match_data
            and match.riot_game_id in (None, str(lcu_game_id))
        )
        if finished and not late and match.riot_game_id != str(lcu_game_id):
            raise ValidationError(f"Partida {match_id} já foi encerrada")
        if not finished and match.match_status != MatchStatus.IN_PROGRESS:
            raise ValidationError(f"Partida {match_id} não está em andamento")

        # partida simulada ou monitorada: o servidor já tem o jogo, que pode ser anterior a ela
        server_data = bool(match.lcu_match_data) and not finished
        report = None
        if game is not None and (late or not finished):
            if not (server_data and match.riot_game_id == str(lcu_game_id)):
                report = read_game(match, lcu_game_id, game)
        # o jogo seguinte dos mesmos dez não é desta partida
        if late and not (
            match.completed_at
            and int(report.game["gameCreation"]) < match.completed_at.timestamp() * 1000
        ):
            raise ValidationError("Esse jogo começou depois desta partida ser encerrada")
        # relato automático vale sempre 1, também para administrador
        vote_weight = (
            1 if automatic else await self._special_user_service.get_vote_weight(voter_name)
        )
        # com o jogo já no servidor, nada de encerrar sem alguém escolher
        if late or (not finished and not (server_data and automatic)):
            await self._store_vote(match, voter_name, lcu_game_id, vote_weight, report, automatic)
        votes = await self._vote_repository.get_by_match_id(match_id)
        vote_result = tally(match, votes, voter_name, lcu_game_id, vote_weight)

        board = decision_board(match, votes)
        linked = finished and not late
        if late:
            linked = await self._fill_finished(match, votes, reported_by=voter_name)
        link_result = MatchLinkResult(linked=linked, lcu_game_id=lcu_game_id)
        should_link = linked
        if not finished:
            link_result = self._link_match(match, votes, vote_result)
            should_link = link_result.linked and link_result.actual_winner is not None
            if should_link:
                should_link = await self._complete(match, link_result, linked_by=voter_name)

        await self._match_repository.commit()  # aviso só sai do que já está gravado
        if not finished:  # partida já encerrada: o fim já foi avisado
            event_payload = self._build_vote_event_payload(
                match=match,
                voter_name=voter_name,
                requested_game_id=lcu_game_id,
                vote_weight=vote_weight,
                vote_result=vote_result,
                link_result=link_result,
                should_link=should_link,
            )
            event_payload["decisionVotes"] = board
            # juntos: entram na vez da partida antes do voto seguinte, sem esperar a ponte do outro (E513)
            await asyncio.gather(
                event_bus.publish("match_vote_update", event_payload),
                event_bus.publish("match_vote_progress", event_payload),
            )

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
            link_game_id=link_result.lcu_game_id if link_result.reason else None,
            decision_votes=board,
        )

    async def _fill_finished(
        self, match: Match, votes: Sequence[MatchVote], *, reported_by: str
    ) -> bool:
        """Partida já encerrada: quando os relatos bastam, entram só as estatísticas."""
        game_id, lcu_match_data = self._approved_report(match, votes)
        if lcu_match_data is None:
            return False
        await self._completion_service.complete_match(
            match.id or 0,
            match.winner_team,
            reported_by=reported_by,
            source="late_report",
            lcu_match_data=lcu_match_data,
            lcu_game_id=game_id,
        )
        return True

    @staticmethod
    def _approved_report(
        match: Match, votes: Sequence[MatchVote]
    ) -> tuple[Optional[int], Optional[dict[str, Any]]]:
        """(jogo, dados) de partida cujo vencedor a casa já decidiu; senão (None, None)."""
        decision = decide(match, votes, winner_known=True)
        if decision is None or match.riot_game_id not in (None, str(decision[0])):
            return None, None
        return decision[0], decision[2]

    async def submit_choice(
        self,
        match_id: int,
        summoner_name: str,
        choice: Optional[str],
        custom_session_id: Optional[str],
        *,
        verified_admin: bool = False,
    ) -> DecisionResult:
        """
        P24h: escolha à mão entre azul, vermelho e cancelar (None retira).

        `verified_admin`: a sessão já foi conferida contra a lista; decide de dentro ou de fora.
        """
        match = await self._match_repository.get_by_id_for_update(match_id)
        if not match:
            raise MatchNotFoundError(match_id)

        voter = self._resolve_match_player(match, summoner_name)
        session = str(custom_session_id or "").strip()
        playing = (
            voter is not None
            and bool(session)
            and is_custom_session_owner(match, voter, session)
        )
        if not playing and not verified_admin:
            raise PlayerNotInMatchError(summoner_name, match_id)
        if match.match_status != MatchStatus.IN_PROGRESS:
            raise ValidationError(f"Partida {match_id} não está em andamento")

        name = voter if playing else summoner_name
        admin = verified_admin or await self._special_user_service.is_admin(name)
        weight = VOTES_TO_CLOSE if admin else 1
        if playing:
            await self._store_choice(match, name, choice, weight)
        votes = await self._vote_repository.get_by_match_id(match_id)
        board = decision_board(match, votes)

        # "isto fecha?": o voto do administrador já vale o necessário; de fora ele nem tem linha
        closes = choice is not None and (
            not playing or board[choice]["votes"] >= board["required"]
        )
        if not closes:
            await self._match_repository.commit()  # aviso só sai do que já está gravado
            await event_bus.publish(
                "match_vote_progress", self._build_choice_payload(match, votes, board)
            )
        elif choice == "cancel":
            logger.info("[MatchVoteFlow] partida %s cancelada por voto, fechou: %s", match_id, name)
            service = MatchService(self._match_repository, self._player_repository)
            match = await service.cancel_locked(match, "cancelled_by_vote")
        else:
            winner = 1 if choice == "blue" else 2
            match.actual_winner = winner  # o votado vale, mesmo com outro já guardado
            await self._match_repository.update(match)
            # relato que os apps já mandaram e basta: as estatísticas entram junto
            game_id, lcu_match_data = self._approved_report(match, votes)
            result = await self._completion_service.complete_match(
                match_id,
                winner,
                reported_by=name,
                source="manual_vote",
                lcu_match_data=lcu_match_data,
                lcu_game_id=game_id,
            )
            match = result.match

        return DecisionResult(
            match=match,
            voter_name=name,
            weight=weight,
            choice=choice,
            board=board,
            closed=closes,
        )

    async def vote_to_cancel(
        self, match_id: int, summoner_name: str, custom_session_id: Optional[str]
    ) -> Match:
        """App antigo e clique atrasado do draft: cancelar em andamento é um voto."""
        result = await self.submit_choice(match_id, summoner_name, "cancel", custom_session_id)
        if not result.closed:
            raise CancelVoteRegisteredError(
                result.board["cancel"]["votes"], result.board["required"]
            )
        return result.match

    async def _store_choice(
        self, match: Match, voter_name: str, choice: Optional[str], weight: int
    ) -> None:
        """Uma escolha por pessoa; o relato do LoL na mesma linha fica como está."""
        match_id = match.id or 0
        key = player_key(match, voter_name)
        vote = await self._vote_repository.get_by_match_and_player(match_id, key)
        if vote is None:
            if choice is not None:
                await self._vote_repository.add(MatchVote(
                    match_id=match_id,
                    player_id=key,
                    lcu_game_id=None,
                    choice=choice,
                    choice_weight=weight,
                    choice_changes=1,
                ))
        # o peso também muda: quem entrou na lista depois de votar repete e decide
        elif vote.choice != choice or (choice and vote.choice_weight != weight):
            vote.choice = choice
            vote.choice_weight = weight
            vote.choice_changes = (vote.choice_changes or 0) + 1
            await self._vote_repository.update(vote)

    def _build_choice_payload(
        self, match: Match, votes: Sequence[MatchVote], board: dict[str, Any]
    ) -> dict[str, Any]:
        """O `match_vote_progress` de sempre: os números do jogo do LoL não mudam."""
        voted = voted_players(match, votes)
        return {
            "matchId": match.id,
            "team1": match.team1_players,
            "team2": match.team2_players,
            "recipients": match.all_players,
            "voteCounts": self._serialize_vote_counts(distribution(votes)),
            "votedPlayers": voted,
            "votedCount": len(voted),
            "totalPlayers": len(match.all_players),
            "requiredVotes": board["required"],
            "matchStatus": match.status,
            "decisionVotes": board,
        }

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
        # linha só com escolha à mão não é um jogo que a pessoa escolheu
        manual_before = (
            vote is not None
            and vote.lcu_game_id is not None
            and not previous.get("automatic", False)
        )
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
            stored["remake"] = report.remake
            stored["closes"] = winner_team is not None and (
                not automatic or (report.complete and not report.remake)
            )
        elif same_game and previous.get("game"):
            stored["game"] = previous["game"]
            winner_team = vote.winner_team
            stored["closes"] = winner_team is not None
            stored["remake"] = previous.get("remake")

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
            if not server_has_game(match, game_id):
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
            payload["linkGameId"] = link_result.lcu_game_id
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
