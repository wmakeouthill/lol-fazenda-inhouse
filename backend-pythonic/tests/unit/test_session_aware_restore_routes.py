from __future__ import annotations

import sys
from types import SimpleNamespace
import types

import pytest

from app.domain.enums import MatchStatus
from app.domain.schemas.match_schema import MatchResponse

fake_gateway_pb2 = types.ModuleType("gateway_pb2")
fake_gateway_pb2.GatewayEvent = lambda **kwargs: kwargs
sys.modules.setdefault(
    "app.interfaces.grpc.generated.lol_fazenda.gateway.v1.gateway_pb2",
    fake_gateway_pb2,
)

from app.interfaces.api.v1.queue_router import (
    get_my_active_match,
    get_queue_status,
)
from app.interfaces.api.v1.sync_router import get_sync_status


@pytest.fixture(autouse=True)
def _sem_banco_na_retomada(monkeypatch) -> None:
    # a troca de sessão (RF7) é testada com banco em tests/integration
    async def aceitar(_summoner_name: str, _session_id: str) -> bool:
        return True

    # o pacote exporta o APIRouter com o mesmo nome do módulo
    modulo = sys.modules[get_my_active_match.__module__]
    monkeypatch.setattr(modulo, "take_over_session", aceitar)


class _FakeMatchService:
    def __init__(self, match: MatchResponse | None):
        self._match = match

    async def get_current_match(self, summoner_name: str) -> MatchResponse | None:
        return self._match


class _FakeScalarResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


class _FakeSession:
    def __init__(self, value):
        self._value = value

    async def execute(self, _statement):
        return _FakeScalarResult(self._value)


class _FakeQueueService:
    def __init__(self, players):
        self._players = players

    async def get_queue_state(self):
        return SimpleNamespace(
            players=self._players,
            total_players=len(self._players),
            average_wait_time_seconds=0,
        )


def _build_match(custom_session_id: str) -> MatchResponse:
    return MatchResponse(
        id=77,
        status=MatchStatus.ACCEPTING,
        team1_players=["Player#BR1"],
        team2_players=["Other#BR1"],
        participants_data=[
            {
                "summonerName": "Player#BR1",
                "customSessionId": custom_session_id,
            },
            {
                "summonerName": "Other#BR1",
                "customSessionId": "session-other",
            },
        ],
        pick_ban_data={
            "teams": {
                "blue": {
                    "players": [
                        {
                            "summonerName": "Player#BR1",
                            "customSessionId": custom_session_id,
                        }
                    ]
                },
                "red": {
                    "players": [
                        {
                            "summonerName": "Other#BR1",
                            "customSessionId": "session-other",
                        }
                    ]
                },
            }
        },
    )


@pytest.mark.asyncio
async def test_my_active_match_returns_none_without_custom_session_id() -> None:
    match = _build_match("session-right")

    result = await get_my_active_match(
        summoner_name="Player#BR1",
        x_summoner_name=None,
        x_custom_session_id=None,
        match_service=_FakeMatchService(match),
    )

    assert result is None


@pytest.mark.asyncio
async def test_my_active_match_returns_none_for_other_session() -> None:
    match = _build_match("session-right")

    result = await get_my_active_match(
        summoner_name="Player#BR1",
        x_summoner_name=None,
        x_custom_session_id="session-wrong",
        match_service=_FakeMatchService(match),
    )

    assert result is None


@pytest.mark.asyncio
async def test_my_active_match_restores_only_matching_session() -> None:
    match = _build_match("session-right")

    result = await get_my_active_match(
        summoner_name="Player#BR1",
        x_summoner_name=None,
        x_custom_session_id="session-right",
        match_service=_FakeMatchService(match),
    )

    assert result is not None
    assert result["matchId"] == 77
    assert result["status"] == "accepting"


@pytest.mark.asyncio
async def test_sync_status_ignores_active_match_from_other_session() -> None:
    match = _build_match("session-right")

    result = await get_sync_status(
        summonerName="Player#BR1",
        x_custom_session_id="session-wrong",
        session=_FakeSession(None),
        match_service=_FakeMatchService(match),
    )

    assert result == {"status": "none"}


@pytest.mark.asyncio
async def test_sync_status_reports_queue_only_for_matching_session() -> None:
    queue_player = SimpleNamespace(custom_session_id="session-right")

    mismatch = await get_sync_status(
        summonerName="Player#BR1",
        x_custom_session_id="session-wrong",
        session=_FakeSession(None),
        match_service=_FakeMatchService(None),
    )
    matched = await get_sync_status(
        summonerName="Player#BR1",
        x_custom_session_id="session-right",
        session=_FakeSession(queue_player),
        match_service=_FakeMatchService(None),
    )

    assert mismatch == {"status": "none"}
    assert matched == {"status": "in_queue"}


@pytest.mark.asyncio
async def test_queue_status_marks_current_player_by_custom_session_id() -> None:
    queue_player = SimpleNamespace(
        summoner_name="Player#BR1",
        wait_time_seconds=12,
        primary_lane=SimpleNamespace(value="top"),
        secondary_lane=SimpleNamespace(value="mid"),
        custom_session_id="session-right",
    )

    response = await get_queue_status(
        _x_summoner_name="Player#BR1",
        x_custom_session_id="session-wrong",
        service=_FakeQueueService([queue_player]),
    )
    matching_response = await get_queue_status(
        _x_summoner_name="Player#BR1",
        x_custom_session_id="session-right",
        service=_FakeQueueService([queue_player]),
    )

    assert response.is_current_player_in_queue is False
    assert response.players_in_queue_list[0].is_current_player is False
    assert matching_response.is_current_player_in_queue is True
    assert matching_response.players_in_queue_list[0].is_current_player is True
