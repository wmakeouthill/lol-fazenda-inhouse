from __future__ import annotations

import pytest

from app.application.services.player_service import PlayerService
from app.domain.entities.player import Player


class FakePlayerRepository:
    def __init__(self, player: Player) -> None:
        self.player = player

    async def get_by_summoner_name(self, summoner_name: str) -> Player | None:
        if summoner_name.lower() == self.player.summoner_name.lower():
            return self.player
        return None

    async def get_top_by_wins(self, limit: int) -> list[Player]:
        return [self.player][:limit]


@pytest.mark.asyncio
async def test_player_service_exposes_custom_rank_in_response_and_leaderboard() -> None:
    player = Player(
        summoner_name="Cowboy#BR1",
        region="br1",
        current_mmr=2330,
        peak_mmr=2330,
        games_played=0,
        wins=0,
        losses=0,
        custom_mmr=2450,
        custom_peak_mmr=2450,
        custom_games_played=20,
        custom_lp=120,
        custom_wins=15,
        custom_losses=5,
        avg_kills=6.0,
        avg_deaths=2.0,
        avg_assists=8.0,
        kda_ratio=7.0,
        favorite_champion="Thresh",
    )
    service = PlayerService(FakePlayerRepository(player))  # type: ignore[arg-type]

    response = await service.get_by_summoner_name("Cowboy#BR1")
    rankings = await service.get_rankings(limit=1)

    assert response.custom_rank_key == "fazendeiro_medio"
    assert response.custom_rank_name == "Fazendeiro Medio"
    assert rankings[0].custom_rank_key == "fazendeiro_medio"
    assert rankings[0].custom_rank_badge_variant == "warm"


@pytest.mark.parametrize(
    ("elo", "mmr", "recorde", "partidas", "mostra"),
    [
        (1200, 1200, 1200, 0, 0),  # nunca teve o elo lido: é o padrão do cadastro
        (900, 900, 1200, 0, 0),  # o padrão ficou acima do que a pessoa já teve
        (1150, 1200, 1200, 0, 1200),  # elo lido mais LP chegou mesmo a 1200
        (1200, 1200, 1200, 3, 1200),  # jogou e está em 1200
        (1300, 1330, 1430, 5, 1430),
        (800, 800, 800, 0, 800),  # recorde de verdade abaixo do padrão
    ],
)
async def test_e359_o_1200_do_cadastro_nao_vira_recorde(
    elo: int, mmr: int, recorde: int, partidas: int, mostra: int
) -> None:
    nulos = dict.fromkeys(("games_played", "wins", "losses", "custom_lp", "custom_wins",
                           "custom_losses", "peak_mmr"), 0)
    medias = dict.fromkeys(("avg_kills", "avg_deaths", "avg_assists", "kda_ratio"), 0.0)
    player = Player(
        summoner_name="Ana#BR1", region="br1", current_mmr=elo, custom_mmr=mmr,
        custom_peak_mmr=recorde, custom_games_played=partidas, **nulos, **medias,
    )
    service = PlayerService(FakePlayerRepository(player))  # type: ignore[arg-type]

    assert (await service.get_by_summoner_name("Ana#BR1")).custom_peak_mmr == mostra
    assert player.custom_peak_mmr == recorde, "o cadastro não pode ser reescrito"
