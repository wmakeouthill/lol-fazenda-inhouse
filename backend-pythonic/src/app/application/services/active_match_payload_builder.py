"""
Helpers para montar payloads de partida ativa.

Objetivo:
- manter o contrato consumido por Angular/Electron consistente
- reutilizar a mesma montagem em game_started e em restore de partida ativa
"""

from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime
from typing import Any

from app.domain.schemas.match_schema import MatchResponse


def build_active_match_payload(match: MatchResponse) -> dict[str, Any]:
    """Monta payload compatível com o frontend para draft/in_progress."""
    payload = match.model_dump(by_alias=True)
    pick_ban_data = deepcopy(match.pick_ban_data or {})
    payload.update(pick_ban_data)

    # segundos de jogo pelo relógio do servidor: o do PC do jogador não entra na conta (E326)
    if inicio := pick_ban_data.get("gameStartedAt"):
        decorrido = datetime.now(UTC) - datetime.fromisoformat(inicio)
        payload["elapsedSeconds"] = max(0, int(decorrido.total_seconds()))

    payload["status"] = _normalize_status(payload.get("status"))
    payload["matchId"] = payload.get("matchId") or payload.get("id")
    payload["id"] = payload.get("id") or payload["matchId"]

    teams = pick_ban_data.get("teams") or {}
    blue_players = _extract_team_players(teams, "blue", payload.get("team1_players"))
    red_players = _extract_team_players(teams, "red", payload.get("team2_players"))

    payload["team1"] = blue_players
    payload["team2"] = red_players
    payload["teams"] = teams or {
        "blue": {"players": blue_players},
        "red": {"players": red_players},
    }

    payload["pickBanData"] = {
        **deepcopy(pick_ban_data),
        "matchId": payload["matchId"],
        "status": payload["status"],
        "teams": deepcopy(payload["teams"]),
    }
    payload["recipients"] = list(match.team1_players) + list(match.team2_players)
    payload["sessionId"] = payload.get("sessionId") or f"match-{payload['matchId']}"
    payload["gameId"] = str(match.riot_game_id or payload["matchId"])
    payload["isCustomGame"] = True
    payload["startTime"] = (
        match.created_at.isoformat() if match.created_at else payload.get("startTime")
    )

    if match.riot_game_id is not None:
        payload["originalMatchId"] = _coerce_identifier(match.riot_game_id)
        payload["gameId"] = str(match.riot_game_id)
        if "riotGameId" not in payload["pickBanData"]:
            payload["pickBanData"]["riotGameId"] = str(match.riot_game_id)

    if match.detected_by_lcu:
        payload["detectedByLCU"] = True

    if match.actual_winner is not None:
        payload["actualWinner"] = match.actual_winner

    lcu_match_data = deepcopy(getattr(match, "lcu_match_data", None) or {})
    if lcu_match_data:
        payload["originalMatchData"] = lcu_match_data
        payload["pickBanData"]["lcuMatchData"] = lcu_match_data
        platform_id = lcu_match_data.get("platformId")
        game_id = lcu_match_data.get("gameId") or match.riot_game_id
        if platform_id and game_id:
            payload["riotId"] = f"{platform_id}_{game_id}"
        elif match.riot_game_id:
            payload["riotId"] = f"BR1_{match.riot_game_id}"
    elif match.riot_game_id:
        payload["riotId"] = f"BR1_{match.riot_game_id}"

    return payload


def build_game_started_event_payload(match: MatchResponse) -> dict[str, Any]:
    """Monta evento game.started consumido por Electron/Angular."""
    game_data = build_active_match_payload(match)
    return {
        "match_id": match.id,
        "matchId": match.id,
        "status": game_data.get("status", "in_progress"),
        "gameData": game_data,
        "recipients": game_data.get("recipients", []),
    }


def build_recipients_from_pick_ban_data(pick_ban_data: dict[str, Any]) -> list[str]:
    """Extrai lista de jogadores a partir do pick_ban_data."""
    teams = pick_ban_data.get("teams") or {}
    seen: set[str] = set()
    recipients: list[str] = []
    for side in ("blue", "red"):
        players = teams.get(side, {}).get("players", [])
        for player in players:
            summoner_name = player.get("summonerName")
            if summoner_name and summoner_name not in seen:
                seen.add(summoner_name)
                recipients.append(summoner_name)
    return recipients


def _extract_team_players(
    teams: dict[str, Any],
    side: str,
    fallback: Any,
) -> list[Any]:
    players = teams.get(side, {}).get("players")
    if isinstance(players, list):
        return deepcopy(players)
    if isinstance(fallback, list):
        return deepcopy(fallback)
    return []


def _normalize_status(value: Any) -> str:
    if hasattr(value, "value"):
        value = value.value

    normalized = str(value or "").strip().lower()
    aliases = {
        "drafting": "draft",
        "draft_complete": "draft",  # falta confirmar: o app reaberto ainda está no draft
        "game": "in_progress",
        "started": "in_progress",
        "in_game": "in_progress",
        "match_found": "match_found",
        "accepting": "accepting",
        "accepted": "accepting",
    }
    return aliases.get(normalized, normalized)


def _coerce_identifier(value: Any) -> int | str:
    text = str(value)
    return int(text) if text.isdigit() else text
