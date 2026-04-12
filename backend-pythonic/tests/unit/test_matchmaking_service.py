from __future__ import annotations

from app.application.services.matchmaking_service import MatchmakingService
from app.domain.entities.player import Player
from app.domain.enums.lane import Lane


def _build_player(name: str, mmr: int) -> Player:
    return Player(
        summoner_name=name,
        custom_mmr=mmr,
    )


def test_assign_lanes_prioritizes_higher_mmr_for_primary_then_secondary() -> None:
    service = MatchmakingService(None, None)  # type: ignore[arg-type]
    players = [
        _build_player("High#BR1", 2000),
        _build_player("Mid#BR1", 1900),
        _build_player("Jungle#BR1", 1800),
        _build_player("Adc#BR1", 1700),
        _build_player("Low#BR1", 1600),
    ]
    lane_preferences = {
        "high#br1": [Lane.TOP, Lane.MID],
        "mid#br1": [Lane.TOP, Lane.MID],
        "jungle#br1": [Lane.JUNGLE, Lane.SUPPORT],
        "adc#br1": [Lane.ADC, Lane.SUPPORT],
        "low#br1": [Lane.JUNGLE, Lane.ADC],
    }
    mmr_by_name = {
        player.summoner_name.lower(): int(player.custom_mmr)
        for player in players
    }

    assignment = service._assign_lanes(
        players,
        lane_preferences=lane_preferences,
        mmr_by_name=mmr_by_name,
    )

    assert assignment.top == "High#BR1"
    assert assignment.mid == "Mid#BR1"
    assert assignment.jungle == "Jungle#BR1"
    assert assignment.adc == "Adc#BR1"
    assert assignment.support == "Low#BR1"
