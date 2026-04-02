from __future__ import annotations

import pytest

from app.application.services.draft_service import DraftService, DraftStateResponse
from app.domain.enums.draft_action_type import DraftActionType, DraftPhase, TeamSide


@pytest.mark.asyncio
async def test_build_draft_event_payload_flattens_state_for_frontend(monkeypatch) -> None:
    service = DraftService()
    state = DraftStateResponse(
        match_id=15,
        phase=DraftPhase.BAN_PHASE_1,
        current_team=TeamSide.BLUE,
        current_action_index=3,
        current_action_type=DraftActionType.BAN,
        timer_seconds=27,
        blue_bans=[11],
        red_bans=[22],
        blue_picks=[],
        red_picks=[],
        unavailable_champions=[11, 22],
        is_complete=False,
        current_pick_order=["Blue1#BR1"],
    )

    async def fake_snapshot(match_id: int):
        return {
            "teams": {
                "blue": {"players": [{"summonerName": "Blue1#BR1"}]},
                "red": {"players": [{"summonerName": "Red1#BR1"}]},
            },
            "currentPlayer": "Blue1#BR1",
            "currentPhase": "ban1",
            "status": "draft",
        }

    monkeypatch.setattr(service, "_get_pick_ban_data_snapshot", fake_snapshot)

    payload = await service._build_draft_event_payload(15, state)

    assert payload["matchId"] == 15
    assert payload["id"] == 15
    assert payload["currentAction"] == 3
    assert payload["currentIndex"] == 3
    assert payload["currentActionType"] == "ban"
    assert payload["currentTeam"] == "blue"
    assert payload["timeRemaining"] == 27
    assert payload["team1"][0]["summonerName"] == "Blue1#BR1"
    assert payload["team2"][0]["summonerName"] == "Red1#BR1"
    assert payload["state"]["currentAction"] == 3
