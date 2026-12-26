"""
Match completion service.

Centraliza o encerramento real de uma partida custom:
- escolhe o vencedor final
- persiste status/resultado
- aplica LP/MMR
- libera estados dos jogadores
- publica eventos finais
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
import logging
from typing import Any, Optional

from app.domain.names import normalize_identity
from app.application.services.game_monitoring_service import GameMonitoringService
from app.application.services.player_stats_service import kda_line
from app.application.services.lp_calculation_service import (
    LpCalculationService,
    get_lp_calculation_service,
)
from app.domain.entities.match import Match
from app.domain.entities.player import Player
from app.domain.enums.match_status import MatchStatus
from app.domain.enums.player_state import PlayerState
from app.domain.enums.team_side import TeamSide
from app.domain.exceptions import (
    GameAlreadyFinishedError,
    InvalidMatchStatusError,
    MatchNotFoundError,
    ValidationError,
)
from app.domain.repositories.match_repository import MatchRepository
from app.domain.repositories.player_repository import PlayerRepository
from app.domain.schemas.unified_match_data_mapper import UnifiedMatchDataMapper
from app.infrastructure.cache.concurrency import event_bus
from app.infrastructure.external.champion_service import get_champion_service

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class MatchCompletionResult:
    match: Match
    winner_team: int
    winner_side: TeamSide
    source: str
    reported_by: Optional[str]
    lp_updates: list[dict[str, Any]]
    already_completed: bool = False

    @property
    def completed(self) -> bool:
        return self.match.match_status == MatchStatus.COMPLETED


class MatchCompletionService:
    """Caso de uso unico para concluir uma partida."""

    def __init__(
        self,
        match_repository: MatchRepository,
        player_repository: PlayerRepository,
        *,
        lp_service: Optional[LpCalculationService] = None,
        monitoring_service: Optional[GameMonitoringService] = None,
    ) -> None:
        self._match_repository = match_repository
        self._player_repository = player_repository
        self._lp_service = lp_service or get_lp_calculation_service()
        self._monitoring_service = monitoring_service

    async def complete_match(
        self,
        match_id: int,
        winner: TeamSide | str | int | None,
        *,
        reported_by: Optional[str] = None,
        source: str = "manual",
        lcu_match_data: Optional[dict[str, Any]] = None,
        lcu_game_id: Optional[int] = None,
    ) -> MatchCompletionResult:
        # linha travada: outra conclusão ou um cancelamento espera e lê o que ficou gravado
        match = await self._match_repository.get_by_id_for_update(match_id)
        if not match:
            raise MatchNotFoundError(match_id)

        winner_team, winner_side = self._resolve_winner(match, winner, lcu_match_data)

        if match.match_status == MatchStatus.COMPLETED:
            if match.winner_team not in (None, winner_team):
                raise ValidationError(
                    f"Partida {match_id} ja finalizada com vencedor {match.winner_team}"
                )
            # dados do LoL que chegam depois entram uma vez só; LP e vencedor ficam
            if lcu_match_data and not match.lcu_match_data:
                await self._fill_late_stats(match, lcu_match_data, lcu_game_id, winner_team)
            return MatchCompletionResult(
                match=match,
                winner_team=winner_team,
                winner_side=winner_side,
                source=source,
                reported_by=reported_by,
                lp_updates=self._build_lp_updates_from_match(match),
                already_completed=True,
            )

        if match.match_status != MatchStatus.IN_PROGRESS:
            raise InvalidMatchStatusError(
                match_id,
                match.status,
                MatchStatus.IN_PROGRESS.value,
            )

        self._apply_lcu_context(match, lcu_match_data, lcu_game_id, winner_team)

        monitoring_duration = await self._finalize_monitoring_if_needed(
            match_id,
            winner_side,
        )

        lp_updates = await self._apply_result_to_players(match, winner_side)

        match.winner_team = winner_team
        if match.actual_winner is None:
            match.actual_winner = winner_team
        match.match_status = MatchStatus.COMPLETED
        match.completed_at = _utcnow()

        if (not match.duration or match.duration <= 0) and monitoring_duration and monitoring_duration > 0:
            match.duration = monitoring_duration

        self._mark_completion_metadata(
            match,
            winner_side=winner_side,
            source=source,
            reported_by=reported_by,
        )

        await self._match_repository.update(match)
        await self._player_repository.bulk_update_state(match.all_players, PlayerState.IDLE)
        await self._match_repository.commit()  # aviso só sai do que já está gravado

        await self._publish_game_events(match, winner_side, lp_updates)

        return MatchCompletionResult(
            match=match,
            winner_team=winner_team,
            winner_side=winner_side,
            source=source,
            reported_by=reported_by,
            lp_updates=lp_updates,
        )

    async def _fill_late_stats(
        self,
        match: Match,
        lcu_match_data: dict[str, Any],
        lcu_game_id: Optional[int],
        winner_team: int,
    ) -> None:
        """A única conta que se refaz aqui é a média de KDA, pelo histórico (E435)."""
        self._apply_lcu_context(match, lcu_match_data, lcu_game_id, winner_team)
        await self._match_repository.update(match)
        history = await self._match_repository.get_kda_history(match.all_players, match.id)
        history.append(match.participants_data or [])
        for player in await self._load_players(match.all_players):
            self._apply_player_kda(player, history)
            await self._player_repository.update(player)

    async def _finalize_monitoring_if_needed(
        self,
        match_id: int,
        winner_side: TeamSide,
    ) -> int:
        if self._monitoring_service is None:
            return 0

        try:
            result = await self._monitoring_service.finalize_game(match_id, winner_side)
        except GameAlreadyFinishedError:
            return 0
        except Exception:
            logger.debug(
                "[MatchCompletion] nao foi possivel finalizar monitoramento match=%s",
                match_id,
                exc_info=True,
            )
            return 0

        return result.duration_seconds

    async def _apply_result_to_players(
        self,
        match: Match,
        winner_side: TeamSide,
    ) -> list[dict[str, Any]]:
        # as médias saem do histórico, como no REFRESH TOTAL (E435)
        history = await self._match_repository.get_kda_history(match.all_players, match.id)
        history.append(match.participants_data or [])
        blue_players = await self._load_players(match.team1_players)
        red_players = await self._load_players(match.team2_players)

        if len(blue_players) != len(match.team1_players) or len(red_players) != len(match.team2_players):
            logger.warning(
                "[MatchCompletion] jogadores ausentes para LP/MMR match=%s blue=%s/%s red=%s/%s",
                match.id,
                len(blue_players),
                len(match.team1_players),
                len(red_players),
                len(match.team2_players),
            )
            await self._apply_basic_result(
                blue_players=blue_players,
                red_players=red_players,
                winner_side=winner_side,
                history=history,
            )
            match.lp_changes = {}
            match.mmr_changes = {}
            return []

        lp_result = self._lp_service.calculate_match_results(
            match.id or 0,
            blue_players,
            red_players,
            winner_side,
        )

        player_index = {
            normalize_identity(player.summoner_name): player
            for player in [*blue_players, *red_players]
        }
        lp_changes: dict[str, int] = {}
        mmr_changes: dict[str, int] = {}
        updates: list[dict[str, Any]] = []

        for team_key, team_result in (
            ("blue", lp_result.blue_team),
            ("red", lp_result.red_team),
        ):
            for player_result in team_result.players:
                player = player_index.get(normalize_identity(player_result.summoner_name))
                if not player:
                    continue

                old_lp = int(player.custom_lp or 0)
                old_mmr = int(player.custom_mmr or 0)

                if player_result.won:
                    player.add_win(max(player_result.lp_change, 0))
                else:
                    player.add_loss(abs(player_result.lp_change))

                player.recalculate_custom_mmr()
                mmr_change = int(player.custom_mmr) - old_mmr
                self._apply_player_kda(player, history)
                await self._player_repository.update(player)

                lp_changes[player.summoner_name] = player_result.lp_change
                mmr_changes[player.summoner_name] = mmr_change
                updates.append(
                    {
                        "summonerName": player.summoner_name,
                        "team": team_key,
                        "won": player_result.won,
                        "oldLp": old_lp,
                        "newLp": int(player.custom_lp or 0),
                        "lpChange": player_result.lp_change,
                        "oldMmr": old_mmr,
                        "newMmr": int(player.custom_mmr or 0),
                        "mmrChange": mmr_change,
                    }
                )

        match.lp_changes = lp_changes
        match.mmr_changes = mmr_changes
        match.participants_data = self._merge_participant_rating_updates(
            match.participants_data,
            updates,
        )
        return updates

    async def _apply_basic_result(
        self,
        *,
        blue_players: list[Player],
        red_players: list[Player],
        winner_side: TeamSide,
        history: list[list[dict[str, Any]]],
    ) -> None:
        for player in blue_players:
            if winner_side == TeamSide.BLUE:
                player.add_win(0)
            else:
                player.add_loss(0)
            self._apply_player_kda(player, history)
            await self._player_repository.update(player)

        for player in red_players:
            if winner_side == TeamSide.RED:
                player.add_win(0)
            else:
                player.add_loss(0)
            self._apply_player_kda(player, history)
            await self._player_repository.update(player)

    async def _load_players(self, summoner_names: list[str]) -> list[Player]:
        loaded: list[Player] = []
        for summoner_name in summoner_names:
            player = await self._player_repository.get_by_summoner_name(summoner_name)
            if player is not None:
                loaded.append(player)
        return loaded

    def _apply_lcu_context(
        self,
        match: Match,
        lcu_match_data: Optional[dict[str, Any]],
        lcu_game_id: Optional[int],
        winner_team: int,
    ) -> None:
        if isinstance(lcu_match_data, dict):
            match.lcu_match_data = lcu_match_data
            match.detected_by_lcu = True
            match.pick_ban_data = self._merge_pick_ban_data_with_lcu(match.pick_ban_data, lcu_match_data)
            # o LoL pode dizer outro vencedor: vale o da casa
            match.pick_ban_data["winningTeam"] = "blue" if winner_team == 1 else "red"
            match.participants_data = self._merge_participants_with_pick_ban(
                match.participants_data,
                match.pick_ban_data,
            )

        resolved_game_id = lcu_game_id
        if resolved_game_id is None and isinstance(lcu_match_data, dict):
            game_id = lcu_match_data.get("gameId")
            if isinstance(game_id, int):
                resolved_game_id = game_id

        if resolved_game_id is not None:
            match.riot_game_id = str(resolved_game_id)

        if isinstance(lcu_match_data, dict):
            game_duration = lcu_match_data.get("gameDuration")
            if isinstance(game_duration, int) and game_duration > 0:
                match.duration = game_duration

            game_mode = lcu_match_data.get("gameMode")
            if isinstance(game_mode, str) and game_mode.strip():
                match.game_mode = game_mode

        if match.actual_winner is None:
            match.actual_winner = winner_team

    def _merge_pick_ban_data_with_lcu(
        self,
        pick_ban_data: Optional[dict[str, Any]],
        lcu_match_data: dict[str, Any],
    ) -> dict[str, Any]:
        merged_pick_ban_data = UnifiedMatchDataMapper.merge_lcu_data(
            pick_ban_data=deepcopy(pick_ban_data or {}),
            lcu_match_data=lcu_match_data,
            champion_name=get_champion_service().name_of,
        )
        if "gameId" in lcu_match_data:
            merged_pick_ban_data["riotGameId"] = str(lcu_match_data.get("gameId", ""))
        UnifiedMatchDataMapper._add_legacy_team_arrays(merged_pick_ban_data)
        return merged_pick_ban_data

    def _merge_participants_with_pick_ban(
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

    @staticmethod
    def _index_pick_ban_players(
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

    def _mark_completion_metadata(
        self,
        match: Match,
        *,
        winner_side: TeamSide,
        source: str,
        reported_by: Optional[str],
    ) -> None:
        linked_results = dict(match.linked_results or {})
        linked_results.update(
            {
                "completedAt": _utcnow().isoformat(),
                "completedBy": reported_by,
                "completionSource": source,
                "winner": self._winner_label(winner_side),
                "matchStatus": MatchStatus.COMPLETED.value,
            }
        )
        match.linked_results = linked_results

    async def _publish_game_events(
        self,
        match: Match,
        winner_side: TeamSide,
        lp_updates: list[dict[str, Any]],
    ) -> None:
        await event_bus.publish(
            "game.ended",
            {
                "match_id": match.id,
                "matchId": match.id,
                "winner": self._winner_label(winner_side),
                "winnerTeam": winner_side.value,
                "duration_seconds": match.duration or 0,
                "durationSeconds": match.duration or 0,
                "lcuGameId": int(match.riot_game_id) if str(match.riot_game_id or "").isdigit() else None,
                "matchStatus": match.status,
                "recipients": match.all_players,
            },
        )

        if not lp_updates:
            return

        await event_bus.publish(
            "game.lp_update",
            {
                "match_id": match.id,
                "matchId": match.id,
                "results": lp_updates,
                "recipients": match.all_players,
            },
        )

    def _resolve_winner(
        self,
        match: Match,
        winner: TeamSide | str | int | None,
        lcu_match_data: Optional[dict[str, Any]],
    ) -> tuple[int, TeamSide]:
        if match.actual_winner in (1, 2):
            return self._team_side_from_value(match.actual_winner)

        extracted_winner = self._extract_winner_from_lcu(lcu_match_data)
        if extracted_winner is not None:
            return self._team_side_from_value(extracted_winner)

        if winner is None:
            raise ValidationError("Nao foi possivel determinar o vencedor da partida")

        if isinstance(winner, TeamSide):
            return winner.value, winner
        if isinstance(winner, int):
            return self._team_side_from_value(winner)
        if isinstance(winner, str):
            normalized = winner.strip().lower()
            if normalized in ("blue", "team1", "1"):
                return 1, TeamSide.BLUE
            if normalized in ("red", "team2", "2"):
                return 2, TeamSide.RED

        raise ValidationError(f"Vencedor invalido: {winner}")

    @staticmethod
    def _team_side_from_value(value: int) -> tuple[int, TeamSide]:
        if value == 1:
            return 1, TeamSide.BLUE
        if value == 2:
            return 2, TeamSide.RED
        raise ValidationError(f"Vencedor invalido: {value}")

    @staticmethod
    def _extract_winner_from_lcu(lcu_match_data: Optional[dict[str, Any]]) -> Optional[int]:
        if not lcu_match_data:
            return None

        for team in lcu_match_data.get("teams", []):
            if team.get("win") == "Win" or bool(team.get("isWinner")):
                team_id = team.get("teamId")
                if team_id in (100, 1, "100", "1"):
                    return 1
                if team_id in (200, 2, "200", "2"):
                    return 2

        for participant in lcu_match_data.get("participants", []):
            stats = participant.get("stats") if isinstance(participant.get("stats"), dict) else {}
            if bool(participant.get("win")) or bool(stats.get("win")):
                team_id = participant.get("teamId")
                if team_id in (100, 1, "100", "1"):
                    return 1
                if team_id in (200, 2, "200", "2"):
                    return 2

        return None

    @staticmethod
    def _winner_label(winner_side: TeamSide) -> str:
        return "blue" if winner_side == TeamSide.BLUE else "red"

    @staticmethod
    def _apply_player_kda(player: Player, history: list[list[dict[str, Any]]]) -> None:
        name = player.summoner_name
        if kda_line(history[-1], name) is None:  # sem dados nesta partida, a média fica
            return
        player.set_kda([line for participants in history if (line := kda_line(participants, name))])

    @staticmethod
    def _merge_participant_rating_updates(
        participants_data: Optional[list[dict[str, Any]]],
        updates: list[dict[str, Any]],
    ) -> Optional[list[dict[str, Any]]]:
        if not participants_data:
            return participants_data

        updates_by_name = {
            normalize_identity(update["summonerName"]): update
            for update in updates
        }
        merged: list[dict[str, Any]] = []
        for participant in participants_data:
            summoner_name = participant.get("summonerName")
            if not summoner_name:
                merged.append(participant)
                continue

            update = updates_by_name.get(normalize_identity(str(summoner_name)))
            if not update:
                merged.append(participant)
                continue

            enriched = dict(participant)
            enriched.update(
                {
                    "won": update["won"],
                    "lpChange": update["lpChange"],
                    "newLp": update["newLp"],
                    "mmrChange": update["mmrChange"],
                    "newMmr": update["newMmr"],
                }
            )
            merged.append(enriched)

        return merged

    @staticmethod
    def _build_lp_updates_from_match(match: Match) -> list[dict[str, Any]]:
        lp_changes = match.lp_changes or {}
        mmr_changes = match.mmr_changes or {}
        participants = match.participants_data or []
        participants_by_name = {
            normalize_identity(str(participant.get("summonerName"))): participant
            for participant in participants
            if participant.get("summonerName")
        }

        updates: list[dict[str, Any]] = []
        for summoner_name, lp_change in lp_changes.items():
            participant = participants_by_name.get(normalize_identity(str(summoner_name)), {})
            updates.append(
                {
                    "summonerName": summoner_name,
                    "lpChange": lp_change,
                    "mmrChange": mmr_changes.get(summoner_name, 0),
                    "newLp": participant.get("newLp"),
                    "newMmr": participant.get("newMmr"),
                    "won": participant.get("won"),
                }
            )
        return updates
