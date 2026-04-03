from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.application.services.match_monitoring_recovery_service import (
    MatchMonitoringRecoveryService,
)
from app.domain.entities.match import Match
from app.domain.enums.match_status import MatchStatus


class FakeMatchRepository:
    def __init__(self, matches: list[Match]) -> None:
        self.matches = matches
        self.requested_status: MatchStatus | None = None

    async def get_by_status(self, status: MatchStatus):
        self.requested_status = status
        return self.matches


class FakeMonitoringService:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def start_monitoring(self, match_id: int, lcu_game_id=None, started_at=None):
        self.calls.append(
            {
                "match_id": match_id,
                "lcu_game_id": lcu_game_id,
                "started_at": started_at,
            }
        )


def _build_match(match_id: int, **kwargs) -> Match:
    match = Match(
        status=MatchStatus.IN_PROGRESS.value,
        team1_players_json=["A", "B", "C", "D", "E"],
        team2_players_json=["F", "G", "H", "I", "J"],
        **kwargs,
    )
    match.id = match_id
    return match


@pytest.mark.asyncio
async def test_restore_in_progress_matches_uses_persisted_ids_and_timestamps() -> None:
    created_at = datetime(2026, 4, 2, 20, 0, tzinfo=timezone.utc)
    game_creation = 1_744_000_000_000
    match = _build_match(
        99,
        riot_game_id="777777",
        created_at=created_at,
        pick_ban_data={"gameCreation": game_creation},
    )
    repository = FakeMatchRepository([match])
    monitoring_service = FakeMonitoringService()
    service = MatchMonitoringRecoveryService(repository, monitoring_service)

    restored = await service.restore_in_progress_matches()

    assert repository.requested_status == MatchStatus.IN_PROGRESS
    assert len(restored) == 1
    assert restored[0]["match_id"] == 99
    assert restored[0]["lcu_game_id"] == 777777
    assert monitoring_service.calls[0]["match_id"] == 99
    assert monitoring_service.calls[0]["lcu_game_id"] == 777777
    assert monitoring_service.calls[0]["started_at"] == datetime.fromtimestamp(
        game_creation / 1000,
        tz=timezone.utc,
    )


@pytest.mark.asyncio
async def test_restore_in_progress_matches_falls_back_to_match_created_at() -> None:
    created_at = datetime(2026, 4, 2, 21, 30, tzinfo=timezone.utc)
    match = _build_match(
        101,
        pick_ban_data={"status": "in_game"},
        created_at=created_at,
    )
    repository = FakeMatchRepository([match])
    monitoring_service = FakeMonitoringService()
    service = MatchMonitoringRecoveryService(repository, monitoring_service)

    restored = await service.restore_in_progress_matches()

    assert len(restored) == 1
    assert restored[0]["lcu_game_id"] is None
    assert monitoring_service.calls[0]["started_at"] == created_at
