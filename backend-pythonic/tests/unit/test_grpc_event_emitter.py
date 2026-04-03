from __future__ import annotations

import sys
import types

import pytest

from app.infrastructure.cache.state_manager import state_manager

fake_gateway_pb2 = types.ModuleType("gateway_pb2")
fake_gateway_pb2.GatewayEvent = lambda **kwargs: kwargs
sys.modules.setdefault(
    "app.interfaces.grpc.generated.lol_fazenda.gateway.v1.gateway_pb2",
    fake_gateway_pb2,
)

from app.interfaces.grpc.event_emitter import GrpcEventEmitter


@pytest.mark.asyncio
async def test_acceptance_timer_event_is_enriched_with_recipients() -> None:
    emitter = GrpcEventEmitter()
    await state_manager.create_acceptance(
        match_id=901,
        player_names=["Blue1#BR1", "Red1#BR1"],
        timeout_seconds=30,
    )

    try:
        event_type, payload = await emitter._normalize_event(
            "match.acceptance_timer",
            {"match_id": 901, "seconds": 12},
        )

        assert event_type == "match.acceptance_timer"
        assert payload["matchId"] == 901
        assert payload["secondsRemaining"] == 12
        assert payload["timeRemaining"] == 12
        assert payload["recipients"] == ["Blue1#BR1", "Red1#BR1"]
        assert payload["players"] == ["Blue1#BR1", "Red1#BR1"]
    finally:
        await state_manager.remove_acceptance(901)


@pytest.mark.asyncio
async def test_all_accepted_event_is_enriched_from_acceptance_state() -> None:
    emitter = GrpcEventEmitter()
    await state_manager.create_acceptance(
        match_id=902,
        player_names=["Blue1#BR1", "Red1#BR1"],
        timeout_seconds=30,
    )
    await state_manager.accept_match(902, "Blue1#BR1")
    await state_manager.accept_match(902, "Red1#BR1")

    try:
        event_type, payload = await emitter._normalize_event(
            "match.all_accepted",
            {"match_id": 902},
        )

        assert event_type == "match.all_accepted"
        assert payload["matchId"] == 902
        assert payload["allAccepted"] is True
        assert payload["acceptedPlayers"] == ["Blue1#BR1", "Red1#BR1"]
        assert payload["recipients"] == ["Blue1#BR1", "Red1#BR1"]
    finally:
        await state_manager.remove_acceptance(902)
