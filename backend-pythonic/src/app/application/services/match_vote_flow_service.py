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
from typing import Any, Optional
import logging

from app.domain.names import normalize_identity
from app.application.services.game_monitoring_service import GameMonitoringService
from app.application.services.match_completion_service import MatchCompletionService
from app.application.services.match_vote_service import MatchVoteService, VoteResult
from app.application.services.session_ownership_service import is_custom_session_owner
from app.application.services.special_user_service import SpecialUserService
from app.domain.entities.match import Match
from app.domain.exceptions import LcuConnectionError, MatchNotFoundError, PlayerNotInMatchError, ValidationError
from app.domain.repositories.match_repository import MatchRepository
from app.domain.schemas.unified_match_data_mapper import UnifiedMatchDataMapper
from app.infrastructure.cache.concurrency import event_bus
from app.infrastructure.external.lcu_service import LcuService, get_lcu_service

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
        vote_service: MatchVoteService,
        special_user_service: SpecialUserService,
        *,
        lcu_service: Optional[LcuService] = None,
        monitoring_service: Optional[GameMonitoringService] = None,
        completion_service: Optional[MatchCompletionService] = None,
    ) -> None:
        self._match_repository = match_repository
        self._vote_service = vote_service
        self._special_user_service = special_user_service
        self._lcu_service = lcu_service or get_lcu_service()
        self._monitoring_service = monitoring_service
        self._completion_service = completion_service

    async def submit_vote(
        self,
        match_id: int,
        summoner_name: str,
        lcu_game_id: int,
        custom_session_id: Optional[str] = None,
    ) -> MatchVoteFlowResult:
        """Processa voto e tenta vincular automaticamente quando houver consenso."""
        match = await self._match_repository.get_by_id(match_id)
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

        if await self._vote_service.get_session(match_id) is None:
            await self._vote_service.create_session(match_id, match.all_players)

        vote_weight = await self._special_user_service.get_vote_weight(voter_name)
        vote_result = await self._vote_service.vote(
            match_id,
            voter_name,
            lcu_game_id,
            vote_weight=vote_weight,
        )

        link_result = MatchLinkResult(linked=False, lcu_game_id=lcu_game_id)
        should_link = False
        if vote_result.has_consensus and vote_result.winning_game_id is not None:
            link_result = await self._link_match(
                match,
                vote_result.winning_game_id,
                linked_by=voter_name,
            )
            should_link = link_result.linked and link_result.actual_winner is not None

            if should_link and self._completion_service is not None:
                completion_result = await self._completion_service.complete_match(
                    match_id=match.id or match_id,
                    winner=link_result.actual_winner,
                    reported_by=voter_name,
                    source="match_vote_consensus",
                    lcu_match_data=link_result.lcu_match_data,
                    lcu_game_id=link_result.lcu_game_id,
                )
                should_link = completion_result.completed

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

    async def _link_match(
        self,
        match: Match,
        lcu_game_id: int,
        *,
        linked_by: str,
    ) -> MatchLinkResult:
        if match.riot_game_id == str(lcu_game_id) and match.lcu_match_data:
            actual_winner, winner = self._extract_winner(match.lcu_match_data)
            # Fallback para actual_winner já persistido (ex: partida simulada)
            if actual_winner is None and match.actual_winner in (1, 2):
                actual_winner = match.actual_winner
                winner = "blue" if actual_winner == 1 else "red"
            return MatchLinkResult(
                linked=True,
                lcu_game_id=lcu_game_id,
                winner=winner,
                actual_winner=actual_winner,
                lcu_match_data=match.lcu_match_data,
            )

        if match.riot_game_id and match.riot_game_id != str(lcu_game_id):
            raise ValidationError(
                f"Partida {match.id} ja esta vinculada ao jogo {match.riot_game_id}"
            )

        try:
            lcu_match_data = await self._lcu_service.get_game_details(lcu_game_id)
        except LcuConnectionError as exc:
            logger.warning(
                "[MatchVoteFlow] falha ao obter game details do LCU match=%s game=%s error=%s",
                match.id,
                lcu_game_id,
                exc,
            )
            return MatchLinkResult(
                linked=False,
                lcu_game_id=lcu_game_id,
                reason=str(exc),
            )

        if not lcu_match_data:
            return MatchLinkResult(
                linked=False,
                lcu_game_id=lcu_game_id,
                reason="LCU match data indisponivel",
            )

        actual_winner, winner = self._extract_winner(lcu_match_data)
        self._apply_lcu_link(match, lcu_game_id, lcu_match_data, actual_winner, winner, linked_by)
        await self._match_repository.update(match)

        if self._monitoring_service is not None:
            try:
                await self._monitoring_service.link_lcu_game(match.id or 0, lcu_game_id)
            except Exception:
                logger.debug(
                    "[MatchVoteFlow] nao foi possivel atualizar game monitoring match=%s game=%s",
                    match.id,
                    lcu_game_id,
                    exc_info=True,
                )

        return MatchLinkResult(
            linked=True,
            lcu_game_id=lcu_game_id,
            winner=winner,
            actual_winner=actual_winner,
            lcu_match_data=lcu_match_data,
        )

    def _apply_lcu_link(
        self,
        match: Match,
        lcu_game_id: int,
        lcu_match_data: dict[str, Any],
        actual_winner: Optional[int],
        winner: Optional[str],
        linked_by: str,
    ) -> None:
        match.riot_game_id = str(lcu_game_id)
        match.lcu_match_data = lcu_match_data
        match.detected_by_lcu = True
        match.linked_results = {
            "linkedAt": _utcnow().isoformat(),
            "linkedBy": linked_by,
            "lcuGameId": lcu_game_id,
            "winner": winner,
        }

        if actual_winner is not None:
            match.actual_winner = actual_winner

        game_duration = lcu_match_data.get("gameDuration")
        if isinstance(game_duration, int) and game_duration > 0:
            match.duration = game_duration

        game_mode = lcu_match_data.get("gameMode")
        if isinstance(game_mode, str) and game_mode.strip():
            match.game_mode = game_mode

        match.pick_ban_data = self._merge_pick_ban_data(match.pick_ban_data, lcu_match_data, winner)
        match.participants_data = self._merge_participants_data(
            match.participants_data,
            match.pick_ban_data,
        )

    def _merge_pick_ban_data(
        self,
        pick_ban_data: Optional[dict[str, Any]],
        lcu_match_data: dict[str, Any],
        winner: Optional[str],
    ) -> dict[str, Any]:
        updated_pick_ban_data = dict(pick_ban_data or {})

        if "gameId" in lcu_match_data:
            updated_pick_ban_data["lcuGameId"] = lcu_match_data["gameId"]
        if "gameCreation" in lcu_match_data:
            updated_pick_ban_data["gameCreation"] = lcu_match_data["gameCreation"]
        if "gameDuration" in lcu_match_data:
            updated_pick_ban_data["gameDuration"] = lcu_match_data["gameDuration"]

        updated_pick_ban_data["riotGameId"] = str(lcu_match_data.get("gameId", ""))
        updated_pick_ban_data["lcuMatchData"] = lcu_match_data

        participants = lcu_match_data.get("participants", [])
        if participants and "teams" in updated_pick_ban_data:
            UnifiedMatchDataMapper._merge_participant_stats(updated_pick_ban_data, participants)
            UnifiedMatchDataMapper._add_legacy_team_arrays(updated_pick_ban_data)

        if winner:
            updated_pick_ban_data["winningTeam"] = winner

        return updated_pick_ban_data

    def _merge_participants_data(
        self,
        participants_data: Optional[list[dict[str, Any]]],
        pick_ban_data: Optional[dict[str, Any]],
    ) -> Optional[list[dict[str, Any]]]:
        if not participants_data:
            return participants_data

        player_stats = self._index_pick_ban_players(pick_ban_data)
        if not player_stats:
            return participants_data

        merged: list[dict[str, Any]] = []
        for participant in participants_data:
            name = participant.get("summonerName")
            stats = player_stats.get(normalize_identity(str(name))) if name else None
            if not stats:
                merged.append(participant)
                continue

            enriched = dict(participant)
            enriched.update(stats)
            merged.append(enriched)

        return merged

    def _index_pick_ban_players(
        self,
        pick_ban_data: Optional[dict[str, Any]],
    ) -> dict[str, dict[str, Any]]:
        if not pick_ban_data:
            return {}

        teams = pick_ban_data.get("teams", {})
        indexed: dict[str, dict[str, Any]] = {}
        for side in ("blue", "red"):
            players = teams.get(side, {}).get("players", [])
            for player in players:
                name = player.get("summonerName")
                if not name:
                    continue
                indexed[normalize_identity(str(name))] = {
                    key: value
                    for key, value in player.items()
                    if key in {
                        "championId",
                        "championName",
                        "kills",
                        "deaths",
                        "assists",
                        "doubleKills",
                        "tripleKills",
                        "quadraKills",
                        "pentaKills",
                        "totalDamageDealt",
                        "totalDamageDealtToChampions",
                        "totalDamageTaken",
                        "goldEarned",
                        "totalMinionsKilled",
                        "neutralMinionsKilled",
                        "cs",
                        "visionScore",
                        "champLevel",
                        "championLevel",
                        "wardsPlaced",
                        "wardsKilled",
                        "firstBloodKill",
                        "spell1Id",
                        "spell2Id",
                        "items",
                        "item0",
                        "item1",
                        "item2",
                        "item3",
                        "item4",
                        "item5",
                        "item6",
                        "endGameStats",
                    }
                }
        return indexed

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
    def _extract_winner(lcu_match_data: dict[str, Any]) -> tuple[Optional[int], Optional[str]]:
        for team in lcu_match_data.get("teams", []):
            if team.get("win") == "Win" or bool(team.get("isWinner")):
                team_id = team.get("teamId")
                return MatchVoteFlowService._normalize_team_id(team_id)

        for participant in lcu_match_data.get("participants", []):
            stats = participant.get("stats") if isinstance(participant.get("stats"), dict) else {}
            # Checar tanto no participante quanto nos stats (formatos variam por versão do LCU)
            if bool(participant.get("win")) or bool(stats.get("win")):
                team_id = participant.get("teamId")
                return MatchVoteFlowService._normalize_team_id(team_id)

        return None, None

    @staticmethod
    def _normalize_team_id(team_id: Any) -> tuple[Optional[int], Optional[str]]:
        if team_id in (100, 1, "100", "1"):
            return 1, "blue"
        if team_id in (200, 2, "200", "2"):
            return 2, "red"
        return None, None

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
