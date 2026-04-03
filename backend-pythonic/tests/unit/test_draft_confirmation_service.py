from __future__ import annotations

from types import SimpleNamespace

import pytest

import app.application.services.draft_confirmation_service as confirmation_module
import app.application.services.draft_service as draft_module
from app.application.services.draft_confirmation_service import DraftConfirmationService
from app.application.services.draft_service import DraftService


class _AsyncSessionContext:
    async def __aenter__(self):
        return object()

    async def __aexit__(self, exc_type, exc, tb):
        return False


@pytest.mark.asyncio
async def test_get_pending_bot_confirmations_returns_only_unconfirmed_bots(
    monkeypatch,
) -> None:
    service = DraftConfirmationService()
    pick_ban_data = {
        "teams": {
            "blue": {
                "players": [
                    {"summonerName": "Bot1"},
                    {"summonerName": "Humano#BR1"},
                ]
            },
            "red": {
                "players": [
                    {"summonerName": "Bot2"},
                    {"summonerName": "Bot3"},
                ]
            },
        },
        "confirmations": ["Bot2"],
    }

    monkeypatch.setattr(confirmation_module, "AsyncSessionLocal", _AsyncSessionContext)
    monkeypatch.setattr(
        confirmation_module,
        "DraftPersistenceService",
        lambda session: SimpleNamespace(
            get_pick_ban_data=lambda match_id: _return_pick_ban_data(pick_ban_data),
        ),
    )

    pending_bots = await service.get_pending_bot_confirmations(55)

    assert pending_bots == ["Bot1", "Bot3"]


@pytest.mark.asyncio
async def test_complete_draft_schedules_bot_confirmations(monkeypatch) -> None:
    service = DraftService()
    scheduled_matches: list[int] = []
    published_events: list[tuple[str, dict]] = []

    async def fake_get_draft_state(match_id: int):
        return SimpleNamespace(blue_picks={"Bot1": 1}, red_picks={"Bot2": 2})

    async def fake_publish(event_name: str, payload: dict) -> None:
        published_events.append((event_name, payload))

    monkeypatch.setattr(
        confirmation_module,
        "AsyncSessionLocal",
        _AsyncSessionContext,
    )
    monkeypatch.setattr(
        service,
        "_cancel_bot_action",
        lambda match_id: _return_none(),
    )
    monkeypatch.setattr(
        service,
        "_cancel_bot_confirmation",
        lambda match_id: _return_none(),
    )
    monkeypatch.setattr(
        service,
        "_get_event_recipients",
        lambda match_id: _return_value(["Bot1", "Bot2"]),
    )
    monkeypatch.setattr(
        service,
        "_schedule_bot_confirmation",
        lambda match_id: _append_match(scheduled_matches, match_id),
    )
    monkeypatch.setattr(
        draft_module,
        "state_manager",
        SimpleNamespace(get_draft_state=fake_get_draft_state),
    )
    monkeypatch.setattr(
        draft_module,
        "event_bus",
        SimpleNamespace(publish=fake_publish),
    )

    await service._complete_draft(77)

    assert scheduled_matches == [77]
    assert published_events == [
        (
            "draft.completed",
            {
                "match_id": 77,
                "matchId": 77,
                "blue_picks": {"Bot1": 1},
                "red_picks": {"Bot2": 2},
                "recipients": ["Bot1", "Bot2"],
            },
        )
    ]


async def _return_pick_ban_data(pick_ban_data: dict) -> dict:
    return pick_ban_data


async def _return_none() -> None:
    return None


async def _return_value(value):
    return value


async def _append_match(scheduled_matches: list[int], match_id: int) -> None:
    scheduled_matches.append(match_id)
