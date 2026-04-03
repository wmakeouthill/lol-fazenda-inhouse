from __future__ import annotations

import pytest

from app.interfaces.websocket.connection_manager import WebSocketMessageType
from app.interfaces.websocket import event_bridge


@pytest.mark.asyncio
async def test_handle_match_vote_update_broadcasts_expected_payload(monkeypatch) -> None:
    sent_messages: list[tuple[int, object]] = []

    async def fake_send(match_id: int, message) -> None:
        sent_messages.append((match_id, message))

    monkeypatch.setattr(event_bridge, "_send_to_match_players", fake_send)

    await event_bridge._handle_match_vote_update(
        {
            "matchId": 44,
            "voteCounts": {"123": 2},
            "voteCount": 2,
            "requiredVotes": 6,
            "votedPlayers": ["Blue1#BR1"],
        }
    )

    assert len(sent_messages) == 1
    assert sent_messages[0][0] == 44
    assert sent_messages[0][1].type == WebSocketMessageType.MATCH_VOTE_UPDATE
    assert sent_messages[0][1].data["voteCounts"] == {"123": 2}


@pytest.mark.asyncio
async def test_handle_match_linked_broadcasts_expected_payload(monkeypatch) -> None:
    sent_messages: list[tuple[int, object]] = []

    async def fake_send(match_id: int, message) -> None:
        sent_messages.append((match_id, message))

    monkeypatch.setattr(event_bridge, "_send_to_match_players", fake_send)

    await event_bridge._handle_match_linked(
        {
            "matchId": 55,
            "lcuGameId": 777777,
            "winner": "blue",
            "linked": True,
        }
    )

    assert len(sent_messages) == 1
    assert sent_messages[0][0] == 55
    assert sent_messages[0][1].type == WebSocketMessageType.MATCH_LINKED
    assert sent_messages[0][1].data["winner"] == "blue"


def test_register_realtime_event_bridges_is_idempotent(monkeypatch) -> None:
    subscriptions: list[tuple[str, object]] = []
    previous_state = event_bridge._BRIDGES_REGISTERED

    def fake_subscribe(event: str, handler) -> None:
        subscriptions.append((event, handler))

    monkeypatch.setattr(event_bridge.event_bus, "subscribe", fake_subscribe)
    event_bridge._BRIDGES_REGISTERED = False

    try:
        event_bridge.register_realtime_event_bridges()
        first_registration_count = len(subscriptions)
        event_bridge.register_realtime_event_bridges()

        assert first_registration_count > 0
        assert len(subscriptions) == first_registration_count
    finally:
        event_bridge._BRIDGES_REGISTERED = previous_state
