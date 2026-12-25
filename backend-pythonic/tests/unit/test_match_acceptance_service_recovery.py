from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import app.application.services.match_acceptance_service as acceptance_module
from app.application.services.match_acceptance_service import MatchAcceptanceService
from app.infrastructure.cache.state_manager import state_manager


def _no_banco(monkeypatch, service: MatchAcceptanceService, respostas: dict) -> None:
    """O que a releitura sob a trava da formação acharia gravado (E167)."""

    async def ler(_match_id):
        return respostas, {}

    monkeypatch.setattr(service, "_read_accepting", ler)


@pytest.mark.asyncio
async def test_restore_session_restores_pending_acceptance_with_remaining_timer(
    monkeypatch,
) -> None:
    service = MatchAcceptanceService(timeout_seconds=30, auto_accept_bots=False)
    fixed_now = datetime.now(timezone.utc)
    started_at = fixed_now - timedelta(seconds=8)
    timer_calls: list[tuple[int, int]] = []

    monkeypatch.setattr(acceptance_module, "_utcnow", lambda: fixed_now)
    monkeypatch.setattr(
        service,
        "_start_timer",
        lambda match_id, timeout_seconds: timer_calls.append((match_id, timeout_seconds)),
    )
    _no_banco(monkeypatch, service, {"Blue1#BR1": True})

    try:
        outcome = await service.restore_session(
            match_id=501,
            player_names=["Blue1#BR1", "Red1#BR1"],
            started_at=started_at,
            timeout_seconds=30,
        )

        restored_state = await state_manager.get_acceptance_state(501)

        assert outcome == "restored"
        assert restored_state is not None
        assert restored_state.players == {
            "Blue1#BR1": True,
            "Red1#BR1": None,
        }
        assert timer_calls == [(501, 22)] or timer_calls == [(501, 21)]
    finally:
        await state_manager.remove_acceptance(501)


@pytest.mark.asyncio
async def test_restore_session_reconciles_completed_acceptance(monkeypatch) -> None:
    service = MatchAcceptanceService(timeout_seconds=30, auto_accept_bots=False)
    completion_calls: list[dict[str, object]] = []

    async def fake_complete(
        match_id: int,
        success: bool,
        declined_by=None,
        timed_out: bool = False,
        not_accepted=None,
    ) -> None:
        completion_calls.append(
            {
                "match_id": match_id,
                "success": success,
                "declined_by": declined_by,
                "timed_out": timed_out,
                "not_accepted": not_accepted,
            }
        )

    monkeypatch.setattr(service, "_complete_acceptance", fake_complete)
    _no_banco(monkeypatch, service, {"Blue1#BR1": True, "Red1#BR1": True})

    try:
        outcome = await service.restore_session(
            match_id=502,
            player_names=["Blue1#BR1", "Red1#BR1"],
            started_at=datetime(2026, 4, 2, 23, 10, tzinfo=timezone.utc),
        )

        assert outcome == "completed"
        assert completion_calls == [
            {
                "match_id": 502,
                "success": True,
                "declined_by": None,
                "timed_out": False,
                "not_accepted": None,
            }
        ]
    finally:
        await state_manager.remove_acceptance(502)
