from __future__ import annotations

import pytest

import app.application.services.draft_service as draft_module
import app.application.services.game_monitoring_service as monitoring_module
from app.application.services.match_service import MatchService
from app.domain.entities.match import Match
from app.domain.enums.player_state import PlayerState


class FakeMatchRepository:
    def __init__(self, match: Match) -> None:
        self.match = match
        self.updated_matches: list[Match] = []

    async def get_by_id(self, match_id: int) -> Match | None:
        return self.match if self.match.id == match_id else None

    async def update(self, entity: Match) -> Match:
        self.match = entity
        self.updated_matches.append(entity)
        return entity

    async def get_by_id_for_update(self, match_id: int) -> Match | None:
        return await self.get_by_id(match_id)

    async def commit(self) -> None:
        pass


class FakePlayerRepository:
    def __init__(self) -> None:
        self.bulk_state_calls: list[tuple[list[str], PlayerState]] = []

    async def bulk_update_state(
        self,
        summoner_names: list[str],
        new_state: PlayerState,
    ) -> int:
        self.bulk_state_calls.append((summoner_names, new_state))
        return len(summoner_names)


class FakeDraftService:
    def __init__(self) -> None:
        self.cancel_calls: list[tuple[int, str, bool]] = []

    async def cancel_draft(
        self,
        match_id: int,
        reason: str = "cancelled",
        *,
        broadcast: bool = True,
    ) -> bool:
        self.cancel_calls.append((match_id, reason, broadcast))
        return True


class FakeMonitoringService:
    def __init__(self) -> None:
        self.stop_calls: list[int] = []

    async def stop_monitoring(self, match_id: int) -> bool:
        self.stop_calls.append(match_id)
        return True


def _build_match(status: str) -> Match:
    match = Match(
        status=status,
        team1_players_json=[f"Player{i}#BR1" for i in range(1, 6)],
        team2_players_json=[f"Player{i}#BR1" for i in range(6, 11)],
        average_mmr_team1=1000,
        average_mmr_team2=1000,
        game_mode="CLASSIC",
        detected_by_lcu=False,
        pick_ban_data={
            "status": status,
            "phase": status,
            "teams": {
                "blue": {
                    "players": [
                        {"summonerName": f"Player{i}#BR1"} for i in range(1, 6)
                    ]
                },
                "red": {
                    "players": [
                        {"summonerName": f"Player{i}#BR1"} for i in range(6, 11)
                    ]
                },
            },
        },
    )
    match.id = 55
    return match


@pytest.mark.asyncio
async def test_cancel_draft_cleans_runtime_and_publishes_draft_cancelled(
    monkeypatch,
) -> None:
    match = _build_match("draft")
    match_repo = FakeMatchRepository(match)
    player_repo = FakePlayerRepository()
    draft_service = FakeDraftService()
    monitoring_service = FakeMonitoringService()
    published_events: list[tuple[str, dict]] = []

    async def fake_publish(event_type: str, payload: dict) -> None:
        published_events.append((event_type, payload))

    monkeypatch.setattr(
        "app.application.services.match_service.event_bus.publish",
        fake_publish,
    )
    monkeypatch.setattr(draft_module, "get_draft_service", lambda: draft_service)
    monkeypatch.setattr(
        monitoring_module,
        "get_game_monitoring_service",
        lambda: monitoring_service,
    )

    service = MatchService(match_repo, player_repo)
    response = await service.cancel(55, "cancelled_draft")

    assert response.status.value == "cancelled"
    assert match.status == "cancelled"
    assert draft_service.cancel_calls == [(55, "cancelled_draft", False)]
    assert monitoring_service.stop_calls == []
    assert player_repo.bulk_state_calls == [(match.all_players, PlayerState.IDLE)]
    assert published_events[0][0] == "draft.cancelled"
    assert published_events[0][1]["players"] == match.all_players
    assert published_events[0][1]["recipients"] == match.all_players
    assert published_events[0][1]["team1"] == match.pick_ban_data["teams"]["blue"]["players"]
    assert published_events[0][1]["team2"] == match.pick_ban_data["teams"]["red"]["players"]
    assert match.pick_ban_data["status"] == "cancelled"
    assert match.pick_ban_data["phase"] == "cancelled"


@pytest.mark.asyncio
async def test_cancel_in_progress_stops_monitoring_and_publishes_game_cancelled(
    monkeypatch,
) -> None:
    match = _build_match("in_progress")
    match_repo = FakeMatchRepository(match)
    player_repo = FakePlayerRepository()
    draft_service = FakeDraftService()
    monitoring_service = FakeMonitoringService()
    published_events: list[tuple[str, dict]] = []

    async def fake_publish(event_type: str, payload: dict) -> None:
        published_events.append((event_type, payload))

    monkeypatch.setattr(
        "app.application.services.match_service.event_bus.publish",
        fake_publish,
    )
    monkeypatch.setattr(draft_module, "get_draft_service", lambda: draft_service)
    monkeypatch.setattr(
        monitoring_module,
        "get_game_monitoring_service",
        lambda: monitoring_service,
    )

    service = MatchService(match_repo, player_repo)
    response = await service.cancel(55, "cancelled_in_progress", by_admin=True)

    assert response.status.value == "cancelled"
    assert match.status == "cancelled"
    assert draft_service.cancel_calls == []
    assert monitoring_service.stop_calls == [55]
    assert player_repo.bulk_state_calls == [(match.all_players, PlayerState.IDLE)]
    assert published_events[0][0] == "game.cancelled"
    assert published_events[0][1]["players"] == match.all_players
    assert published_events[0][1]["recipients"] == match.all_players


@pytest.mark.asyncio
async def test_get_by_id_preserves_lcu_match_data() -> None:
    match = _build_match("in_progress")
    match.detected_by_lcu = True
    match.riot_game_id = "98765"
    match.lcu_match_data = {
        "gameId": 98765,
        "platformId": "BR1",
    }
    service = MatchService(FakeMatchRepository(match), FakePlayerRepository())

    response = await service.get_by_id(55)

    assert response.lcu_match_data == match.lcu_match_data
