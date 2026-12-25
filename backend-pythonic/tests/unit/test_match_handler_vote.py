from __future__ import annotations

import pytest

from app.application.services.match_vote_flow_service import MatchVoteFlowResult
from app.application.services.match_vote_service import VoteResult
from app.domain.entities.match import Match
from app.interfaces.websocket.handlers.base import IncomingMessage
from app.interfaces.websocket.handlers.match_handler import MatchHandler


def _build_match(match_id: int) -> Match:
    match = Match(
        status="in_progress",
        team1_players_json=["Blue1#BR1", "Blue2#BR1", "Blue3#BR1", "Blue4#BR1", "Blue5#BR1"],
        team2_players_json=["Red1#BR1", "Red2#BR1", "Red3#BR1", "Red4#BR1", "Red5#BR1"],
    )
    match.id = match_id
    return match


@pytest.mark.asyncio
async def test_match_handler_vote_uses_flow_result_for_ack(monkeypatch) -> None:
    handler = MatchHandler(connection_manager=object())
    sent_messages: list[tuple[str, object, dict]] = []
    flow_result = MatchVoteFlowResult(
        match=_build_match(88),
        voter_name="Blue1#BR1",
        vote_weight=2,
        vote_result=VoteResult(
            success=True,
            match_id=88,
            summoner_name="Blue1#BR1",
            lcu_game_id=777777,
            current_votes=1,
            total_players=10,
            has_consensus=True,
            vote_weight=2,
            current_weighted_votes=6,
            required_votes=6,
            winning_game_id=777777,
            vote_distribution={777777: 6},
            voted_players=["Blue1#BR1"],
        ),
        should_link=True,
        linked=True,
        linked_winner="blue",
        link_reason=None,
        link_game_id=None,
    )

    async def fake_run(_action):
        return flow_result

    async def fake_send_to_connection(connection_id, message_type, data):
        sent_messages.append((connection_id, message_type, data))
        return True

    monkeypatch.setattr(handler, "_run_with_vote_flow_service", fake_run)
    monkeypatch.setattr(handler, "send_to_connection", fake_send_to_connection)

    await handler._handle_vote(
        IncomingMessage(
            connection_id="conn-1",
            summoner_name="Blue1#BR1",
            action="match.vote",
            data={"matchId": 88, "gameId": 777777},
        )
    )

    assert len(sent_messages) == 1
    assert sent_messages[0][0] == "conn-1"
    assert sent_messages[0][2]["matchId"] == 88
    assert sent_messages[0][2]["gameId"] == 777777
    assert sent_messages[0][2]["voteWeight"] == 2
    assert sent_messages[0][2]["requiredVotes"] == 6
    assert sent_messages[0][2]["shouldLink"] is True
    assert sent_messages[0][2]["linked"] is True
    assert sent_messages[0][2]["linkedWinner"] == "blue"
