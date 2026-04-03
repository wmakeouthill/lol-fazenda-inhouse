from __future__ import annotations

from copy import deepcopy

import pytest

from app.application.services.draft_persistence_service import (
    DRAFT_TIMEOUT_SECONDS,
    DraftPersistenceService,
)


def _team_names(prefix: str) -> list[str]:
    return [f"{prefix}{index}#BR1" for index in range(1, 6)]


@pytest.mark.asyncio
async def test_create_initial_pick_ban_data_uses_backend_timeout(
    monkeypatch,
) -> None:
    service = DraftPersistenceService(session=None)  # type: ignore[arg-type]
    persisted_payloads: list[dict] = []

    async def fake_update(match_id: int, pick_ban_data: dict) -> None:
        persisted_payloads.append({"matchId": match_id, **deepcopy(pick_ban_data)})

    monkeypatch.setattr(service, "_update_pick_ban_data", fake_update)

    payload = await service.create_initial_pick_ban_data(
        match_id=301,
        team1_summoners=_team_names("Blue"),
        team2_summoners=_team_names("Red"),
    )

    assert payload["timeRemaining"] == DRAFT_TIMEOUT_SECONDS
    assert payload["timeoutSeconds"] == DRAFT_TIMEOUT_SECONDS
    assert persisted_payloads[0]["timeRemaining"] == DRAFT_TIMEOUT_SECONDS


@pytest.mark.asyncio
async def test_update_draft_action_resets_timer_to_backend_timeout(
    monkeypatch,
) -> None:
    service = DraftPersistenceService(session=None)  # type: ignore[arg-type]
    async def fake_initial_update(_match_id: int, _pick_ban_data: dict) -> None:
        return None

    monkeypatch.setattr(service, "_update_pick_ban_data", fake_initial_update)
    initial_payload = await service.create_initial_pick_ban_data(
        match_id=302,
        team1_summoners=_team_names("Blue"),
        team2_summoners=_team_names("Red"),
    )
    persisted_payloads: list[dict] = []

    async def fake_get_pick_ban_data(_match_id: int) -> dict:
        return deepcopy(initial_payload)

    async def fake_update(match_id: int, pick_ban_data: dict) -> None:
        persisted_payloads.append({"matchId": match_id, **deepcopy(pick_ban_data)})

    monkeypatch.setattr(service, "get_pick_ban_data", fake_get_pick_ban_data)
    monkeypatch.setattr(service, "_update_pick_ban_data", fake_update)

    payload = await service.update_draft_action(
        match_id=302,
        action_index=0,
        champion_id=266,
        champion_name="Aatrox",
        by_player="Blue1#BR1",
    )

    assert payload["timeRemaining"] == DRAFT_TIMEOUT_SECONDS
    assert payload["timeoutSeconds"] == DRAFT_TIMEOUT_SECONDS
    assert persisted_payloads[-1]["timeRemaining"] == DRAFT_TIMEOUT_SECONDS
