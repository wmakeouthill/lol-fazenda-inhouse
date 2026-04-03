from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.application.services.draft_service import DraftService
from app.domain.enums.draft_action_type import DraftPhase, TeamSide
from app.domain.enums.lane import Lane
from app.infrastructure.cache.state_manager import state_manager


def _player(name: str, lane: str, champion_id: int | None = None, champion_name: str | None = None) -> dict:
    return {
        "summonerName": name,
        "assignedLane": lane,
        "championId": champion_id,
        "championName": champion_name,
    }


@pytest.mark.asyncio
async def test_restore_draft_rehydrates_snapshot_without_resetting_timer(monkeypatch) -> None:
    service = DraftService(timer_seconds=45)
    activated_matches: list[int] = []
    action_started_ms = 1_775_000_000_000

    async def fake_activate(match_id: int) -> None:
        activated_matches.append(match_id)

    monkeypatch.setattr(service, "_activate_timer_task", fake_activate)

    try:
        outcome = await service.restore_draft(
            77,
            {
                "phase": "draft",
                "status": "draft",
                "currentIndex": 3,
                "timeoutSeconds": 45,
                "lastActionStartMs": action_started_ms,
                "teams": {
                    "blue": {
                        "players": [
                            _player("Blue1#BR1", "top", 266, "Aatrox"),
                            _player("Blue2#BR1", "jungle"),
                            _player("Blue3#BR1", "mid"),
                            _player("Blue4#BR1", "bot"),
                            _player("Blue5#BR1", "support"),
                        ],
                        "allBans": [11],
                    },
                    "red": {
                        "players": [
                            _player("Red1#BR1", "top", 103, "Ahri"),
                            _player("Red2#BR1", "jungle"),
                            _player("Red3#BR1", "mid"),
                            _player("Red4#BR1", "bot"),
                            _player("Red5#BR1", "support"),
                        ],
                        "allBans": [22],
                    },
                },
            },
        )

        restored_state = await state_manager.get_draft_state(77)

        assert outcome == "restored"
        assert activated_matches == [77]
        assert restored_state is not None
        assert restored_state.current_action_index == 3
        assert restored_state.phase == DraftPhase.BAN_PHASE_1
        assert restored_state.current_team == TeamSide.RED
        assert restored_state.blue_bans == [11]
        assert restored_state.red_bans == [22]
        assert restored_state.blue_picks["Blue1#BR1"] == 266
        assert restored_state.red_picks["Red1#BR1"] == 103
        assert restored_state.blue_team["Blue4#BR1"].lane == Lane.ADC
        assert restored_state.timer_started_at == datetime.fromtimestamp(
            action_started_ms / 1000,
            tz=timezone.utc,
        )
    finally:
        await state_manager.remove_draft(77)
