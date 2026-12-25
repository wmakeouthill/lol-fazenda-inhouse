from __future__ import annotations

from dataclasses import dataclass

import pytest

from app.application.services.match_completion_service import MatchCompletionService
from app.domain.entities.match import Match
from app.domain.entities.player import Player
from app.domain.enums.player_state import PlayerState
from app.domain.enums.team_side import TeamSide


class FakeMatchRepository:
    def __init__(self, match: Match) -> None:
        self.match = match
        self.updated = False

    async def get_by_id(self, id: int) -> Match | None:
        return self.match if self.match.id == id else None

    async def get_by_id_for_update(self, match_id: int) -> Match | None:
        return await self.get_by_id(match_id)

    async def commit(self) -> None:
        pass

    async def get_kda_history(self, summoner_names, exclude_id) -> list:
        return []  # sem partidas anteriores

    async def update(self, entity: Match) -> Match:
        self.updated = True
        self.match = entity
        return entity


class FakePlayerRepository:
    def __init__(self, players: list[Player]) -> None:
        self.players = {player.summoner_name.lower(): player for player in players}
        self.updated_players: list[str] = []
        self.bulk_state_calls: list[tuple[list[str], PlayerState]] = []

    async def get_by_summoner_name(self, summoner_name: str) -> Player | None:
        return self.players.get(summoner_name.lower())

    async def update(self, entity: Player) -> Player:
        self.updated_players.append(entity.summoner_name)
        self.players[entity.summoner_name.lower()] = entity
        return entity

    async def bulk_update_state(self, summoner_names: list[str], new_state: PlayerState) -> int:
        self.bulk_state_calls.append((summoner_names, new_state))
        return len(summoner_names)


class FakeMonitoringService:
    def __init__(self) -> None:
        self.finalized: list[tuple[int, TeamSide]] = []

    async def finalize_game(self, match_id: int, winner: TeamSide, stats=None):
        self.finalized.append((match_id, winner))

        @dataclass(frozen=True)
        class Result:
            match_id: int
            lcu_game_id: int
            winner: TeamSide
            duration_seconds: int
            blue_kills: int
            red_kills: int
            ended_at: object

        return Result(
            match_id=match_id,
            lcu_game_id=555,
            winner=winner,
            duration_seconds=1980,
            blue_kills=20,
            red_kills=15,
            ended_at=None,
        )


def _build_players() -> list[Player]:
    players: list[Player] = []
    for idx in range(1, 11):
        player = Player(
            summoner_name=f"Player{idx}#BR1",
            custom_lp=100,
            custom_mmr=1000 + idx,
            custom_wins=0,
            custom_losses=0,
            custom_games_played=0,
            custom_win_streak=0,
            custom_peak_mmr=1000 + idx,
            avg_kills=0.0,
            avg_deaths=0.0,
            avg_assists=0.0,
            kda_ratio=0.0,
        )
        players.append(player)
    return players


def _build_match() -> Match:
    players = [f"Player{i}#BR1" for i in range(1, 11)]
    match = Match(
        status="in_progress",
        team1_players_json=players[:5],
        team2_players_json=players[5:],
        participants_data=[
            {
                "summonerName": player,
                "kills": 10,
                "deaths": 2,
                "assists": 8,
            }
            for player in players
        ],
        linked_results={"linkedBy": "Player1#BR1"},
    )
    match.id = 77
    match.riot_game_id = "555"
    match.actual_winner = 1
    return match


def _build_pick_ban_data() -> dict:
    blue_players = [
        {"summonerName": f"Player{i}#BR1", "championId": 10 + i}
        for i in range(1, 6)
    ]
    red_players = [
        {"summonerName": f"Player{i}#BR1", "championId": 10 + i}
        for i in range(6, 11)
    ]
    return {
        "teams": {
            "blue": {"players": blue_players},
            "red": {"players": red_players},
        }
    }


@pytest.mark.asyncio
async def test_complete_match_updates_match_players_and_events(monkeypatch) -> None:
    match = _build_match()
    players = _build_players()
    for player in players:
        player.current_mmr = 1400
    old_mmr = {p.summoner_name: p.custom_mmr for p in players}
    match_repo = FakeMatchRepository(match)
    player_repo = FakePlayerRepository(players)
    monitoring_service = FakeMonitoringService()
    emitted_events: list[tuple[str, dict]] = []

    async def fake_publish(event_type: str, payload: dict) -> None:
        emitted_events.append((event_type, payload))

    monkeypatch.setattr(
        "app.application.services.match_completion_service.event_bus.publish",
        fake_publish,
    )

    service = MatchCompletionService(
        match_repository=match_repo,
        player_repository=player_repo,
        monitoring_service=monitoring_service,
    )

    result = await service.complete_match(
        match_id=77,
        winner="red",
        reported_by="Player1#BR1",
        source="match_vote_consensus",
    )

    assert result.completed is True
    assert result.winner_team == 1
    assert match_repo.updated is True
    assert match.status == "completed"
    assert match.winner_team == 1
    assert match.duration == 1980
    assert match.lp_changes is not None
    assert len(match.lp_changes) == 10
    assert match.mmr_changes is not None
    assert len(match.mmr_changes) == 10
    # E231: a mesma conta da entrada e do recálculo, elo salvo mais LP
    for player in player_repo.players.values():
        assert player.custom_mmr == 1400 + player.custom_lp
        assert match.mmr_changes[player.summoner_name] == player.custom_mmr - old_mmr[player.summoner_name]
    assert player_repo.bulk_state_calls == [(match.all_players, PlayerState.IDLE)]
    assert monitoring_service.finalized == [(77, TeamSide.BLUE)]

    first_player = player_repo.players["player1#br1"]
    assert first_player.custom_wins == 1
    assert first_player.custom_games_played == 1
    assert first_player.avg_kills == 10
    assert first_player.avg_deaths == 2
    assert first_player.avg_assists == 8

    assert [name for name, _ in emitted_events] == ["game.ended", "game.lp_update"]
    assert emitted_events[0][1]["matchStatus"] == "completed"
    assert emitted_events[1][1]["results"]


@pytest.mark.asyncio
async def test_complete_match_is_idempotent_when_already_completed(monkeypatch) -> None:
    match = _build_match()
    match.status = "completed"
    match.winner_team = 1
    players = _build_players()
    match_repo = FakeMatchRepository(match)
    player_repo = FakePlayerRepository(players)

    async def fake_publish(event_type: str, payload: dict) -> None:
        raise AssertionError("nao deveria publicar eventos em chamada idempotente")

    monkeypatch.setattr(
        "app.application.services.match_completion_service.event_bus.publish",
        fake_publish,
    )

    service = MatchCompletionService(
        match_repository=match_repo,
        player_repository=player_repo,
        monitoring_service=FakeMonitoringService(),
    )

    result = await service.complete_match(
        match_id=77,
        winner="blue",
        reported_by="Player1#BR1",
        source="grpc.vote_winner",
    )

    assert result.already_completed is True
    assert result.completed is True
    assert player_repo.bulk_state_calls == []


@pytest.mark.asyncio
async def test_complete_match_preserves_lcu_duration_over_monitoring_duration(monkeypatch) -> None:
    match = _build_match()
    match.duration = 2222
    players = _build_players()
    match_repo = FakeMatchRepository(match)
    player_repo = FakePlayerRepository(players)

    async def fake_publish(event_type: str, payload: dict) -> None:
        return None

    monkeypatch.setattr(
        "app.application.services.match_completion_service.event_bus.publish",
        fake_publish,
    )

    service = MatchCompletionService(
        match_repository=match_repo,
        player_repository=player_repo,
        monitoring_service=FakeMonitoringService(),
    )

    result = await service.complete_match(
        match_id=77,
        winner="blue",
        reported_by="Player1#BR1",
        source="game_monitoring_service",
        lcu_match_data={
            "gameId": 555,
            "gameDuration": 2222,
            "teams": [
                {"teamId": 100, "win": "Win", "kills": 20},
                {"teamId": 200, "win": "Fail", "kills": 15},
            ],
        },
    )

    assert result.completed is True
    assert match.duration == 2222


@pytest.mark.asyncio
async def test_complete_match_persists_lcu_participant_stats(monkeypatch) -> None:
    match = _build_match()
    match.pick_ban_data = _build_pick_ban_data()
    players = _build_players()
    match_repo = FakeMatchRepository(match)
    player_repo = FakePlayerRepository(players)

    async def fake_publish(event_type: str, payload: dict) -> None:
        return None

    monkeypatch.setattr(
        "app.application.services.match_completion_service.event_bus.publish",
        fake_publish,
    )

    service = MatchCompletionService(
        match_repository=match_repo,
        player_repository=player_repo,
        monitoring_service=FakeMonitoringService(),
    )

    result = await service.complete_match(
        match_id=77,
        winner="blue",
        reported_by="Player1#BR1",
        source="game_monitoring_service",
        lcu_match_data={
            "gameId": 555,
            "gameDuration": 2100,
            "teams": [
                {"teamId": 100, "win": "Win"},
                {"teamId": 200, "win": "Fail"},
            ],
            "participants": [
                {
                    "teamId": 100,
                    "championId": 11,
                    "spell1Id": 4,
                    "spell2Id": 14,
                    "stats": {
                        "kills": 9,
                        "deaths": 3,
                        "assists": 12,
                        "doubleKills": 3,
                        "tripleKills": 1,
                        "quadraKills": 0,
                        "pentaKills": 0,
                        "champLevel": 17,
                        "totalDamageDealt": 60000,
                        "totalDamageDealtToChampions": 18000,
                        "totalDamageTaken": 22000,
                        "goldEarned": 15000,
                        "totalMinionsKilled": 210,
                        "neutralMinionsKilled": 18,
                        "visionScore": 34,
                        "wardsPlaced": 14,
                        "wardsKilled": 9,
                        "item0": 3001,
                        "item1": 3002,
                        "item2": 3003,
                        "item3": 3004,
                        "item4": 3005,
                        "item5": 3006,
                        "item6": 3364,
                    },
                }
            ],
        },
    )

    assert result.completed is True
    participant = next(
        p for p in (match.participants_data or [])
        if p.get("summonerName") == "Player1#BR1"
    )
    assert participant["champLevel"] == 17
    assert participant["championLevel"] == 17
    assert participant["doubleKills"] == 3
    assert participant["tripleKills"] == 1
    assert participant["totalDamageTaken"] == 22000
    assert participant["wardsPlaced"] == 14
    assert participant["wardsKilled"] == 9
    assert match.pick_ban_data["teams"]["blue"]["players"][0]["totalDamageTaken"] == 22000
