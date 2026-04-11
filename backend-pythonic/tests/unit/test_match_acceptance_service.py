from __future__ import annotations

from types import SimpleNamespace

import pytest

import app.application.services.match_acceptance_service as acceptance_module
from app.application.services.match_acceptance_service import MatchAcceptanceService
from app.domain.enums.lane import Lane
from app.infrastructure.cache.state_manager import state_manager


@pytest.mark.asyncio
async def test_create_acceptance_uses_same_match_found_payload_for_all_channels(
    monkeypatch,
) -> None:
    service = MatchAcceptanceService(timeout_seconds=30, auto_accept_bots=False)
    player_names = ["Blue1#BR1", "Red1#BR1"]
    payload = {
        "matchId": 401,
        "teams": {
            "blue": {"players": [{"summonerName": "Blue1#BR1"}]},
            "red": {"players": [{"summonerName": "Red1#BR1"}]},
        },
        "team1": [{"summonerName": "Blue1#BR1"}],
        "team2": [{"summonerName": "Red1#BR1"}],
        "recipients": list(player_names),
        "players": list(player_names),
        "timeoutSeconds": 30,
    }
    published_events: list[tuple[str, dict]] = []
    notified_payloads: list[dict] = []
    timer_calls: list[tuple[int, int]] = []

    async def fake_build(
        *,
        match_id: int,
        player_names: list[str],
        timeout_seconds: int,
        player_session_ids: dict[str, str] | None = None,
    ):
        assert match_id == 401
        assert player_names == ["Blue1#BR1", "Red1#BR1"]
        assert timeout_seconds == 30
        assert player_session_ids is None
        return payload

    async def fake_notify(players: list[str], notification_payload: dict) -> None:
        assert players == player_names
        notified_payloads.append(notification_payload)

    async def fake_publish(event_name: str, event_payload: dict) -> int:
        published_events.append((event_name, event_payload))
        return 1

    monkeypatch.setattr(service, "_build_match_found_payload", fake_build)
    monkeypatch.setattr(service, "_notify_match_found", fake_notify)
    monkeypatch.setattr(acceptance_module.event_bus, "publish", fake_publish)
    monkeypatch.setattr(
        service,
        "_start_timer",
        lambda match_id, timeout_seconds: timer_calls.append((match_id, timeout_seconds)),
    )

    try:
        await service.create_acceptance(401, player_names, 30)

        assert ("match.found", payload) in published_events
        assert notified_payloads == [payload]
        assert timer_calls == [(401, 30)]
    finally:
        await state_manager.remove_acceptance(401)


def test_build_draft_teams_from_match_uses_persisted_assigned_lanes() -> None:
    service = MatchAcceptanceService(timeout_seconds=30, auto_accept_bots=False)
    match = SimpleNamespace(
        team1_players=["Blue1#BR1", "Blue2#BR1"],
        team2_players=["Red1#BR1", "Red2#BR1"],
        pick_ban_data={
            "teams": {
                "blue": {
                    "players": [
                        {"summonerName": "Blue1#BR1", "assignedLane": "top"},
                        {"summonerName": "Blue2#BR1", "assignedLane": "jungle"},
                    ]
                },
                "red": {
                    "players": [
                        {"summonerName": "Red1#BR1", "assignedLane": "mid"},
                        {"summonerName": "Red2#BR1", "assignedLane": "bot"},
                    ]
                },
            }
        },
    )

    blue_team, red_team = service._build_draft_teams_from_match(match)

    assert blue_team == {
        "Blue1#BR1": Lane.TOP,
        "Blue2#BR1": Lane.JUNGLE,
    }
    assert red_team == {
        "Red1#BR1": Lane.MID,
        "Red2#BR1": Lane.ADC,
    }
