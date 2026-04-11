from __future__ import annotations

import asyncio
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
        player_session_ids={
            "Blue1#BR1": "session-blue1",
            "Red1#BR1": "session-red1",
        },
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
        assert payload["customSessionIds"] == ["session-blue1", "session-red1"]
    finally:
        await state_manager.remove_acceptance(901)


@pytest.mark.asyncio
async def test_all_accepted_event_is_enriched_from_acceptance_state() -> None:
    emitter = GrpcEventEmitter()
    await state_manager.create_acceptance(
        match_id=902,
        player_names=["Blue1#BR1", "Red1#BR1"],
        timeout_seconds=30,
        player_session_ids={
            "Blue1#BR1": "session-blue1",
            "Red1#BR1": "session-red1",
        },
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
        assert payload["customSessionIds"] == ["session-blue1", "session-red1"]
    finally:
        await state_manager.remove_acceptance(902)


@pytest.mark.asyncio
async def test_register_listener_replays_only_latest_pending_critical_event() -> None:
    emitter = GrpcEventEmitter()
    queue: asyncio.Queue = asyncio.Queue()

    await emitter.emit(
        "match.found",
        {
            "matchId": 903,
            "players": ["Blue1#BR1"],
            "recipients": ["Blue1#BR1"],
            "customSessionIds": ["session-blue1"],
            "team1": [{"summonerName": "Blue1#BR1"}],
            "team2": [],
            "teams": {},
        },
    )
    await emitter.emit(
        "draft.draft_started",
        {
            "matchId": 903,
            "players": ["Blue1#BR1"],
            "recipients": ["Blue1#BR1"],
            "customSessionIds": ["session-blue1"],
        },
    )

    await emitter.register_listener("Blue1#BR1", queue, "session-blue1")

    replayed_event = await asyncio.wait_for(queue.get(), timeout=0.2)
    assert replayed_event["event_type"] == "draft.draft_started"
    assert '"matchId": 903' in replayed_event["payload_json"]

    with pytest.raises(asyncio.QueueEmpty):
        queue.get_nowait()


@pytest.mark.asyncio
async def test_acknowledge_critical_event_removes_pending_replay() -> None:
    emitter = GrpcEventEmitter()
    queue: asyncio.Queue = asyncio.Queue()

    await emitter.emit(
        "game.started",
        {
            "matchId": 904,
            "players": ["Blue1#BR1"],
            "recipients": ["Blue1#BR1"],
            "customSessionIds": ["session-blue1"],
        },
    )

    acknowledged = await emitter.acknowledge_critical_event(
        "session-blue1",
        "game.started",
        904,
    )

    assert acknowledged is True

    await emitter.register_listener("Blue1#BR1", queue, "session-blue1")

    with pytest.raises(asyncio.QueueEmpty):
        queue.get_nowait()


@pytest.mark.asyncio
async def test_event_with_only_summoner_recipients_is_not_routed() -> None:
    emitter = GrpcEventEmitter()
    queue: asyncio.Queue = asyncio.Queue()

    await emitter.register_listener("Blue1#BR1", queue, "session-blue1")
    await emitter.emit(
        "queue.player_joined",
        {
            "summonerName": "Blue1#BR1",
            "recipients": ["Blue1#BR1"],
        },
    )

    with pytest.raises(asyncio.QueueEmpty):
        queue.get_nowait()


@pytest.mark.asyncio
async def test_event_targets_custom_session_id_not_summoner_fallback() -> None:
    emitter = GrpcEventEmitter()
    target_queue: asyncio.Queue = asyncio.Queue()
    other_queue: asyncio.Queue = asyncio.Queue()

    await emitter.register_listener("Blue1#BR1", target_queue, "session-target")
    await emitter.register_listener("Blue1#BR1", other_queue, "session-other")

    await emitter.emit(
        "queue.player_joined",
        {
            "summonerName": "Blue1#BR1",
            "recipients": ["Blue1#BR1"],
            "targetCustomSessionId": "session-target",
        },
    )

    delivered_event = await asyncio.wait_for(target_queue.get(), timeout=0.2)
    assert delivered_event["event_type"] == "queue.player_joined"

    with pytest.raises(asyncio.QueueEmpty):
        other_queue.get_nowait()
