from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest

from app.application.services.game_monitoring_service import (
    GameMonitoringService,
    GamePhase,
    GameState,
)
from app.domain.enums.team_side import TeamSide


def _build_active_state(match_id: int, lcu_game_id: int) -> GameState:
    return GameState(
        match_id=match_id,
        lcu_game_id=lcu_game_id,
        phase=GamePhase.IN_PROGRESS,
        started_at=datetime.now(timezone.utc),
        is_monitoring=True,
    )


@pytest.mark.asyncio
async def test_check_game_status_accepts_match_history_payload() -> None:
    service = GameMonitoringService()
    service._active_games[55] = _build_active_state(match_id=55, lcu_game_id=9001)

    async def fake_fetcher(game_id: int) -> dict:
        assert game_id == 9001
        return {
            "gameId": 9001,
            "gameDuration": 2134,
            "teams": [
                {"teamId": 100, "win": "Win", "kills": 24},
                {"teamId": 200, "win": "Fail", "kills": 19},
            ],
        }

    service.set_lcu_fetcher(fake_fetcher)

    status = await service.check_game_status(55)

    assert status["completed"] is True
    assert status["winner_team"] == "blue"
    assert status["duration"] == 2134
    assert status["game_data"]["gameId"] == 9001


@pytest.mark.asyncio
async def test_process_lcu_data_detects_completed_payload_from_participants() -> None:
    service = GameMonitoringService()
    service._active_games[77] = _build_active_state(match_id=77, lcu_game_id=1337)
    service.finalize_game = AsyncMock()

    await service._process_lcu_data(
        77,
        {
            "gameId": 1337,
            "gameLength": "1980",
            "teams": [
                {"teamId": 100, "win": "Fail"},
                {"teamId": 200, "win": "Win"},
            ],
            "participants": [
                {"teamId": 100, "stats": {"kills": 6}},
                {"teamId": 100, "stats": {"kills": 8}},
                {"teamId": 200, "stats": {"kills": 11, "win": True}},
                {"teamId": 200, "stats": {"kills": 10}},
            ],
        },
    )

    service.finalize_game.assert_awaited_once_with(
        77,
        TeamSide.RED,
        {
            "blue_kills": 14,
            "red_kills": 21,
        },
        publish_event=True,
    )


@pytest.mark.asyncio
async def test_process_lcu_data_uses_match_completer_when_configured() -> None:
    service = GameMonitoringService()
    service._active_games[88] = _build_active_state(match_id=88, lcu_game_id=4242)
    service.finalize_game = AsyncMock()
    completer = AsyncMock()
    service.set_match_completer(completer)

    payload = {
        "gameId": 4242,
        "gameDuration": 1660,
        "teams": [
            {"teamId": 100, "win": "Win", "kills": 17},
            {"teamId": 200, "win": "Fail", "kills": 12},
        ],
    }

    await service._process_lcu_data(88, payload)

    completer.assert_awaited_once()
    assert completer.await_args.args[0] == 88
    assert completer.await_args.args[1] == TeamSide.BLUE
    assert completer.await_args.args[2] == payload
    service.finalize_game.assert_not_awaited()
