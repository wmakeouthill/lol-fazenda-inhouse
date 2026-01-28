"""
WebSocket Event Bridge

Conecta eventos do event_bus com mensagens WebSocket para o frontend.
"""

from __future__ import annotations

import logging
from typing import Iterable

from app.infrastructure.cache.concurrency import event_bus
from app.infrastructure.cache.state_manager import state_manager
from app.infrastructure.database.session import AsyncSessionLocal
from app.infrastructure.repositories.match_repository_impl import SQLAlchemyMatchRepository
from app.application.services.draft_persistence_service import DraftPersistenceService
from app.interfaces.websocket.connection_manager import (
    WebSocketMessage,
    WebSocketMessageType,
    ws_manager,
)

logger = logging.getLogger(__name__)


def register_realtime_event_bridges() -> None:
    event_bus.subscribe("match.acceptance_timer", _handle_acceptance_timer)
    event_bus.subscribe("match.player_accepted", _handle_acceptance_progress)
    event_bus.subscribe("match.player_declined", _handle_acceptance_progress)
    event_bus.subscribe("draft.timer", _handle_draft_timer)
    event_bus.subscribe("draft.draft_started", _handle_draft_started)
    event_bus.subscribe("draft.draft_action", _handle_draft_action)
    event_bus.subscribe("draft.draft_completed", _handle_draft_action)


async def _get_match_players(match_id: int) -> list[str]:
    async with AsyncSessionLocal() as session:
        match_repo = SQLAlchemyMatchRepository(session)
        match = await match_repo.get_by_id(match_id)
        if not match:
            return []
        return match.team1_players + match.team2_players


async def _send_to_players(players: Iterable[str], message: WebSocketMessage) -> None:
    for summoner_name in players:
        await ws_manager.send_to_summoner(summoner_name, message)


async def _send_to_match_players(match_id: int, message: WebSocketMessage) -> None:
    await ws_manager.broadcast_to_match(match_id, message)
    await _send_to_players(await _get_match_players(match_id), message)


async def _handle_acceptance_timer(data: dict) -> None:
    match_id = data.get("match_id") or data.get("matchId")
    seconds = data.get("seconds") or data.get("secondsRemaining")
    if match_id is None:
        return

    state = await state_manager.get_acceptance_state(match_id)
    if not state:
        return

    payload = {
        "matchId": match_id,
        "secondsRemaining": seconds,
    }
    message = WebSocketMessage(
        type=WebSocketMessageType.ACCEPTANCE_TIMER,
        data=payload,
    )

    await _send_to_players(state.players.keys(), message)


async def _handle_acceptance_progress(data: dict) -> None:
    match_id = data.get("match_id") or data.get("matchId")
    if match_id is None:
        return

    state = await state_manager.get_acceptance_state(match_id)
    if not state:
        return

    accepted_players = [name for name, status in state.players.items() if status is True]
    pending_players = [name for name, status in state.players.items() if status is None]

    payload = {
        "matchId": match_id,
        "acceptedPlayers": accepted_players,
        "pendingPlayers": pending_players,
        "acceptedCount": len(accepted_players),
        "totalPlayers": len(state.players),
    }
    message = WebSocketMessage(
        type=WebSocketMessageType.ACCEPTANCE_PROGRESS,
        data=payload,
    )

    await _send_to_players(state.players.keys(), message)


async def _handle_draft_timer(data: dict) -> None:
    match_id = data.get("match_id") or data.get("matchId")
    seconds = data.get("seconds") or data.get("timeRemaining")
    if match_id is None:
        return

    payload = {
        "matchId": match_id,
        "timeRemaining": seconds,
    }
    message = WebSocketMessage(
        type=WebSocketMessageType.DRAFT_UPDATE,
        data=payload,
    )
    await _send_to_match_players(match_id, message)


async def _publish_draft_updated(match_id: int) -> dict | None:
    async with AsyncSessionLocal() as session:
        persistence_service = DraftPersistenceService(session)
        pick_ban_data = await persistence_service.get_pick_ban_data(match_id)
        if not pick_ban_data:
            return None
        logger.info(
            "[Draft] Enviando draft_updated: match_id=%s currentAction=%s currentPlayer=%s",
            match_id,
            pick_ban_data.get("currentAction"),
            pick_ban_data.get("currentPlayer"),
        )
        message = WebSocketMessage(
            type=WebSocketMessageType.DRAFT_UPDATED,
            data=pick_ban_data,
        )
        await _send_to_match_players(match_id, message)
        return pick_ban_data


async def _handle_draft_started(data: dict) -> None:
    match_id = data.get("match_id") or data.get("matchId")
    if match_id is None:
        return

    pick_ban_data = await _publish_draft_updated(match_id)
    message = WebSocketMessage(
        type=WebSocketMessageType.DRAFT_STARTED_EVENT,
        data=pick_ban_data or {"matchId": match_id},
    )
    await _send_to_match_players(match_id, message)


async def _handle_draft_action(data: dict) -> None:
    match_id = data.get("match_id") or data.get("matchId")
    if match_id is None:
        return
    await _publish_draft_updated(match_id)
