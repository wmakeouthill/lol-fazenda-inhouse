from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.interfaces.api.v1.stats_router import get_participants_leaderboard


class _FakeScalarsResult:
    def __init__(self, values):
        self._values = values

    def all(self):
        return self._values


class _FakeExecuteResult:
    def __init__(self, values):
        self._values = values

    def scalars(self):
        return _FakeScalarsResult(self._values)


class _FakeSession:
    def __init__(self, responses):
        self._responses = list(responses)

    async def execute(self, _statement):
        if not self._responses:
            raise AssertionError("execute chamado mais vezes do que o esperado")
        return _FakeExecuteResult(self._responses.pop(0))


@pytest.mark.asyncio
async def test_participants_leaderboard_includes_resource_averages_from_custom_matches() -> None:
    player = SimpleNamespace(
        summoner_name="Player#BR1",
        custom_lp=12,
        custom_mmr=1012,
        custom_peak_mmr=1012,
        shown_peak_mmr=1012,
        custom_wins=1,
        custom_losses=0,
        custom_games_played=1,
        custom_win_streak=1,
        custom_loss_streak=0,
        avg_kills=9.0,
        avg_deaths=3.0,
        avg_assists=12.0,
        kda_ratio=7.0,
        favorite_champion="Nautilus",
        player_stats_draft=[{"championName": "Nautilus", "gamesPlayed": 1}],
        profile_icon_url=None,
    )
    match = SimpleNamespace(
        participants_data=[
            {
                "summonerName": "Player#BR1",
                "goldEarned": 15000,
                "totalDamageDealtToChampions": 18000,
                "totalMinionsKilled": 210,
                "neutralMinionsKilled": 18,
            }
        ],
        pick_ban_data=None,
    )
    session = _FakeSession([[player], [match]])

    response = await get_participants_leaderboard(limit=10, session=session)

    assert response["success"] is True
    entry = response["data"][0]
    assert entry["avg_gold"] == 15000.0
    assert entry["avg_damage"] == 18000.0
    assert entry["avg_cs"] == 228.0
    assert entry["avgGold"] == 15000.0
    assert entry["avgDamage"] == 18000.0
    assert entry["avgCs"] == 228.0
