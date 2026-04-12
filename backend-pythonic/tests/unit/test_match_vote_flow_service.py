from __future__ import annotations

import pytest

from app.application.services.match_vote_flow_service import MatchVoteFlowService
from app.application.services.match_vote_service import MatchVoteService, VoteResult
from app.domain.entities.match import Match


class FakeMatchRepository:
    def __init__(self, match: Match) -> None:
        self.match = match
        self.updated = False

    async def get_by_id(self, id: int) -> Match | None:
        return self.match if self.match.id == id else None

    async def update(self, entity: Match) -> Match:
        self.updated = True
        self.match = entity
        return entity


class FakeVoteService:
    def __init__(self, result: VoteResult) -> None:
        self._result = result
        self.created_sessions: list[tuple[int, list[str]]] = []
        self._session_exists = False

    async def get_session(self, match_id: int):
        return object() if self._session_exists else None

    async def create_session(self, match_id: int, players: list[str]):
        self.created_sessions.append((match_id, players))
        self._session_exists = True
        return object()

    async def vote(self, match_id: int, summoner_name: str, lcu_game_id: int, vote_weight: int | None = None):
        return self._result


class FakeSpecialUserService:
    def __init__(self, vote_weight: int = 1) -> None:
        self.vote_weight = vote_weight

    async def get_vote_weight(self, summoner_name: str) -> int:
        return self.vote_weight


class FakeLcuService:
    def __init__(self, game_details: dict | None) -> None:
        self.game_details = game_details
        self.requested_ids: list[int] = []

    async def get_game_details(self, game_id: int) -> dict | None:
        self.requested_ids.append(game_id)
        return self.game_details


class FakeMonitoringService:
    def __init__(self) -> None:
        self.linked_games: list[tuple[int, int]] = []

    async def link_lcu_game(self, match_id: int, lcu_game_id: int) -> bool:
        self.linked_games.append((match_id, lcu_game_id))
        return True


class FakeCompletionService:
    def __init__(self, repository: FakeMatchRepository) -> None:
        self.calls: list[dict] = []
        self.repository = repository

    async def complete_match(
        self,
        match_id: int,
        winner,
        *,
        reported_by: str | None = None,
        source: str = "manual",
        lcu_match_data: dict | None = None,
        lcu_game_id: int | None = None,
    ):
        self.calls.append(
            {
                "match_id": match_id,
                "winner": winner,
                "reported_by": reported_by,
                "source": source,
                "lcu_match_data": lcu_match_data,
                "lcu_game_id": lcu_game_id,
            }
        )
        match = self.repository.match
        match.status = "completed"
        match.winner_team = int(winner)
        if lcu_match_data:
            match.lcu_match_data = lcu_match_data
            match.detected_by_lcu = True
        if lcu_game_id is not None:
            match.riot_game_id = str(lcu_game_id)
        return type(
            "Result",
            (),
            {
                "completed": True,
                "already_completed": False,
                "lp_updates": [],
                "winner_team": int(winner),
                "winner_side": winner,
                "source": source,
                "reported_by": reported_by,
                "match": match,
            },
        )()


def _build_match(
    *,
    custom_session_id: str = "session-player1",
    lcu_match_data: dict | None = None,
    riot_game_id: str | None = None,
) -> Match:
    players = [f"Player{i}#BR1" for i in range(1, 11)]
    match = Match(
        status="in_progress",
        team1_players_json=players[:5],
        team2_players_json=players[5:],
        pick_ban_data={
            "teams": {
                "blue": {
                    "players": [
                        {"summonerName": players[0], "championId": 11},
                        {"summonerName": players[1], "championId": 12},
                        {"summonerName": players[2], "championId": 13},
                        {"summonerName": players[3], "championId": 14},
                        {"summonerName": players[4], "championId": 15},
                    ]
                },
                "red": {
                    "players": [
                        {"summonerName": players[5], "championId": 21},
                        {"summonerName": players[6], "championId": 22},
                        {"summonerName": players[7], "championId": 23},
                        {"summonerName": players[8], "championId": 24},
                        {"summonerName": players[9], "championId": 25},
                    ]
                },
            }
        },
        participants_data=[{"summonerName": player} for player in players],
    )
    match.id = 77
    if custom_session_id:
        match.pick_ban_data["teams"]["blue"]["players"][0]["customSessionId"] = custom_session_id
        match.pick_ban_data["teams"]["blue"]["players"][0]["metadata"] = {
            "customSessionId": custom_session_id
        }
        match.participants_data[0]["customSessionId"] = custom_session_id
    if lcu_match_data is not None:
        match.lcu_match_data = lcu_match_data
    if riot_game_id is not None:
        match.riot_game_id = riot_game_id
    return match


def _build_consensus_result(game_id: int = 555) -> VoteResult:
    return VoteResult(
        success=True,
        match_id=77,
        summoner_name="Player1#BR1",
        lcu_game_id=game_id,
        current_votes=3,
        total_players=10,
        has_consensus=True,
        vote_weight=2,
        current_weighted_votes=6,
        required_votes=6,
        winning_game_id=game_id,
        vote_distribution={game_id: 6},
        voted_players=["Player1#BR1", "Player2#BR1", "Player3#BR1"],
    )


@pytest.mark.asyncio
async def test_consensus_links_match_and_emits_match_linked(monkeypatch) -> None:
    match = _build_match()
    repository = FakeMatchRepository(match)
    vote_service = FakeVoteService(_build_consensus_result())
    special_user_service = FakeSpecialUserService(vote_weight=2)
    lcu_service = FakeLcuService(
        {
            "gameId": 555,
            "gameMode": "CLASSIC",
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
                        "kills": 5,
                        "deaths": 1,
                        "assists": 8,
                        "doubleKills": 2,
                        "tripleKills": 1,
                        "quadraKills": 0,
                        "pentaKills": 0,
                        "champLevel": 16,
                        "totalDamageDealt": 50000,
                        "totalDamageDealtToChampions": 10000,
                        "totalDamageTaken": 14000,
                        "goldEarned": 12000,
                        "totalMinionsKilled": 180,
                        "neutralMinionsKilled": 20,
                        "visionScore": 25,
                        "wardsPlaced": 12,
                        "wardsKilled": 7,
                        "item0": 3001,
                        "item1": 3002,
                        "item2": 3003,
                        "item3": 3004,
                        "item4": 3005,
                        "item5": 3006,
                        "item6": 3364,
                    },
                },
            ],
        }
    )
    monitoring_service = FakeMonitoringService()
    completion_service = FakeCompletionService(repository)
    emitted_events: list[tuple[str, dict]] = []

    async def fake_publish(event_type: str, payload: dict) -> None:
        emitted_events.append((event_type, payload))

    monkeypatch.setattr(
        "app.application.services.match_vote_flow_service.event_bus.publish",
        fake_publish,
    )

    service = MatchVoteFlowService(
        match_repository=repository,
        vote_service=vote_service,
        special_user_service=special_user_service,
        lcu_service=lcu_service,
        monitoring_service=monitoring_service,
        completion_service=completion_service,
    )

    result = await service.submit_vote(
        77,
        "Player1#BR1",
        555,
        custom_session_id="session-player1",
    )

    assert result.linked is True
    assert result.should_link is True
    assert result.linked_winner == "blue"
    assert repository.updated is True
    assert match.status == "completed"
    assert match.riot_game_id == "555"
    assert match.detected_by_lcu is True
    assert match.actual_winner == 1
    assert match.pick_ban_data["winningTeam"] == "blue"
    assert match.participants_data[0]["championId"] == 11
    assert match.participants_data[0]["champLevel"] == 16
    assert match.participants_data[0]["championLevel"] == 16
    assert match.participants_data[0]["doubleKills"] == 2
    assert match.participants_data[0]["tripleKills"] == 1
    assert match.participants_data[0]["item0"] == 3001
    assert match.participants_data[0]["items"] == [3001, 3002, 3003, 3004, 3005, 3006]
    assert match.participants_data[0]["totalDamageTaken"] == 14000
    assert match.participants_data[0]["wardsPlaced"] == 12
    assert match.participants_data[0]["wardsKilled"] == 7
    assert monitoring_service.linked_games == [(77, 555)]
    assert completion_service.calls == [
        {
            "match_id": 77,
            "winner": 1,
            "reported_by": "Player1#BR1",
            "source": "match_vote_consensus",
            "lcu_match_data": lcu_service.game_details,
            "lcu_game_id": 555,
        }
    ]
    assert [name for name, _ in emitted_events] == [
        "match_vote_update",
        "match_vote_progress",
        "match_linked",
    ]
    vote_update_payload = emitted_events[0][1]
    assert vote_update_payload["status"] == "voted"
    assert vote_update_payload["votedCount"] == 3
    assert vote_update_payload["totalPlayers"] == 10
    assert vote_update_payload["winnerTeam"] == "blue"
    assert vote_update_payload["votedFor"] == "blue"


@pytest.mark.asyncio
async def test_special_user_weight_six_completes_simulated_match_with_persisted_lcu_data(
    monkeypatch,
) -> None:
    lcu_match_data = {
        "gameId": 555,
        "gameMode": "CLASSIC",
        "gameDuration": 2100,
        "teams": [
            {"teamId": 100, "win": "Win"},
            {"teamId": 200, "win": "Fail"},
        ],
    }
    match = _build_match(lcu_match_data=lcu_match_data, riot_game_id="555")
    repository = FakeMatchRepository(match)
    vote_service = MatchVoteService()
    special_user_service = FakeSpecialUserService(vote_weight=6)
    lcu_service = FakeLcuService({"gameId": 999})
    completion_service = FakeCompletionService(repository)
    emitted_events: list[tuple[str, dict]] = []

    async def fake_publish(event_type: str, payload: dict) -> None:
        emitted_events.append((event_type, payload))

    monkeypatch.setattr(
        "app.application.services.match_vote_flow_service.event_bus.publish",
        fake_publish,
    )

    service = MatchVoteFlowService(
        match_repository=repository,
        vote_service=vote_service,
        special_user_service=special_user_service,
        lcu_service=lcu_service,
        monitoring_service=FakeMonitoringService(),
        completion_service=completion_service,
    )

    result = await service.submit_vote(
        77,
        "Player1#BR1",
        555,
        custom_session_id="session-player1",
    )

    assert result.vote_weight == 6
    assert result.vote_result.current_weighted_votes == 6
    assert result.vote_result.required_votes == 6
    assert result.vote_result.has_consensus is True
    assert result.linked is True
    assert result.should_link is True
    assert match.status == "completed"
    assert match.riot_game_id == "555"
    assert match.detected_by_lcu is True
    assert match.lcu_match_data == lcu_match_data
    assert completion_service.calls[0]["lcu_match_data"] == lcu_match_data
    assert completion_service.calls[0]["lcu_game_id"] == 555
    assert lcu_service.requested_ids == []
    assert emitted_events[-1][0] == "match_linked"


@pytest.mark.asyncio
async def test_consensus_without_lcu_data_does_not_enable_should_link(monkeypatch) -> None:
    match = _build_match()
    repository = FakeMatchRepository(match)
    vote_service = FakeVoteService(_build_consensus_result(game_id=999))
    special_user_service = FakeSpecialUserService()
    lcu_service = FakeLcuService(None)
    emitted_events: list[tuple[str, dict]] = []

    async def fake_publish(event_type: str, payload: dict) -> None:
        emitted_events.append((event_type, payload))

    monkeypatch.setattr(
        "app.application.services.match_vote_flow_service.event_bus.publish",
        fake_publish,
    )

    service = MatchVoteFlowService(
        match_repository=repository,
        vote_service=vote_service,
        special_user_service=special_user_service,
        lcu_service=lcu_service,
        monitoring_service=FakeMonitoringService(),
        completion_service=FakeCompletionService(repository),
    )

    result = await service.submit_vote(
        77,
        "Player1#BR1",
        999,
        custom_session_id="session-player1",
    )

    assert result.vote_result.has_consensus is True
    assert result.should_link is False
    assert result.linked is False
    assert match.riot_game_id is None
    assert [name for name, _ in emitted_events] == [
        "match_vote_update",
        "match_vote_progress",
    ]
    vote_update_payload = emitted_events[0][1]
    assert vote_update_payload["status"] == "voted"
    assert vote_update_payload["votedCount"] == 3
    assert vote_update_payload["totalPlayers"] == 10
