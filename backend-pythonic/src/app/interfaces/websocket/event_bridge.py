"""
WebSocket Event Bridge

Conecta eventos do event_bus com mensagens WebSocket para o frontend.
"""

from __future__ import annotations

import asyncio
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
_BRIDGES_REGISTERED = False


def register_realtime_event_bridges() -> None:
    global _BRIDGES_REGISTERED
    if _BRIDGES_REGISTERED:
        return

    event_bus.subscribe("match.acceptance_timer", _handle_acceptance_timer)
    event_bus.subscribe("match.player_accepted", _handle_acceptance_progress)
    event_bus.subscribe("match.player_declined", _handle_acceptance_progress)
    event_bus.subscribe("match.all_accepted", _handle_all_accepted)
    event_bus.subscribe("match.cancelled", _handle_match_cancelled)
    event_bus.subscribe("draft.cancelled", _handle_match_cancelled)
    event_bus.subscribe("game.cancelled", _handle_match_cancelled)
    event_bus.subscribe("game.timeout", _handle_match_cancelled)
    event_bus.subscribe("match.started", _handle_match_started)
    event_bus.subscribe("match_vote_progress", _handle_match_vote_progress)
    event_bus.subscribe("match_vote_update", _handle_match_vote_update)
    event_bus.subscribe("match_linked", _handle_match_linked)
    event_bus.subscribe("draft.timer", _handle_draft_timer)
    event_bus.subscribe("draft.draft_started", _handle_draft_started)
    event_bus.subscribe("draft.draft_action", _handle_draft_action)
    event_bus.subscribe("draft.draft_completed", _handle_draft_action)
    event_bus.subscribe("draft.confirmation_update", _handle_draft_confirmation_update)
    event_bus.subscribe("draft.confirmed", _handle_draft_confirmed)
    
    # Queue
    event_bus.subscribe("queue.player_joined", _handle_queue_player_joined)
    event_bus.subscribe("queue.player_left", _handle_queue_player_left)
    event_bus.subscribe("queue.queue_update", _handle_queue_update)
    _BRIDGES_REGISTERED = True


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
    """
    Propaga atualização de aceitação em tempo real.
    
    CRÍTICO: Usa dados do evento diretamente para garantir sincronização,
    não apenas do state_manager que pode ter delay.
    """
    match_id = data.get("match_id") or data.get("matchId")
    summoner_name = data.get("summoner_name") or data.get("summonerName")
    
    if match_id is None:
        return

    # CRÍTICO: Busca estado atualizado do state_manager
    state = await state_manager.get_acceptance_state(match_id)
    if not state:
        logger.warning(f"[EventBridge] Acceptance state não encontrado para match {match_id}")
        return

    # CRÍTICO: Usa dados do evento E do state_manager para garantir sincronização
    accepted_players = [name for name, status in state.players.items() if status is True]
    pending_players = [name for name, status in state.players.items() if status is None]
    
    # CRÍTICO: Se o evento tem summoner_name específico, garante que está na lista
    if summoner_name and summoner_name not in accepted_players:
        # Verifica se foi aceito agora
        if state.players.get(summoner_name) is True:
            accepted_players.append(summoner_name)
            if summoner_name in pending_players:
                pending_players.remove(summoner_name)

    payload = {
        "matchId": match_id,
        "acceptedPlayers": accepted_players,
        "pendingPlayers": pending_players,
        "acceptedCount": len(accepted_players),
        "totalPlayers": len(state.players),
        "allAccepted": state.all_accepted,
        # CRÍTICO: Inclui quem acabou de aceitar para facilitar atualização no frontend
        "lastAccepted": summoner_name if summoner_name else None,
    }
    message = WebSocketMessage(
        type=WebSocketMessageType.ACCEPTANCE_PROGRESS,
        data=payload,
    )

    # CRÍTICO: Propaga para TODOS os jogadores da partida em tempo real
    # Usa asyncio.gather para enviar em paralelo (mais rápido)
    await asyncio.gather(
        *[
            ws_manager.send_to_summoner(summoner_name, message)
            for summoner_name in state.players.keys()
        ],
        return_exceptions=True
    )
    
    logger.info(
        f"[EventBridge] ✅ Acceptance progress propagado: match_id={match_id} "
        f"accepted={len(accepted_players)}/{len(state.players)} "
        f"last_accepted={summoner_name}"
    )


async def _handle_all_accepted(data: dict) -> None:
    """Notifica que todos aceitaram e draft vai começar."""
    match_id = data.get("match_id") or data.get("matchId")
    if match_id is None:
        return

    players = await _get_match_players(match_id)
    if not players:
        return

    payload = {
        "matchId": match_id,
        "players": players,
    }
    message = WebSocketMessage(
        type=WebSocketMessageType.ALL_ACCEPTED,
        data=payload,
    )

    await _send_to_match_players(match_id, message)
    logger.info(f"[EventBridge] Todos aceitaram match {match_id}, notificando {len(players)} jogadores")


async def _handle_match_cancelled(data: dict) -> None:
    """Notifica que a partida foi cancelada."""
    match_id = data.get("match_id") or data.get("matchId")
    if match_id is None:
        return

    reason = data.get("reason", "unknown")
    declined_by = data.get("declined_by")
    not_accepted = data.get("not_accepted", [])

    payload = {
        "matchId": match_id,
        "reason": reason,
        "declinedBy": declined_by,
        "notAccepted": not_accepted,
    }
    message = WebSocketMessage(
        type=WebSocketMessageType.MATCH_CANCELLED,
        data=payload,
    )

    await _send_to_match_players(match_id, message)
    logger.info(f"[EventBridge] Match {match_id} cancelada: {reason}")


async def _handle_match_vote_progress(data: dict) -> None:
    """Propaga progresso de votos do pos-jogo para o Angular/browser."""
    await _broadcast_vote_event(
        data,
        WebSocketMessageType.MATCH_VOTE_PROGRESS,
    )


async def _handle_match_vote_update(data: dict) -> None:
    """Propaga consolidacao de votos do pos-jogo para o Angular/browser."""
    await _broadcast_vote_event(
        data,
        WebSocketMessageType.MATCH_VOTE_UPDATE,
    )


async def _handle_match_linked(data: dict) -> None:
    """Notifica vinculacao definitiva da partida real do LCU."""
    match_id = data.get("matchId") or data.get("match_id")
    if match_id is None:
        return

    payload = dict(data)
    message = WebSocketMessage(
        type=WebSocketMessageType.MATCH_LINKED,
        data=payload,
    )
    await _send_to_match_players(match_id, message)
    logger.info("[EventBridge] Match linked propagado: match_id=%s", match_id)


async def _broadcast_vote_event(
    data: dict,
    message_type: WebSocketMessageType,
) -> None:
    """Entrega eventos de voto com o mesmo shape usado por HTTP/gRPC."""
    match_id = data.get("matchId") or data.get("match_id")
    if match_id is None:
        return

    payload = dict(data)
    message = WebSocketMessage(
        type=message_type,
        data=payload,
    )
    await _send_to_match_players(match_id, message)
    logger.info(
        "[EventBridge] Evento de voto propagado: type=%s match_id=%s",
        message_type.value,
        match_id,
    )


async def _handle_draft_timer(data: dict) -> None:
    """
    Propaga atualização periódica do timer do draft via WebSocket.
    
    CRÍTICO: Enviado a cada segundo durante o draft para atualização em tempo real.
    """
    match_id = data.get("match_id") or data.get("matchId")
    seconds = data.get("seconds") or data.get("timeRemaining")
    if match_id is None:
        return

    # CRÍTICO: Buscar timer atualizado do state_manager para garantir sincronização
    draft_state = await state_manager.get_draft_state(match_id)
    if draft_state:
        # Usar timer_remaining calculado do DraftState (@property)
        seconds = draft_state.timer_remaining

    payload = {
        "matchId": match_id,
        "timeRemaining": seconds,
        "currentAction": data.get("action_index"),
    }
    message = WebSocketMessage(
        type=WebSocketMessageType.DRAFT_UPDATE,
        data=payload,
    )
    await _send_to_match_players(match_id, message)


async def _publish_draft_updated(match_id: int) -> dict | None:
    """
    Publica atualização completa do draft via WebSocket.
    
    CRÍTICO: Inclui timer atualizado do state_manager para garantir sincronização.
    """
    async with AsyncSessionLocal() as session:
        persistence_service = DraftPersistenceService(session)
        pick_ban_data = await persistence_service.get_pick_ban_data(match_id)
        if not pick_ban_data:
            return None

        def _sync_current_action_fields(action_index: int | None) -> None:
            if action_index is None:
                return
            actions = pick_ban_data.get("actions") or pick_ban_data.get("phases") or []
            current_action = next((a for a in actions if a.get("index") == action_index), None)
            if current_action:
                pick_ban_data["currentPlayer"] = current_action.get("byPlayer")
                pick_ban_data["currentActionType"] = current_action.get("type")
                pick_ban_data["currentPhase"] = current_action.get("phase")
                team_value = current_action.get("team")
                if team_value == 1:
                    pick_ban_data["currentTeam"] = "blue"
                elif team_value == 2:
                    pick_ban_data["currentTeam"] = "red"
            elif action_index >= len(actions):
                pick_ban_data["currentPlayer"] = None
        
        # CRÍTICO: Garantir que 'phases' existe (frontend espera 'phases', não apenas 'actions')
        # Se não existir 'phases', usar 'actions' como fallback
        if "phases" not in pick_ban_data or not pick_ban_data.get("phases"):
            if "actions" in pick_ban_data and pick_ban_data["actions"]:
                # Criar nova referência de array para evitar mutação
                pick_ban_data["phases"] = list(pick_ban_data["actions"])
            else:
                # Se não houver actions também, criar array vazio
                pick_ban_data["phases"] = []
        
        # CRÍTICO: Garantir que 'actions' também existe (alguns lugares podem usar 'actions')
        if "actions" not in pick_ban_data or not pick_ban_data.get("actions"):
            if "phases" in pick_ban_data and pick_ban_data["phases"]:
                pick_ban_data["actions"] = list(pick_ban_data["phases"])
            else:
                pick_ban_data["actions"] = []
        
        # CRÍTICO: Busca timer atualizado do state_manager
        draft_state = await state_manager.get_draft_state(match_id)
        if draft_state:
            # Atualiza timer no pick_ban_data com valor do state_manager
            pick_ban_data["timeRemaining"] = draft_state.timer_remaining
            pick_ban_data["timerSeconds"] = draft_state.timer_seconds
            # Atualiza também campos de estado
            pick_ban_data["currentAction"] = draft_state.current_action_index
            pick_ban_data["currentIndex"] = draft_state.current_action_index
            _sync_current_action_fields(draft_state.current_action_index)
        
        
        logger.info(
            "[Draft] Enviando draft_updated: match_id=%s currentAction=%s currentPlayer=%s timeRemaining=%s",
            match_id,
            pick_ban_data.get("currentAction"),
            pick_ban_data.get("currentPlayer"),
            pick_ban_data.get("timeRemaining"),
        )
        message = WebSocketMessage(
            type=WebSocketMessageType.DRAFT_UPDATED,
            data=pick_ban_data,
        )
        await _send_to_match_players(match_id, message)
        return pick_ban_data


async def _handle_draft_started(data: dict) -> None:
    """
    Propaga evento de início do draft via WebSocket.
    
    CRÍTICO: Deve ser chamado quando o draft é iniciado para notificar
    todos os jogadores e fazer a transição do frontend para a tela de draft.
    """
    match_id = data.get("match_id") or data.get("matchId")
    if match_id is None:
        logger.warning("[EventBridge] _handle_draft_started: match_id não encontrado nos dados")
        return

    logger.info(f"[EventBridge] _handle_draft_started: processando match_id={match_id}")
    
    # CRÍTICO: Publica draft_updated completo para garantir que frontend tenha todos os dados
    pick_ban_data = await _publish_draft_updated(match_id)
    
    if not pick_ban_data:
        logger.error(f"[EventBridge] _handle_draft_started: não foi possível obter pick_ban_data para match_id={match_id}")
        pick_ban_data = {"matchId": match_id}
    
    message = WebSocketMessage(
        type=WebSocketMessageType.DRAFT_STARTED_EVENT,
        data=pick_ban_data,
    )
    
    logger.info(
        f"[EventBridge] _handle_draft_started: enviando DRAFT_STARTED_EVENT para match_id={match_id} "
        f"com {len(pick_ban_data.get('phases', []))} phases"
    )
    
    
    await _send_to_match_players(match_id, message)
    
    logger.info(f"[EventBridge] _handle_draft_started: DRAFT_STARTED_EVENT enviado com sucesso para match_id={match_id}")


async def _handle_draft_action(data: dict) -> None:
    """
    Propaga atualização de ação de draft via WebSocket.
    
    CRÍTICO: Deve ser chamado após cada ação (pick/ban) para atualizar
    o frontend com o estado completo incluindo timer resetado.
    """
    match_id = data.get("match_id") or data.get("matchId")
    if match_id is None:
        return
    
    # CRÍTICO: Publica draft_updated completo (inclui timer resetado)
    pick_ban_data = await _publish_draft_updated(match_id)
    
    if pick_ban_data:
        logger.debug(
            f"[EventBridge] Draft action propagado: match_id={match_id} "
            f"currentAction={pick_ban_data.get('currentAction')} "
            f"currentPlayer={pick_ban_data.get('currentPlayer')} "
            f"timeRemaining={pick_ban_data.get('timeRemaining')}"
        )


async def _handle_draft_confirmation_update(data: dict) -> None:
    """
    Propaga atualização de confirmação do draft via WebSocket.
    
    Enviado quando um jogador confirma o draft final.
    """
    match_id = data.get("match_id") or data.get("matchId")
    if match_id is None:
        return
    
    payload = {
        "matchId": match_id,
        "confirmations": data.get("confirmations", []),
        "confirmedCount": data.get("confirmedCount", 0),
        "totalPlayers": data.get("totalPlayers", 10),
        "allConfirmed": data.get("allConfirmed", False),
    }
    
    message = WebSocketMessage(
        type=WebSocketMessageType.DRAFT_CONFIRMATION_UPDATE,
        data=payload,
    )
    
    await _send_to_match_players(match_id, message)
    logger.info(
        f"[EventBridge] Draft confirmation update: match_id={match_id} "
        f"confirmed={payload['confirmedCount']}/{payload['totalPlayers']}"
    )


async def _handle_draft_confirmed(data: dict) -> None:
    """
    Propaga confirmação completa do draft via WebSocket.
    
    Enviado quando todos os jogadores confirmaram e o jogo inicia.
    """
    match_id = data.get("match_id") or data.get("matchId")
    if match_id is None:
        return
    
    payload = {
        "matchId": match_id,
        "gameData": data.get("gameData"),
        "confirmationData": data.get("confirmationData"),
        "session": data.get("session"),
    }
    
    message = WebSocketMessage(
        type=WebSocketMessageType.DRAFT_CONFIRMED,
        data=payload,
    )
    
    await _send_to_match_players(match_id, message)
    logger.info(f"[EventBridge] Draft confirmed: match_id={match_id} - jogo iniciado")


async def _handle_match_started(data: dict) -> None:
    """
    Propaga evento de início da partida via WebSocket.
    
    Enviado quando a partida transiciona para IN_PROGRESS.
    """
    match_id = data.get("match_id") or data.get("matchId")
    if match_id is None:
        return
    
    payload = {
        "matchId": match_id,
        "gameData": data.get("gameData"),
    }
    
    message = WebSocketMessage(
        type=WebSocketMessageType.MATCH_STARTED,
        data=payload,
    )
    
    await _send_to_match_players(match_id, message)
    logger.info(f"[EventBridge] Match started: match_id={match_id}")


async def _handle_queue_player_joined(data: dict) -> None:
    """Propaga entrada de jogador na fila via WebSocket."""
    summoner_name = data.get("summonerName") or data.get("summoner_name")
    if not summoner_name:
        return
        
    # Notifica o próprio jogador (se conectado via WS)
    await ws_manager.send_to_summoner(
        summoner_name, 
        WebSocketMessage(
            type=WebSocketMessageType.QUEUE_PLAYER_JOINED,
            data={"summonerName": summoner_name, "position": data.get("position"), "queueSize": data.get("queueSize")}
        )
    )

async def _handle_queue_player_left(data: dict) -> None:
    """Propaga saída de jogador da fila via WebSocket."""
    summoner_name = data.get("summonerName") or data.get("summoner_name")
    if not summoner_name:
        return

    # Notifica o próprio jogador
    await ws_manager.send_to_summoner(
        summoner_name, 
        WebSocketMessage(
            type=WebSocketMessageType.QUEUE_PLAYER_LEFT,
            data={"summonerName": summoner_name}
        )
    )

async def _handle_queue_update(data: dict) -> None:
    """Propaga atualização geral da fila."""
    # O QueueBroadcastTask já envia via WS diretamente, mas se o evento vier de outro lugar:
    # Verificamos se quem disparou já tratou o WS (o QueueHandler dispara WS direto).
    # Como estamos migrando, o QueueServicer vai disparar este evento.
    # Para evitar duplicidade se o QueueBroadcastTask já estiver rodando e enviando,
    # precisamos de cuidado. Mas o QueueBroadcastTask usa "queue.status" no bus e envia WS direto.
    # O QueueServicer vai emitir "queue.queue_update" explicitamente para atualização imediata.
    
    # Se o data vier do QueueBroadcastTask (que usa queue.status), o formato é diferente?
    # QueueBroadcastTask emite "queue.status". Aqui subscrevemos "queue.queue_update".
    # Então não há conflito com o broadcast periódico.
    
    await ws_manager.broadcast_to_group(
        "queue",
        WebSocketMessage(
            type=WebSocketMessageType.QUEUE_UPDATE,
            data=data
        )
    )
