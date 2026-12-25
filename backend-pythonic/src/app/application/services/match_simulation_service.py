"""
Match simulation service.

Cria uma partida customizada em `in_progress` a partir de uma partida real
retornada pelo LCU, preservando o formato que o frontend/Electron esperam.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional
import time

from app.domain.names import normalize_identity
from app.application.services.active_match_payload_builder import (
    build_game_started_event_payload,
)
from app.domain.entities.match import Match
from app.domain.entities.player import Player
from app.domain.enums.match_status import MatchStatus
from app.domain.enums.player_state import PlayerState
from app.domain.exceptions import ValidationError
from app.domain.repositories.match_repository import MatchRepository
from app.domain.repositories.player_repository import PlayerRepository
from app.domain.schemas.match_schema import MatchResponse
from app.domain.schemas.unified_match_data import (
    DRAFT_PLAYER_MAPPING,
    DRAFT_SEQUENCE,
    LANES,
)

DEFAULT_SIMULATION_MMR = 1500
EXPECTED_PLAYERS = 10
EXPECTED_TEAM_SIZE = 5
BLUE_TEAM_ID = 100
RED_TEAM_ID = 200


@dataclass(frozen=True)
class MatchSimulationResult:
    """Resultado da simulacao de partida."""

    match: Match
    match_response: MatchResponse
    game_started_payload: dict[str, Any]
    response_body: dict[str, Any]


class MatchSimulationService:
    """Cria partidas simuladas a partir de payloads completos do LCU."""

    def __init__(
        self,
        match_repository: MatchRepository,
        player_repository: PlayerRepository,
    ) -> None:
        self._match_repository = match_repository
        self._player_repository = player_repository

    async def simulate_from_lcu_match(
        self,
        lcu_match_data: dict[str, Any],
        *,
        requested_by: str,
        requested_by_custom_session_id: Optional[str] = None,
    ) -> MatchSimulationResult:
        """Cria uma partida em andamento baseada em uma partida real anterior."""
        if not lcu_match_data:
            raise ValidationError("Dados da partida nao foram fornecidos")

        requester_session_id = str(requested_by_custom_session_id or "").strip() or None

        merged_participants = self._merge_participants_with_identities(lcu_match_data)
        if len(merged_participants) != EXPECTED_PLAYERS:
            raise ValidationError(
                "Partida deve ter exatamente 10 participantes para simulacao"
            )

        blue_team, red_team = self._split_teams(merged_participants)
        if len(blue_team) != EXPECTED_TEAM_SIZE or len(red_team) != EXPECTED_TEAM_SIZE:
            raise ValidationError(
                "Partida deve conter exatamente 5 jogadores em cada time"
            )

        players_by_name = await self._ensure_players(
            [*blue_team, *red_team],
            region=self._extract_region(lcu_match_data),
        )

        participants_data = self._build_participants_data(
            blue_team=blue_team,
            red_team=red_team,
            players_by_name=players_by_name,
            requested_by=requested_by,
            requested_by_custom_session_id=requester_session_id,
        )
        winner_team = self._extract_winner(lcu_match_data)
        pick_ban_data = self._build_pick_ban_data(
            blue_team=blue_team,
            red_team=red_team,
            players_by_name=players_by_name,
            lcu_match_data=lcu_match_data,
            winner_team=winner_team,
            requested_by=requested_by,
            requested_by_custom_session_id=requester_session_id,
        )

        game_duration = self._coerce_int(lcu_match_data.get("gameDuration"))
        riot_game_id = self._stringify_identifier(lcu_match_data.get("gameId"))
        blue_player_names = [str(participant["summonerName"]) for participant in blue_team]
        red_player_names = [str(participant["summonerName"]) for participant in red_team]

        match = Match(
            title="Partida Customizada",
            description="Partida simulada a partir da ultima partida real do LCU",
            created_by=requested_by,
            game_mode=str(lcu_match_data.get("gameMode") or "CLASSIC"),
            status=MatchStatus.IN_PROGRESS.value,
            duration=game_duration,
            average_mmr_team1=self._calculate_average_mmr(blue_player_names, players_by_name),
            average_mmr_team2=self._calculate_average_mmr(red_player_names, players_by_name),
            participants_data=participants_data,
            pick_ban_data=pick_ban_data,
            riot_game_id=riot_game_id,
            detected_by_lcu=True,
            lcu_match_data=lcu_match_data,
            winner_team=winner_team,
            actual_winner=winner_team,
            linked_results={
                "source": "admin_simulation",
                "simulatedBy": requested_by,
                "lcuGameId": self._coerce_int(lcu_match_data.get("gameId")),
            },
        )
        match.team1_players = blue_player_names
        match.team2_players = red_player_names

        match = await self._match_repository.add(match)
        match.pick_ban_data = {
            **(match.pick_ban_data or {}),
            "matchId": match.id,
        }
        await self._match_repository.update(match)
        await self._player_repository.bulk_update_state(
            match.all_players,
            PlayerState.IN_GAME,
        )

        match_response = self._to_match_response(match)
        game_started_payload = build_game_started_event_payload(match_response)

        return MatchSimulationResult(
            match=match,
            match_response=match_response,
            game_started_payload=game_started_payload,
            response_body={
                "success": True,
                "matchId": match.id,
                "riotGameId": riot_game_id or "N/A",
                "winner": winner_team,
                "duration": game_duration,
                "blueTeam": blue_player_names,
                "redTeam": red_player_names,
                "status": game_started_payload.get("status"),
                "gameData": game_started_payload.get("gameData"),
                "message": (
                    "Partida simulada criada com sucesso e iniciada em game in progress."
                ),
            },
        )

    async def _ensure_players(
        self,
        participants: list[dict[str, Any]],
        *,
        region: str,
    ) -> dict[str, Player]:
        players_by_name: dict[str, Player] = {}

        for participant in participants:
            summoner_name = str(participant.get("summonerName") or "").strip()
            if not summoner_name:
                raise ValidationError("Participante sem summonerName valido")

            player = await self._player_repository.get_by_summoner_name(summoner_name)
            if player is None:
                player = Player(
                    summoner_name=summoner_name,
                    region=region,
                    puuid=participant.get("puuid"),
                    summoner_id=self._stringify_identifier(
                        participant.get("summonerId") or participant.get("accountId")
                    ),
                    state=PlayerState.IN_GAME.value,
                    custom_mmr=DEFAULT_SIMULATION_MMR,
                    custom_peak_mmr=DEFAULT_SIMULATION_MMR,
                )
                player = await self._player_repository.add(player)
            else:
                changed = False
                incoming_puuid = str(participant["puuid"]) if participant.get("puuid") else None
                current_puuid = player.puuid or ""
                # Só atualiza PUUID via simulação se o jogador ainda não tem um PUUID real
                # (>= 50 chars = PUUID real da Riot). Nunca sobrescreve PUUID real com fake.
                if incoming_puuid and len(current_puuid) < 50:
                    player.puuid = incoming_puuid
                    changed = True
                participant_summoner_id = self._stringify_identifier(
                    participant.get("summonerId") or participant.get("accountId")
                )
                if participant_summoner_id and not player.summoner_id:
                    player.summoner_id = participant_summoner_id
                    changed = True
                if region and player.region != region:
                    player.region = region
                    changed = True
                if changed:
                    player = await self._player_repository.update(player)

            players_by_name[normalize_identity(summoner_name)] = player

        return players_by_name

    def _merge_participants_with_identities(
        self,
        lcu_match_data: dict[str, Any],
    ) -> list[dict[str, Any]]:
        participants_stats = list(lcu_match_data.get("participants") or [])
        participant_identities = list(lcu_match_data.get("participantIdentities") or [])
        identity_index = {
            self._coerce_int(identity.get("participantId")): identity
            for identity in participant_identities
            if self._coerce_int(identity.get("participantId")) is not None
        }

        merged_participants: list[dict[str, Any]] = []
        for participant in participants_stats:
            merged = dict(participant)
            participant_id = self._coerce_int(participant.get("participantId"))
            identity = identity_index.get(participant_id)
            player_info = identity.get("player") if isinstance(identity, dict) else None
            if isinstance(player_info, dict):
                game_name = str(player_info.get("gameName") or "").strip()
                tag_line = str(player_info.get("tagLine") or "").strip()
                combined_name = self._build_summoner_name(
                    game_name=game_name,
                    tag_line=tag_line,
                    fallback=player_info.get("summonerName"),
                )
                if combined_name:
                    merged["summonerName"] = combined_name
                if game_name:
                    merged["gameName"] = game_name
                if tag_line:
                    merged["tagLine"] = tag_line
                if player_info.get("puuid"):
                    merged["puuid"] = player_info["puuid"]
                if player_info.get("accountId"):
                    merged["accountId"] = player_info["accountId"]
                if player_info.get("summonerId"):
                    merged["summonerId"] = player_info["summonerId"]

            if not merged.get("summonerName"):
                fallback_name = self._build_summoner_name(
                    game_name=str(merged.get("gameName") or "").strip(),
                    tag_line=str(merged.get("tagLine") or "").strip(),
                    fallback=merged.get("summonerName"),
                )
                if fallback_name:
                    merged["summonerName"] = fallback_name

            champion_id = self._coerce_int(merged.get("championId"))
            if champion_id is not None and not merged.get("championName"):
                merged["championName"] = f"Champion {champion_id}"

            merged_participants.append(merged)

        return merged_participants

    def _split_teams(
        self,
        participants: list[dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        ordered_participants = sorted(
            participants,
            key=lambda participant: self._coerce_int(participant.get("participantId")) or 999,
        )

        blue_team: list[dict[str, Any]] = []
        red_team: list[dict[str, Any]] = []
        for participant in ordered_participants:
            team_id = self._normalize_team_id(participant.get("teamId"))
            if team_id == BLUE_TEAM_ID:
                blue_team.append(participant)
            elif team_id == RED_TEAM_ID:
                red_team.append(participant)

        return blue_team, red_team

    def _build_participants_data(
        self,
        *,
        blue_team: list[dict[str, Any]],
        red_team: list[dict[str, Any]],
        players_by_name: dict[str, Player],
        requested_by: str,
        requested_by_custom_session_id: Optional[str],
    ) -> list[dict[str, Any]]:
        participants_data: list[dict[str, Any]] = []
        participants_data.extend(
            self._build_team_participants_data(
                team_participants=blue_team,
                players_by_name=players_by_name,
                team_number=1,
                start_index=0,
                requested_by=requested_by,
                requested_by_custom_session_id=requested_by_custom_session_id,
            )
        )
        participants_data.extend(
            self._build_team_participants_data(
                team_participants=red_team,
                players_by_name=players_by_name,
                team_number=2,
                start_index=EXPECTED_TEAM_SIZE,
                requested_by=requested_by,
                requested_by_custom_session_id=requested_by_custom_session_id,
            )
        )
        return participants_data

    def _build_team_participants_data(
        self,
        *,
        team_participants: list[dict[str, Any]],
        players_by_name: dict[str, Player],
        team_number: int,
        start_index: int,
        requested_by: str,
        requested_by_custom_session_id: Optional[str],
    ) -> list[dict[str, Any]]:
        built: list[dict[str, Any]] = []
        for team_offset, participant in enumerate(team_participants):
            summoner_name = str(participant["summonerName"])
            player = players_by_name[normalize_identity(summoner_name)]
            lane = LANES[team_offset] if team_offset < len(LANES) else "fill"
            participant_data = {
                "summonerName": summoner_name,
                "playerId": player.id,
                "puuid": participant.get("puuid"),
                "mmr": int(
                    DEFAULT_SIMULATION_MMR if player.custom_mmr is None else player.custom_mmr
                ),
                "customLp": int(player.custom_lp or 0),
                "teamIndex": start_index + team_offset,
                "team": team_number,
                "primaryLane": lane,
                "secondaryLane": lane,
                "assignedLane": lane,
                "isAutofill": False,
                "laneBadge": "primary",
                "acceptanceStatus": 1,
                "hasAccepted": True,
                "metadata": {
                    "simulated": True,
                    "source": "admin_simulation",
                },
            }
            self._attach_requester_session(
                participant_data,
                summoner_name=summoner_name,
                requested_by=requested_by,
                custom_session_id=requested_by_custom_session_id,
            )
            built.append(participant_data)
        return built

    def _build_pick_ban_data(
        self,
        *,
        blue_team: list[dict[str, Any]],
        red_team: list[dict[str, Any]],
        players_by_name: dict[str, Player],
        lcu_match_data: dict[str, Any],
        winner_team: Optional[int],
        requested_by: str,
        requested_by_custom_session_id: Optional[str],
    ) -> dict[str, Any]:
        blue_bans = self._extract_team_bans(lcu_match_data, BLUE_TEAM_ID)
        red_bans = self._extract_team_bans(lcu_match_data, RED_TEAM_ID)
        blue_players = self._build_team_players(
            team_participants=blue_team,
            players_by_name=players_by_name,
            team_number=1,
            start_index=0,
            requested_by=requested_by,
            requested_by_custom_session_id=requested_by_custom_session_id,
        )
        red_players = self._build_team_players(
            team_participants=red_team,
            players_by_name=players_by_name,
            team_number=2,
            start_index=EXPECTED_TEAM_SIZE,
            requested_by=requested_by,
            requested_by_custom_session_id=requested_by_custom_session_id,
        )
        actions = self._build_draft_actions(
            blue_players=blue_players,
            red_players=red_players,
            blue_bans=blue_bans,
            red_bans=red_bans,
        )
        winner_side = "blue" if winner_team == 1 else "red" if winner_team == 2 else None

        pick_ban_data = {
            "phase": "in_game",
            "status": MatchStatus.IN_PROGRESS.value,
            "currentPhase": "completed",
            "currentIndex": len(DRAFT_SEQUENCE),
            "currentAction": len(DRAFT_SEQUENCE),
            "currentPlayer": None,
            "currentActionType": None,
            "currentTeam": None,
            "timeRemaining": 0,
            "timerSeconds": 0,
            "lastActionStartMs": int(time.time() * 1000),
            "actions": actions,
            "phases": list(actions),
            "teams": {
                "blue": {
                    "name": "Blue Team",
                    "teamNumber": 1,
                    "averageMmr": self._calculate_average_mmr_from_players(blue_players),
                    "players": blue_players,
                    "allBans": blue_bans,
                    "allPicks": [
                        player["championId"]
                        for player in blue_players
                        if player.get("championId") is not None
                    ],
                    "win": winner_team == 1,
                },
                "red": {
                    "name": "Red Team",
                    "teamNumber": 2,
                    "averageMmr": self._calculate_average_mmr_from_players(red_players),
                    "players": red_players,
                    "allBans": red_bans,
                    "allPicks": [
                        player["championId"]
                        for player in red_players
                        if player.get("championId") is not None
                    ],
                    "win": winner_team == 2,
                },
            },
            "blueBans": blue_bans,
            "redBans": red_bans,
            "team1Bans": blue_bans,
            "team2Bans": red_bans,
            "team1": blue_players,
            "team2": red_players,
            "riotGameId": self._stringify_identifier(lcu_match_data.get("gameId")),
            "lcuGameId": self._coerce_int(lcu_match_data.get("gameId")),
            "gameCreation": self._coerce_int(lcu_match_data.get("gameCreation")),
            "gameDuration": self._coerce_int(lcu_match_data.get("gameDuration")),
            "lcuMatchData": lcu_match_data,
            "simulated": True,
        }
        if winner_side:
            pick_ban_data["winningTeam"] = winner_side
        return pick_ban_data

    def _build_team_players(
        self,
        *,
        team_participants: list[dict[str, Any]],
        players_by_name: dict[str, Player],
        team_number: int,
        start_index: int,
        requested_by: str,
        requested_by_custom_session_id: Optional[str],
    ) -> list[dict[str, Any]]:
        team_players: list[dict[str, Any]] = []
        for team_offset, participant in enumerate(team_participants):
            summoner_name = str(participant["summonerName"])
            player = players_by_name[normalize_identity(summoner_name)]
            lane = LANES[team_offset] if team_offset < len(LANES) else "fill"
            game_name, tag_line = self._split_summoner_name(summoner_name)
            champion_id = self._coerce_int(participant.get("championId"))
            champion_name = participant.get("championName")
            stats = participant.get("stats") if isinstance(participant.get("stats"), dict) else {}
            item_ids = [
                self._coerce_int(stats.get(f"item{item_index}")) or 0
                for item_index in range(7)
            ]
            team_player = {
                "playerId": player.id,
                "summonerName": summoner_name,
                "gameName": game_name,
                "tagLine": tag_line,
                "puuid": participant.get("puuid"),
                "mmr": int(
                    DEFAULT_SIMULATION_MMR if player.custom_mmr is None else player.custom_mmr
                ),
                "customLp": int(player.custom_lp or 0),
                "profileIconId": 29,
                "summonerLevel": None,
                "teamIndex": start_index + team_offset,
                "assignedLane": lane,
                "primaryLane": lane,
                "secondaryLane": lane,
                "isAutofill": False,
                "laneBadge": "primary",
                "acceptanceStatus": 1,
                "hasAccepted": True,
                "hasConfirmed": True,
                "championId": champion_id,
                "championName": champion_name,
                "spell1Id": self._coerce_int(participant.get("spell1Id")),
                "spell2Id": self._coerce_int(participant.get("spell2Id")),
                "kills": self._coerce_int(stats.get("kills")) or 0,
                "deaths": self._coerce_int(stats.get("deaths")) or 0,
                "assists": self._coerce_int(stats.get("assists")) or 0,
                "totalDamageDealt": self._coerce_int(stats.get("totalDamageDealt")) or 0,
                "totalDamageDealtToChampions": (
                    self._coerce_int(stats.get("totalDamageDealtToChampions")) or 0
                ),
                "goldEarned": self._coerce_int(stats.get("goldEarned")) or 0,
                "totalMinionsKilled": self._coerce_int(stats.get("totalMinionsKilled")) or 0,
                "neutralMinionsKilled": self._coerce_int(stats.get("neutralMinionsKilled")) or 0,
                "cs": (
                    (self._coerce_int(stats.get("totalMinionsKilled")) or 0)
                    + (self._coerce_int(stats.get("neutralMinionsKilled")) or 0)
                ),
                "visionScore": self._coerce_int(stats.get("visionScore")) or 0,
                "champLevel": (
                    self._coerce_int(stats.get("champLevel"))
                    or self._coerce_int(stats.get("championLevel"))
                    or 0
                ),
                "firstBloodKill": bool(stats.get("firstBloodKill")),
                "items": item_ids[:6],
                "item0": item_ids[0],
                "item1": item_ids[1],
                "item2": item_ids[2],
                "item3": item_ids[3],
                "item4": item_ids[4],
                "item5": item_ids[5],
                "item6": item_ids[6],
                "endGameStats": stats,
                "actions": [],
                "metadata": {
                    "simulated": True,
                    "source": "admin_simulation",
                },
            }
            self._attach_requester_session(
                team_player,
                summoner_name=summoner_name,
                requested_by=requested_by,
                custom_session_id=requested_by_custom_session_id,
            )
            team_players.append(team_player)
        return team_players

    def _build_draft_actions(
        self,
        *,
        blue_players: list[dict[str, Any]],
        red_players: list[dict[str, Any]],
        blue_bans: list[int],
        red_bans: list[int],
    ) -> list[dict[str, Any]]:
        actions: list[dict[str, Any]] = []
        ban_positions = {"blue": 0, "red": 0}
        team_players = {"blue": blue_players, "red": red_players}
        team_bans = {"blue": blue_bans, "red": red_bans}
        completed_at_base = int(time.time() * 1000)

        for sequence in DRAFT_SEQUENCE:
            action_index = int(sequence["index"])
            team_key = "blue" if int(sequence["team"]) == 1 else "red"
            player_index = DRAFT_PLAYER_MAPPING[action_index]
            player = team_players[team_key][player_index]
            action_type = str(sequence["type"])

            champion_id: Optional[int]
            champion_name: Optional[str]
            if action_type == "pick":
                champion_id = self._coerce_int(player.get("championId"))
                champion_name = player.get("championName")
            else:
                current_ban_position = ban_positions[team_key]
                champion_id = (
                    team_bans[team_key][current_ban_position]
                    if current_ban_position < len(team_bans[team_key])
                    else None
                )
                champion_name = f"Champion {champion_id}" if champion_id is not None else None
                ban_positions[team_key] = current_ban_position + 1

            status = "completed" if champion_id is not None else "skipped"
            action = {
                "index": action_index,
                "type": action_type,
                "phase": sequence["phase"],
                "team": int(sequence["team"]),
                "byPlayer": player.get("summonerName"),
                "championId": champion_id,
                "championName": champion_name,
                "status": status,
                "completedAt": completed_at_base + action_index,
            }
            actions.append(action)
            player.setdefault("actions", []).append(action.copy())

        return actions

    def _extract_team_bans(
        self,
        lcu_match_data: dict[str, Any],
        team_id: int,
    ) -> list[int]:
        teams = lcu_match_data.get("teams") or []
        for team in teams:
            if self._normalize_team_id(team.get("teamId")) != team_id:
                continue
            bans = []
            for ban in team.get("bans") or []:
                champion_id = self._coerce_int(
                    ban.get("championId") if isinstance(ban, dict) else ban
                )
                if champion_id is not None and champion_id > 0:
                    bans.append(champion_id)
            if bans:
                return bans[:EXPECTED_TEAM_SIZE]
        return []

    def _extract_winner(self, lcu_match_data: dict[str, Any]) -> Optional[int]:
        for team in lcu_match_data.get("teams") or []:
            if team.get("win") == "Win" or bool(team.get("isWinner")):
                return 1 if self._normalize_team_id(team.get("teamId")) == BLUE_TEAM_ID else 2

        for participant in lcu_match_data.get("participants") or []:
            stats = participant.get("stats") if isinstance(participant.get("stats"), dict) else {}
            if bool(participant.get("win")) or bool(stats.get("win")):
                return 1 if self._normalize_team_id(participant.get("teamId")) == BLUE_TEAM_ID else 2

        return None

    def _calculate_average_mmr(
        self,
        player_names: list[str],
        players_by_name: dict[str, Player],
    ) -> int:
        found = [players_by_name.get(normalize_identity(name)) for name in player_names]
        mmr_values = [
            int(DEFAULT_SIMULATION_MMR if player.custom_mmr is None else player.custom_mmr)
            for player in found
            if player is not None
        ]
        if not mmr_values:
            return DEFAULT_SIMULATION_MMR
        return int(sum(mmr_values) / len(mmr_values))

    def _calculate_average_mmr_from_players(
        self,
        team_players: list[dict[str, Any]],
    ) -> int:
        mmr_values = [
            int(DEFAULT_SIMULATION_MMR if player.get("mmr") is None else player["mmr"])
            for player in team_players
        ]
        if not mmr_values:
            return DEFAULT_SIMULATION_MMR
        return int(sum(mmr_values) / len(mmr_values))

    def _to_match_response(self, match: Match) -> MatchResponse:
        return MatchResponse(
            id=match.id or 0,
            status=MatchStatus(match.status),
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

    @staticmethod
    def _extract_region(lcu_match_data: dict[str, Any]) -> str:
        region = (
            lcu_match_data.get("platformId")
            or lcu_match_data.get("region")
            or "br1"
        )
        return normalize_identity(str(region)) or "br1"

    @staticmethod
    def _build_summoner_name(
        *,
        game_name: str,
        tag_line: str,
        fallback: Any,
    ) -> str:
        if game_name and tag_line:
            return f"{game_name}#{tag_line}"
        if fallback:
            return str(fallback).strip()
        return game_name

    @staticmethod
    def _split_summoner_name(summoner_name: str) -> tuple[str, str]:
        if "#" not in summoner_name:
            return summoner_name, ""
        game_name, tag_line = summoner_name.split("#", 1)
        return game_name, tag_line

    @classmethod
    def _attach_requester_session(
        cls,
        payload: dict[str, Any],
        *,
        summoner_name: str,
        requested_by: str,
        custom_session_id: Optional[str],
    ) -> None:
        if not custom_session_id:
            return
        if cls._normalize_identity(summoner_name) != cls._normalize_identity(requested_by):
            return

        payload["customSessionId"] = custom_session_id
        metadata = payload.get("metadata")
        if isinstance(metadata, dict):
            metadata["customSessionId"] = custom_session_id

    @staticmethod
    def _normalize_identity(value: Any) -> str:
        return normalize_identity(value).replace(" ", "")

    @staticmethod
    def _normalize_team_id(value: Any) -> int:
        normalized = MatchSimulationService._coerce_int(value)
        if normalized == RED_TEAM_ID:
            return RED_TEAM_ID
        return BLUE_TEAM_ID

    @staticmethod
    def _coerce_int(value: Any) -> Optional[int]:
        if value is None or value == "":
            return None
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, int):
            return value
        if isinstance(value, float):
            return int(value)
        text_value = str(value).strip()
        if not text_value:
            return None
        if text_value.isdigit():
            return int(text_value)
        return None

    @staticmethod
    def _stringify_identifier(value: Any) -> Optional[str]:
        if value is None or value == "":
            return None
        return str(value)
