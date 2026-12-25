from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.application.services.match_session_recovery_service import (
    MatchSessionRecoveryService,
)
from app.domain.entities.match import Match
from app.domain.entities.match_acceptance import MatchAcceptance
from app.domain.enums.match_status import MatchStatus


class FakeMatchRepository:
    def __init__(self, matches_by_status: dict[MatchStatus, list[Match]]) -> None:
        self.matches_by_status = matches_by_status
        self.calls: list[MatchStatus] = []

    async def get_by_status(self, status: MatchStatus):
        self.calls.append(status)
        return self.matches_by_status.get(status, [])


class FakeAcceptanceService:
    def __init__(self) -> None:
        self.default_timeout_seconds = 30
        self.calls: list[dict[str, object]] = []

    async def restore_session(self, **kwargs) -> str:
        self.calls.append(kwargs)
        return "restored"


class FakeDraftService:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    async def restore_draft(
        self, match_id: int, pick_ban_data: dict, *, full_time: bool = False
    ) -> str:
        self.calls.append(
            {
                "match_id": match_id,
                "pick_ban_data": pick_ban_data,
            }
        )
        return "restored"


class FakeExecuteResult:
    def __init__(self, acceptances: list[MatchAcceptance]) -> None:
        self._acceptances = acceptances

    def scalars(self) -> "FakeExecuteResult":
        return self

    def all(self) -> list[MatchAcceptance]:
        return self._acceptances


class FakeSession:
    def __init__(self, acceptances: list[MatchAcceptance]) -> None:
        self.acceptances = acceptances
        self.expire_calls = 0

    def expire_all(self) -> None:
        self.expire_calls += 1

    async def execute(self, _stmt):
        return FakeExecuteResult(self.acceptances)


def _build_match(match_id: int, status: MatchStatus, **kwargs) -> Match:
    match = Match(
        status=status.value,
        team1_players_json=["Blue1#BR1", "Blue2#BR1", "Blue3#BR1", "Blue4#BR1", "Blue5#BR1"],
        team2_players_json=["Red1#BR1", "Red2#BR1", "Red3#BR1", "Red4#BR1", "Red5#BR1"],
        **kwargs,
    )
    match.id = match_id
    return match


@pytest.mark.asyncio
async def test_match_session_recovery_restores_accepting_and_draft_matches() -> None:
    accepting_match = _build_match(
        91,
        MatchStatus.ACCEPTING,
        created_at=datetime(2026, 4, 2, 19, 0, tzinfo=timezone.utc),
        pick_ban_data={"createdAt": 1_775_000_100_000, "timeoutSeconds": 25},
    )
    draft_match = _build_match(
        92,
        MatchStatus.DRAFT,
        pick_ban_data={
            "phase": "draft",
            "status": "draft",
            "currentIndex": 4,
            "teams": {
                "blue": {"players": [{"summonerName": "Blue1#BR1", "assignedLane": "top"}]},
                "red": {"players": [{"summonerName": "Red1#BR1", "assignedLane": "top"}]},
            },
        },
    )
    acceptances = [
        MatchAcceptance(match_id=91, summoner_name="Blue1#BR1", accepted=True),
        MatchAcceptance(match_id=91, summoner_name="Red1#BR1", accepted=False),
    ]
    repository = FakeMatchRepository(
        {
            MatchStatus.ACCEPTING: [accepting_match],
            MatchStatus.DRAFT: [draft_match],
        }
    )
    session = FakeSession(acceptances)
    acceptance_service = FakeAcceptanceService()
    draft_service = FakeDraftService()
    service = MatchSessionRecoveryService(
        session=session,
        match_repository=repository,
        acceptance_service=acceptance_service,
        draft_service=draft_service,
    )

    restored_acceptances = await service.restore_accepting_matches()
    restored_drafts = await service.restore_draft_matches()

    assert repository.calls == [MatchStatus.ACCEPTING, MatchStatus.DRAFT]
    assert session.expire_calls == 2
    assert restored_acceptances == [
        {
            "match_id": 91,
            "outcome": "restored",
            "accepted_count": 1,
            "pending_count": 8,
        }
    ]
    assert acceptance_service.calls[0]["match_id"] == 91
    # o 25 gravado é o tempo da vez do draft; o aceite usa o configurado
    assert acceptance_service.calls[0]["timeout_seconds"] == 30
    assert acceptance_service.calls[0]["player_statuses"] == {
        "Blue1#BR1": True,
        "Red1#BR1": False,
    }
    assert restored_drafts == [
        {
            "match_id": 92,
            "outcome": "restored",
            "current_index": 4,
        }
    ]
    assert draft_service.calls == [
        {
            "match_id": 92,
            "pick_ban_data": draft_match.pick_ban_data,
        }
    ]
