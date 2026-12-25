from __future__ import annotations

from types import SimpleNamespace

import pytest

import app.application.services.draft_confirmation_service as confirmation_module
import app.application.services.draft_service as draft_module
from app.application.services.draft_confirmation_service import DraftConfirmationService
from app.application.services.draft_service import DraftService
from app.domain.enums.match_status import MatchStatus
from app.domain.exceptions import InvalidMatchStatusError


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
            get_pick_ban_data=lambda match_id, **_: _return_pick_ban_data(pick_ban_data),
        ),
    )

    pending_bots = await service.get_pending_bot_confirmations(55)

    assert pending_bots == ["Bot1", "Bot3"]


@pytest.mark.asyncio
async def test_confirm_rejects_confirmation_before_draft_is_complete(
    monkeypatch,
) -> None:
    service = DraftConfirmationService()
    pick_ban_data = {
        "status": "draft",
        "phase": "draft",
        "currentAction": 20,
        "actions": [
            {"status": "completed", "championId": 1},
            {"status": "pending", "championId": None},
        ],
    }

    monkeypatch.setattr(confirmation_module, "AsyncSessionLocal", _AsyncSessionContext)
    monkeypatch.setattr(
        confirmation_module,
        "DraftPersistenceService",
        lambda session: SimpleNamespace(
            get_pick_ban_data=lambda match_id, **_: _return_pick_ban_data(pick_ban_data),
        ),
    )

    with pytest.raises(InvalidMatchStatusError):
        await service.confirm(55, "Bot1", _internal=True)  # só o servidor confirma por bot


@pytest.mark.asyncio
async def test_transition_if_ready_starts_game_when_draft_and_confirmations_are_complete(
    monkeypatch,
) -> None:
    service = DraftConfirmationService()
    pick_ban_data = {
        "status": "draft_complete",
        "phase": "draft_complete",
        "currentAction": 20,
        "actions": [
            {"status": "completed", "championId": 11},
            {"status": "completed", "championId": 22},
        ],
        "confirmations": [f"Bot{i}" for i in range(1, 11)],
    }

    monkeypatch.setattr(confirmation_module, "AsyncSessionLocal", _AsyncSessionContext)
    monkeypatch.setattr(
        confirmation_module,
        "DraftPersistenceService",
        lambda session: SimpleNamespace(
            get_pick_ban_data=lambda match_id, **_: _return_pick_ban_data(pick_ban_data),
        ),
    )
    monkeypatch.setattr(
        service,
        "_get_match_by_id",
        lambda match_id: _return_value(SimpleNamespace(status=MatchStatus.DRAFT.value)),
    )
    monkeypatch.setattr(
        service,
        "_transition_to_in_progress",
        lambda match_id, payload: _return_value({"matchId": match_id, "status": "in_progress"}),
    )

    result = await service.transition_if_ready(55)

    assert result == {"matchId": 55, "status": "in_progress"}


@pytest.mark.asyncio
async def test_transition_to_in_progress_uses_single_session_for_status_and_pick_ban_update(
    monkeypatch,
) -> None:
    service = DraftConfirmationService(match_service=SimpleNamespace())
    shared_session = object()
    calls: list[tuple[str, object]] = []

    class _SharedSessionContext:
        async def __aenter__(self):
            return shared_session

        async def __aexit__(self, exc_type, exc, tb):
            return False

    class _PersistenceService:
        def __init__(self, session):
            assert session is shared_session

        async def get_pick_ban_data(self, match_id, *, for_update=False):
            return {
                "status": "draft_complete",
                "phase": "draft_complete",
                "confirmations": [f"Bot{i}" for i in range(1, 11)],
            }

        async def _update_pick_ban_data(self, match_id, pick_ban_data):
            calls.append(("pick_ban_update", shared_session))

    class _MatchService:
        async def get_by_id(self, match_id):
            if any(name == "start_game" for name, _ in calls):
                return SimpleNamespace(id=match_id, status=MatchStatus.IN_PROGRESS)
            return SimpleNamespace(id=match_id, status=MatchStatus.DRAFT)

        async def start_game(self, match_id):
            calls.append(("start_game", shared_session))
            return SimpleNamespace(id=match_id, status=MatchStatus.IN_PROGRESS)

    monkeypatch.setattr(confirmation_module, "AsyncSessionLocal", _SharedSessionContext)
    monkeypatch.setattr(
        confirmation_module,
        "DraftPersistenceService",
        _PersistenceService,
    )
    monkeypatch.setattr(
        confirmation_module,
        "DistributedLock",
        lambda *args, **kwargs: SimpleNamespace(acquire=lambda: _AsyncLockContext()),
    )
    monkeypatch.setattr(service, "_build_match_service", lambda session: _MatchService())
    monkeypatch.setattr(
        service,
        "_start_monitoring",
        lambda *args, **kwargs: _return_none(),
    )
    monkeypatch.setattr(
        service,
        "_build_game_data",
        lambda match, payload: _return_value({"matchId": match.id, "status": "in_progress"}),
    )
    monkeypatch.setattr(
        service,
        "_broadcast_confirmed",
        lambda *args, **kwargs: _return_none(),
    )

    result = await service._transition_to_in_progress(
        55,
        {
            "status": "draft_complete",
            "phase": "draft_complete",
            "confirmations": [f"Bot{i}" for i in range(1, 11)],
        },
    )

    assert result == {"matchId": 55, "status": "in_progress"}
    assert calls == [
        ("start_game", shared_session),
        ("pick_ban_update", shared_session),
    ]


@pytest.mark.asyncio
async def test_complete_draft_schedules_bot_confirmations(monkeypatch) -> None:
    service = DraftService()
    scheduled_matches: list[int] = []
    transitioned_matches: list[int] = []
    published_events: list[tuple[str, dict]] = []

    async def fake_get_draft_state(match_id: int):
        return SimpleNamespace(
            blue_picks={"Bot1": 1}, red_picks={"Bot2": 2}, version=1, current_action_index=20
        )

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
        confirmation_module,
        "DraftConfirmationService",
        lambda: SimpleNamespace(
            transition_if_ready=lambda match_id: _append_match(
                transitioned_matches,
                match_id,
            )
        ),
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
    assert transitioned_matches == [77]
    assert published_events == [
        (
            "draft.completed",
            {
                "match_id": 77,
                "matchId": 77,
                "blue_picks": {"Bot1": 1},
                "red_picks": {"Bot2": 2},
                "version": 1,
                "actionIndex": 20,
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


class _AsyncLockContext:
    async def __aenter__(self):
        return True

    async def __aexit__(self, exc_type, exc, tb):
        return False
