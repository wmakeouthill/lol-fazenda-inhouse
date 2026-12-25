from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from app.application.services.match_simulation_service import MatchSimulationService
from app.application.services.special_user_service import SpecialUserService
from app.domain.enums.match_status import MatchStatus
from app.domain.enums.player_state import PlayerState


class _FakeMatchRepository:
    def __init__(self) -> None:
        self.saved_match = None
        self.updated_match = None

    async def add(self, entity):
        entity.id = 77
        self.saved_match = entity
        return entity

    async def update(self, entity):
        self.updated_match = entity
        return entity


class _FakePlayerRepository:
    def __init__(self) -> None:
        self.players: dict[str, Any] = {}
        self.updated_states: dict[str, str] = {}
        self._next_id = 1

    async def get_by_summoner_name(self, summoner_name: str):
        return self.players.get(summoner_name.lower())

    async def add(self, entity):
        entity.id = self._next_id
        self._next_id += 1
        self.players[entity.summoner_name.lower()] = entity
        return entity

    async def update(self, entity):
        self.players[entity.summoner_name.lower()] = entity
        return entity

    async def bulk_update_state(self, summoner_names: list[str], new_state):
        state_value = new_state.value if hasattr(new_state, "value") else str(new_state)
        for summoner_name in summoner_names:
            player = self.players[summoner_name.lower()]
            player.state = state_value
            self.updated_states[summoner_name] = state_value
        return len(summoner_names)


@pytest.mark.asyncio
async def test_simulate_from_lcu_match_creates_in_progress_match() -> None:
    match_repository = _FakeMatchRepository()
    player_repository = _FakePlayerRepository()
    service = MatchSimulationService(match_repository, player_repository)

    result = await service.simulate_from_lcu_match(
        _build_lcu_match_payload(),
        requested_by="Blue1#BR1",
        requested_by_custom_session_id="session-blue1",
    )

    assert result.match.status == MatchStatus.IN_PROGRESS.value
    assert result.match.actual_winner == 1
    assert result.match.winner_team == 1
    assert result.match.lcu_match_data["gameId"] == 98765
    assert len(result.match.team1_players) == 5
    assert len(result.match.team2_players) == 5
    assert result.response_body["success"] is True
    assert result.response_body["matchId"] == 77
    assert result.response_body["status"] == MatchStatus.IN_PROGRESS.value
    assert result.response_body["gameData"]["matchId"] == 77
    assert result.response_body["gameData"]["team1"][0]["customSessionId"] == "session-blue1"
    assert result.game_started_payload["matchId"] == 77
    assert result.game_started_payload["status"] == MatchStatus.IN_PROGRESS.value
    assert result.game_started_payload["gameData"]["status"] == MatchStatus.IN_PROGRESS.value
    assert result.game_started_payload["gameData"]["originalMatchData"]["gameId"] == 98765
    assert result.game_started_payload["gameData"]["pickBanData"]["lcuGameId"] == 98765
    assert result.game_started_payload["gameData"]["pickBanData"]["lcuMatchData"]["gameId"] == 98765
    assert result.match.participants_data[0]["customSessionId"] == "session-blue1"
    assert result.match.pick_ban_data["currentIndex"] == 20
    assert len(result.match.pick_ban_data["actions"]) == 20
    assert result.match.pick_ban_data["teams"]["blue"]["allBans"] == [101, 102, 103, 104, 105]
    assert result.match.pick_ban_data["teams"]["red"]["allBans"] == [201, 202, 203, 204, 205]
    assert result.match.pick_ban_data["teams"]["blue"]["players"][0]["item0"] == 3001
    assert result.match.pick_ban_data["teams"]["blue"]["players"][0]["items"] == [
        3001,
        3002,
        3003,
        3004,
        3005,
        3006,
    ]
    assert len(result.match.participants_data or []) == 10
    assert all(
        state == PlayerState.IN_GAME.value
        for state in player_repository.updated_states.values()
    )


@pytest.mark.asyncio
async def test_special_user_defaults_to_vote_weight_6(monkeypatch) -> None:
    service = SpecialUserService()

    async def fake_read_special_users():
        return {"Admin#BR1"}

    monkeypatch.setattr(service, "_read_special_users", fake_read_special_users)

    config = await service.get_user_config("Admin#BR1")

    assert config.vote_weight == 6
    assert config.allow_multiple_votes is False
    assert config.max_votes == 1


def _build_lcu_match_payload() -> dict[str, Any]:
    participants: list[dict[str, Any]] = []
    identities: list[dict[str, Any]] = []

    for index in range(10):
        participant_id = index + 1
        is_blue = index < 5
        team_id = 100 if is_blue else 200
        champion_id = 11 + index
        game_name = f"{'Blue' if is_blue else 'Red'}{index + 1}"

        participants.append(
            {
                "participantId": participant_id,
                "teamId": team_id,
                "championId": champion_id,
                "spell1Id": 4,
                "spell2Id": 7,
                "stats": {
                    "win": is_blue,
                    "kills": participant_id,
                    "deaths": index,
                    "assists": participant_id + 2,
                    "totalDamageDealtToChampions": 1000 + participant_id,
                    "goldEarned": 12000 + participant_id,
                    "totalMinionsKilled": 180 + participant_id,
                    "neutralMinionsKilled": 12,
                    "visionScore": 20 + participant_id,
                    "item0": 3001,
                    "item1": 3002,
                    "item2": 3003,
                    "item3": 3004,
                    "item4": 3005,
                    "item5": 3006,
                    "item6": 3364,
                },
            }
        )
        identities.append(
            {
                "participantId": participant_id,
                "player": {
                    "gameName": game_name,
                    "tagLine": "BR1",
                    "puuid": f"puuid-{participant_id}",
                    "accountId": f"account-{participant_id}",
                    "summonerId": f"summoner-{participant_id}",
                },
            }
        )

    return {
        "gameId": 98765,
        "gameCreation": 1710000000000,
        "gameDuration": 2140,
        "gameMode": "CLASSIC",
        "platformId": "BR1",
        "participants": participants,
        "participantIdentities": identities,
        "teams": [
            {
                "teamId": 100,
                "win": "Win",
                "bans": [{"championId": champion_id} for champion_id in [101, 102, 103, 104, 105]],
            },
            {
                "teamId": 200,
                "win": "Fail",
                "bans": [{"championId": champion_id} for champion_id in [201, 202, 203, 204, 205]],
            },
        ],
    }


def test_e451_quem_tem_zero_de_mmr_entra_na_media_com_zero() -> None:
    service = MatchSimulationService(_FakeMatchRepository(), _FakePlayerRepository())
    players = {
        "zero#br1": SimpleNamespace(custom_mmr=0),
        "mil#br1": SimpleNamespace(custom_mmr=1000),
        "novo#br1": SimpleNamespace(custom_mmr=None),
    }

    assert service._calculate_average_mmr(["Zero#BR1", "Mil#BR1"], players) == 500
    # sem MMR nenhum continua valendo o padrão da simulação
    assert service._calculate_average_mmr(["Novo#BR1"], players) == 1500
