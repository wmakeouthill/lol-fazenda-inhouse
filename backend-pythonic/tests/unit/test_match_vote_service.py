import pytest

from app.application.services.match_vote_service import MatchVoteService


@pytest.mark.asyncio
async def test_special_vote_does_not_auto_consensus_before_required_votes() -> None:
    service = MatchVoteService()
    players = [f"Player{i}#BR1" for i in range(1, 11)]

    await service.create_session(match_id=1, players=players)

    result = await service.vote(
        match_id=1,
        summoner_name=players[0],
        lcu_game_id=999,
        vote_weight=2,
    )

    assert result.current_votes == 1
    assert result.current_weighted_votes == 2
    assert result.required_votes == 6
    assert result.has_consensus is False

    await service.cancel_session(1, reason="test_cleanup")


@pytest.mark.asyncio
async def test_consensus_uses_weighted_votes_against_required_votes() -> None:
    service = MatchVoteService()
    players = [f"Player{i}#BR1" for i in range(1, 11)]

    await service.create_session(match_id=2, players=players)

    await service.vote(match_id=2, summoner_name=players[0], lcu_game_id=111, vote_weight=2)
    await service.vote(match_id=2, summoner_name=players[1], lcu_game_id=111, vote_weight=2)
    result = await service.vote(match_id=2, summoner_name=players[2], lcu_game_id=111, vote_weight=2)

    assert result.current_votes == 3
    assert result.current_weighted_votes == 6
    assert result.required_votes == 6
    assert result.has_consensus is True
    assert result.winning_game_id == 111

    await service.cancel_session(2, reason="test_cleanup")


@pytest.mark.asyncio
async def test_special_vote_with_weight_five_auto_consensus() -> None:
    service = MatchVoteService()
    players = [f"Player{i}#BR1" for i in range(1, 11)]

    await service.create_session(match_id=3, players=players)

    result = await service.vote(
        match_id=3,
        summoner_name=players[0],
        lcu_game_id=333,
        vote_weight=5,
    )

    assert result.current_votes == 1
    assert result.current_weighted_votes == 5
    assert result.required_votes == 5
    assert result.has_consensus is True
    assert result.winning_game_id == 333
