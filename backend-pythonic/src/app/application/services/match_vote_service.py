"""
Regras da votação do fim de jogo.

Os votos moram em `match_votes`; aqui só se decide quem conta e quanto falta.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Optional

from app.application.services.session_ownership_service import find_player_custom_session_id
from app.domain.entities.match import Match
from app.domain.entities.match_vote import MatchVote
from app.domain.exceptions import ValidationError
from app.domain.names import normalize_identity

# E351/E391: 6 de 10; com menos pessoas de verdade, todas elas
VOTES_TO_CLOSE = 6
# E389: menos que isso é jogo refeito
REMAKE_SECONDS = 300
# um jogo do histórico tem dezenas de KB
MAX_GAME_BYTES = 200_000
# o que se pode escolher à mão
CHOICES = ("blue", "red", "cancel")


@dataclass(frozen=True)
class VoteResult:
    """Resultado de um voto."""

    success: bool
    match_id: int
    summoner_name: str
    lcu_game_id: int
    current_votes: int
    total_players: int
    has_consensus: bool
    vote_weight: float
    current_weighted_votes: float
    required_votes: int
    winning_game_id: Optional[int]
    vote_distribution: dict[int, float]
    voted_players: list[str]


def house_humans(match: Match) -> list[str]:
    """Quem tem sessão na partida. Bot não tem."""
    return [name for name in match.all_players if find_player_custom_session_id(match, name)]


def required_votes(match: Match) -> int:
    return max(1, min(VOTES_TO_CLOSE, len(house_humans(match))))


def player_key(match: Match, name: str) -> int:
    """`player_id` do voto. Sem cadastro, o lugar na partida (negativo, não colide com id)."""
    target = normalize_identity(name)
    for entry in match.participants_data or []:
        if normalize_identity(str(entry.get("summonerName"))) == target and entry.get("playerId"):
            return int(entry["playerId"])
    return -1 - [normalize_identity(player) for player in match.all_players].index(target)


def game_votes(votes: Sequence[MatchVote]) -> list[MatchVote]:
    """Os votos sobre um jogo do LoL: linha só com escolha à mão não entra."""
    return [vote for vote in votes if vote.lcu_game_id is not None]


def voted_players(match: Match, votes: Sequence[MatchVote]) -> list[str]:
    """Quem já relatou um jogo do LoL (voto à mão não conta)."""
    names = {player_key(match, name): name for name in match.all_players}
    return [names[vote.player_id] for vote in game_votes(votes) if vote.player_id in names]


def decision_board(match: Match, votes: Sequence[MatchVote]) -> dict[str, Any]:
    """O placar das escolhas à mão, no formato que a tela lê."""
    names = {player_key(match, name): name for name in match.all_players}
    board: dict[str, Any] = {
        "required": required_votes(match),
        "revision": sum(vote.choice_changes or 0 for vote in votes),
    }
    for choice in CHOICES:
        chosen = [vote for vote in votes if vote.choice == choice]
        board[choice] = {
            "votes": sum(vote.choice_weight or 1 for vote in chosen),
            "voters": [names[vote.player_id] for vote in chosen if vote.player_id in names],
        }
    return board


def _capped(vote: MatchVote) -> int:
    """E463: linha gravada com peso acima de 6 conta 6."""
    return min(vote.weight or 1, VOTES_TO_CLOSE)


def distribution(votes: Sequence[MatchVote]) -> dict[int, float]:
    """Soma dos pesos por jogo."""
    totals: dict[int, float] = {}
    for vote in game_votes(votes):
        totals[vote.lcu_game_id] = totals.get(vote.lcu_game_id, 0) + _capped(vote)
    return totals


def _leader(totals: dict[int, float], needed: int) -> Optional[int]:
    """O jogo mais votado, se já tem os votos necessários."""
    ahead = max(totals, key=totals.__getitem__, default=None)
    return ahead if ahead is not None and totals[ahead] >= needed else None


def server_has_game(match: Match, game_id: int) -> bool:
    """O próprio servidor gravou os dados do jogo (partida simulada ou monitorada)."""
    return match.riot_game_id == str(game_id) and bool(match.lcu_match_data)


def stalled_game(match: Match, votes: Sequence[MatchVote]) -> Optional[int]:
    """E465: o jogo com votos de sobra que não encerra a partida, ou None."""
    if decide(match, votes) is not None:
        return None
    game_id = _leader(distribution(votes), required_votes(match))
    return None if game_id is None or server_has_game(match, game_id) else game_id


def tally(
    match: Match,
    votes: Sequence[MatchVote],
    summoner_name: str,
    lcu_game_id: int,
    weight: float,
) -> VoteResult:
    votes = game_votes(votes)
    totals = distribution(votes)
    needed = required_votes(match)
    winning = _leader(totals, needed)
    return VoteResult(
        success=True,
        match_id=match.id or 0,
        summoner_name=summoner_name,
        lcu_game_id=lcu_game_id,
        current_votes=sum(1 for vote in votes if vote.lcu_game_id == lcu_game_id),
        total_players=len(match.all_players),
        has_consensus=winning is not None,
        vote_weight=weight,
        current_weighted_votes=totals.get(lcu_game_id, 0),
        required_votes=needed,
        winning_game_id=winning,
        vote_distribution=totals,
        voted_players=voted_players(match, votes),
    )


@dataclass(frozen=True)
class GameReport:
    """O jogo que um app leu no próprio LoL, visto do lado da casa."""

    game: dict[str, Any]  # teamId 100 = time 1 da casa
    winner_team: Optional[int]  # None: os times da casa se misturaram
    complete: bool  # toda pessoa da casa está no jogo
    remake: bool


def read_game(match: Match, lcu_game_id: int, game: dict[str, Any]) -> GameReport:
    """
    Confere o relato e o vira para o lado da casa (E387).

    Vem de fora: o que não der para ler ou não for desta partida é recusado.
    """
    if len(json.dumps(game)) > MAX_GAME_BYTES:
        raise ValidationError("Relato do jogo grande demais")
    try:
        if int(game["gameId"]) != lcu_game_id:
            raise ValidationError("O relato é de outro jogo")
        created_ms = int(game["gameCreation"])
        duration = int(game["gameDuration"])
        participants = [
            {
                **entry,
                "teamId": int(entry["teamId"]),
                "championId": int(entry["championId"]),
                "stats": {
                    key: value
                    for key, value in dict(entry.get("stats") or {}).items()
                    if isinstance(value, int) or (isinstance(value, float) and math.isfinite(value))
                },
            }
            for entry in game["participants"]
        ]
        teams = [{**team, "teamId": int(team["teamId"])} for team in game["teams"]]
        names = _names(game)
        winning_side = next(
            (team["teamId"] for team in teams if team.get("win") in ("Win", True)), None
        )
        early = any(
            entry["stats"].get("gameEndedInEarlySurrender")
            or entry.get("gameEndedInEarlySurrender")
            for entry in participants
        ) or bool(game.get("gameEndedInEarlySurrender"))
        # em que lado do LoL caiu cada time da casa
        first, second = (
            {
                entry["teamId"]
                for entry in participants
                if names.get(entry.get("participantId")) in {normalize_identity(p) for p in team}
            }
            for team in (match.team1_players, match.team2_players)
        )
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError) as exc:
        raise ValidationError("Relato do jogo ilegível") from exc

    if match.created_at and created_ms < match.created_at.timestamp() * 1000:
        raise ValidationError("Esse jogo é de antes desta partida")

    present = set(names.values())
    humans = {normalize_identity(name) for name in house_humans(match)}
    if len(humans & present) * 2 <= len(humans):
        raise ValidationError("Os jogadores desse jogo não são os desta partida")

    side_of_first: Optional[int] = None
    if len(first) <= 1 and len(second) <= 1 and first != second:
        side_of_first = next(iter(first)) if first else 300 - next(iter(second))

    winner = None
    if side_of_first is not None and winning_side is not None:
        winner = 1 if winning_side == side_of_first else 2
    if side_of_first == 200:
        for entry in [*participants, *teams]:
            entry["teamId"] = 300 - entry["teamId"]

    return GameReport(
        game={**game, "gameDuration": duration, "participants": participants, "teams": teams},
        winner_team=winner,
        complete=humans <= present,
        remake=early or duration < REMAKE_SECONDS,
    )


def _names(game: dict[str, Any]) -> dict[Any, str]:
    """participantId -> nome normalizado `nome#tag`."""
    names: dict[Any, str] = {}
    for identity in game.get("participantIdentities") or []:
        player = identity.get("player") or {}
        game_name, tag = player.get("gameName"), player.get("tagLine")
        name = f"{game_name}#{tag}" if game_name and tag else player.get("summonerName")
        if name:
            names[identity.get("participantId")] = normalize_identity(name)
    return names


def decide(match: Match, votes: Sequence[MatchVote]) -> Optional[tuple[int, int, dict[str, Any]]]:
    """
    (jogo, time vencedor, dados do jogo) quando os relatos bastam para encerrar.

    Precisam ser iguais o número do jogo, o vencedor, a duração e nome, time e campeão de cada
    um. Voto só com o número conta o jogo, mas não diz quem venceu; o do administrador apoia o
    relato mais comum.
    """
    needed = required_votes(match)
    totals = distribution(votes)
    for game_id in sorted(totals, key=totals.__getitem__, reverse=True):
        if totals[game_id] < needed:
            break
        groups: dict[str, list[MatchVote]] = {}
        backing = 0
        for vote in votes:
            if vote.lcu_game_id != game_id:
                continue
            report = vote.result or {}
            if report.get("closes"):
                key = _fingerprint(vote.winner_team, report["game"])
                groups.setdefault(key, []).append(vote)
            elif not report.get("game") and _capped(vote) > 1:
                backing += _capped(vote)
        if not groups:
            continue
        best = max(groups.values(), key=_weight)
        if _weight(best) + backing < needed:
            continue
        common = Counter(_stats(vote.result["game"]) for vote in best).most_common(1)[0][0]
        chosen = next(vote for vote in best if _stats(vote.result["game"]) == common)
        return game_id, chosen.winner_team, chosen.result["game"]
    return None


def _weight(votes: Sequence[MatchVote]) -> int:
    return sum(_capped(vote) for vote in votes)


def _fingerprint(winner_team: Optional[int], game: dict[str, Any]) -> str:
    names = _names(game)
    lineup = sorted(
        (names.get(entry.get("participantId"), ""), entry["teamId"], entry["championId"])
        for entry in game["participants"]
    )
    return json.dumps([winner_team, game["gameDuration"], lineup])


def _stats(game: dict[str, Any]) -> str:
    return json.dumps(
        sorted(
            (entry["teamId"], entry["championId"], json.dumps(entry["stats"], sort_keys=True))
            for entry in game["participants"]
        )
    )


def waiting_reason(match: Match, votes: Sequence[MatchVote], game_id: int) -> str:
    """Por que um jogo com votos de sobra ainda não encerra a partida."""
    of_game = [vote for vote in votes if vote.lcu_game_id == game_id]
    reports = [vote for vote in of_game if (vote.result or {}).get("game")]
    closing = [vote for vote in reports if vote.result.get("closes")]
    if not reports:
        return "Falta o relato do jogo: nenhum app leu o resultado ainda"
    if not closing:
        return (
            "Este jogo não encerra sozinho (refeito, alguém de fora ou times misturados): "
            "vote pelo histórico"
        )
    if len({_fingerprint(v.winner_team, v.result["game"]) for v in closing}) > 1:
        return "Os relatos do jogo não batem entre si: a partida não encerra sozinha"
    return (
        "Os votos já bastam. Falta confirmar o resultado do jogo: "
        f"{len(closing)} de {required_votes(match)} jogadores confirmaram"
    )
