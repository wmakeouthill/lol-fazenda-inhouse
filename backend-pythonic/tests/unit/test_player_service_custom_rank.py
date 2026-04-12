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
