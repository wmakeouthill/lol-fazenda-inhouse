from __future__ import annotations

from datetime import datetime, timezone

from app.application.services.active_match_payload_builder import (
    build_active_match_payload,
    build_game_started_event_payload,
)
from app.domain.enums.match_status import MatchStatus
from app.domain.schemas.match_schema import MatchResponse


def _build_match_response() -> MatchResponse:
    blue_players = [
        {"summonerName": f"Blue{i}#BR1", "championId": 10 + i}
        for i in range(1, 6)
    ]
    red_players = [
        {"summonerName": f"Red{i}#BR1", "championId": 20 + i}
        for i in range(1, 6)
    ]
    return MatchResponse(
        id=42,
        status=MatchStatus.IN_PROGRESS,
        team1_players=[player["summonerName"] for player in blue_players],
        team2_players=[player["summonerName"] for player in red_players],
        created_at=datetime(2026, 4, 2, 12, 30, tzinfo=timezone.utc),
        pick_ban_data={
            "status": "in_game",
            "phase": "in_game",
            "teams": {
                "blue": {"players": blue_players, "allPicks": [11, 12, 13, 14, 15]},
                "red": {"players": red_players, "allPicks": [21, 22, 23, 24, 25]},
            },
        },
        riot_game_id="987654321",
        detected_by_lcu=True,
        actual_winner=1,
        lcu_match_data={
            "platformId": "BR1",
            "gameId": 987654321,
        },
    )


def test_build_active_match_payload_normalizes_in_progress_contract() -> None:
    match = _build_match_response()

    payload = build_active_match_payload(match)

    assert payload["matchId"] == 42
    assert payload["id"] == 42
    assert payload["status"] == "in_progress"
    assert payload["team1"][0]["summonerName"] == "Blue1#BR1"
    assert payload["team2"][0]["summonerName"] == "Red1#BR1"
    assert payload["pickBanData"]["status"] == "in_progress"
    assert payload["sessionId"] == "match-42"
    assert payload["gameId"] == "987654321"
    assert payload["originalMatchId"] == 987654321
    assert payload["originalMatchData"]["gameId"] == 987654321
    assert payload["pickBanData"]["lcuMatchData"]["gameId"] == 987654321
    assert payload["riotId"] == "BR1_987654321"
    assert payload["actualWinner"] == 1
    assert payload["detectedByLCU"] is True
    assert payload["recipients"] == [
        "Blue1#BR1",
        "Blue2#BR1",
        "Blue3#BR1",
        "Blue4#BR1",
        "Blue5#BR1",
        "Red1#BR1",
        "Red2#BR1",
        "Red3#BR1",
        "Red4#BR1",
        "Red5#BR1",
    ]


def test_build_game_started_event_payload_wraps_game_data() -> None:
    match = _build_match_response()

    payload = build_game_started_event_payload(match)

    assert payload["match_id"] == 42
    assert payload["matchId"] == 42
    assert payload["status"] == "in_progress"
    assert payload["gameData"]["matchId"] == 42
    assert payload["recipients"][0] == "Blue1#BR1"


def test_draft_completo_antes_de_comecar_ainda_e_draft() -> None:
    match = _build_match_response().model_copy(update={
        "status": MatchStatus.DRAFT,
        "pick_ban_data": {"status": "draft_complete", "phase": "draft_complete"},
    })

    assert build_active_match_payload(match)["status"] == "draft"
