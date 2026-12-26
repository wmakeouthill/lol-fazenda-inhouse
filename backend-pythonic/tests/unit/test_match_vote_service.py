"""Soma dos pesos contra os votos necessários (os votos moram em `match_votes`)."""

from app.application.services.match_vote_service import decide, tally
from app.domain.entities.match import Match
from app.domain.entities.match_vote import MatchVote

PLAYERS = [f"Player{i}#BR1" for i in range(1, 11)]


def _match(match_id: int) -> Match:
    match = Match(
        status="in_progress",
        team1_players_json=PLAYERS[:5],
        team2_players_json=PLAYERS[5:],
        participants_data=[
            {"summonerName": name, "playerId": i, "customSessionId": f"s{i}"}
            for i, name in enumerate(PLAYERS, 1)
        ],
    )
    match.id = match_id
    return match


def _vote(player_id: int, game_id: int, weight: int) -> MatchVote:
    return MatchVote(match_id=1, player_id=player_id, lcu_game_id=game_id, weight=weight)


def test_special_vote_does_not_auto_consensus_before_required_votes() -> None:
    result = tally(_match(1), [_vote(1, 999, 2)], PLAYERS[0], 999, 2)

    assert result.current_votes == 1
    assert result.current_weighted_votes == 2
    assert result.required_votes == 6
    assert result.has_consensus is False
    assert result.voted_players == [PLAYERS[0]]


def test_consensus_uses_weighted_votes_against_required_votes() -> None:
    votes = [_vote(1, 111, 2), _vote(2, 111, 2), _vote(3, 111, 2)]

    result = tally(_match(2), votes, PLAYERS[2], 111, 2)

    assert result.current_votes == 3
    assert result.current_weighted_votes == 6
    assert result.required_votes == 6
    assert result.has_consensus is True
    assert result.winning_game_id == 111


def test_special_vote_with_weight_six_wins_consensus() -> None:
    result = tally(_match(3), [_vote(1, 333, 6)], PLAYERS[0], 333, 6)

    assert result.current_votes == 1
    assert result.current_weighted_votes == 6
    assert result.required_votes == 6
    assert result.has_consensus is True
    assert result.winning_game_id == 333


def test_e463_peso_antigo_acima_de_seis_conta_seis() -> None:
    result = tally(_match(4), [_vote(1, 444, 10)], PLAYERS[0], 444, 6)

    assert result.current_weighted_votes == 6


def test_rv1_relato_antigo_sem_marca_de_refeito_e_sem_closes_nao_entra() -> None:
    game = {"gameDuration": 1800, "participants": []}

    def relatos(**marcas: object) -> list[MatchVote]:
        votes = [_vote(i, 555, 1) for i in range(1, 7)]
        for vote in votes:
            vote.result = {"automatic": True, "game": game, "closes": False, **marcas}
        return votes

    assert decide(_match(5), relatos(), winner_known=True) is None
    assert decide(_match(5), relatos(remake=True), winner_known=True) is None
    assert decide(_match(5), relatos(remake=False), winner_known=True) == (555, None, game)
    assert decide(_match(5), relatos(remake=False)) is None  # o encerramento sozinho não muda
