import asyncio
import json
import logging
import sys
import time
from pathlib import Path
from typing import Dict, Optional, Set
from uuid import uuid4

from app.infrastructure.cache.concurrency import event_bus
from app.infrastructure.cache.state_manager import state_manager
from app.infrastructure.database.session import AsyncSessionLocal
from app.infrastructure.repositories.match_repository_impl import SQLAlchemyMatchRepository
from app.infrastructure.repositories.player_repository_impl import SQLAlchemyPlayerRepository

# Adiciona gerados ao path
generated_dir = Path(__file__).parent / "generated"
if str(generated_dir) not in sys.path:
    sys.path.append(str(generated_dir))

# Try implementation to avoid errors before compilation
try:
    from app.domain.schemas.unified_match_data_mapper import UnifiedMatchDataMapper
    from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import gateway_pb2
except ImportError:
    pass

logger = logging.getLogger(__name__)


class GrpcEventEmitter:
    """
    Bridge entre event_bus e streams gRPC.
    Mantem filas de eventos para cada stream conectado e distribui eventos.
    """

    def __init__(self):
        self._listeners: Dict[str, Set[asyncio.Queue]] = {}
        self._session_metadata: Dict[str, dict] = {}
        self._lock = asyncio.Lock()
        self._subscribed_events = False

    async def register_listener(
        self,
        summoner_name: str,
        queue: asyncio.Queue,
        custom_session_id: str = "",
    ):
        """Registra um novo listener (stream) para um summoner."""
        async with self._lock:
            if summoner_name not in self._listeners:
                self._listeners[summoner_name] = set()
            self._listeners[summoner_name].add(queue)
            self._session_metadata[summoner_name] = {
                "custom_session_id": custom_session_id,
                "connected_at_ms": int(time.time() * 1000),
                "last_activity_ms": int(time.time() * 1000),
            }

        logger.info("gRPC Listener registered for %s", summoner_name)

    async def unregister_listener(self, summoner_name: str, queue: asyncio.Queue):
        """Remove um listener."""
        async with self._lock:
            if summoner_name in self._listeners:
                self._listeners[summoner_name].discard(queue)
                if not self._listeners[summoner_name]:
                    del self._listeners[summoner_name]

        logger.info("gRPC Listener unregistered for %s", summoner_name)

    def subscribe_to_event_bus(self):
        """Inscreve nos eventos do event_bus (executado na inicializacao)."""
        if self._subscribed_events:
            return

        events = [
            # Match / acceptance
            "match.found",
            "match.acceptance_timer",
            "match.player_accepted",
            "match.player_declined",
            "match.acceptance_progress",
            "match.all_accepted",
            "match.cancelled",
            "match.started",
            "match.vote_cast",
            "match.vote_result",
            "match_vote_progress",
            "match_vote_update",
            "match_linked",
            # Draft
            "draft.draft_started",
            "draft.draft_action",
            "draft.draft_completed",
            "draft.timer",
            "draft.confirmation_update",
            "draft.confirmed",
            "draft.cancelled",
            "draft.pick",
            "draft.ban",
            # Queue
            "queue.queue_update",
            "queue.player_joined",
            "queue.player_left",
            "queue.pop",
            # Game
            "game.started",
            "game.ended",
            "game.stats_update",
            "game.lp_update",
            "game.loading",
            # LCU
            "lcu.request",
            "lcu.connected",
            "lcu.disconnected",
        ]

        for event_type in events:
            event_bus.subscribe(event_type, self._create_handler(event_type))

        self._subscribed_events = True
        logger.info("GrpcEventEmitter subscribed to event_bus")

    def _create_handler(self, event_type: str):
        async def handler(data: dict):
            await self.emit(event_type, data)

        return handler

    async def emit(self, event_type: str, payload: dict):
        """Emite evento para os streams apropriados."""
        normalized_event_type, normalized_payload = await self._normalize_event(
            event_type,
            payload,
        )
        recipients = self._resolve_recipients(normalized_payload)
        if not recipients:
            return

        match_id = normalized_payload.get("match_id") or normalized_payload.get("matchId")
        now_ms = int(time.time() * 1000)
        gateway_event = gateway_pb2.GatewayEvent(
            event_type=normalized_event_type,
            timestamp_ms=now_ms,
            message_id=str(uuid4()),
            payload_json=json.dumps(normalized_payload, default=str),
            match_id=int(match_id) if str(match_id or "").isdigit() else None,
        )

        target_queues: list[asyncio.Queue] = []
        async with self._lock:
            for summoner in recipients:
                if summoner not in self._listeners:
                    continue

                if summoner in self._session_metadata:
                    self._session_metadata[summoner]["last_activity_ms"] = now_ms

                for queue in self._listeners[summoner]:
                    target_queues.append(queue)

        for queue in target_queues:
            try:
                queue.put_nowait(gateway_event)
            except asyncio.QueueFull:
                await queue.put(gateway_event)

    def get_active_sessions(self) -> list[dict]:
        """Retorna lista de sessoes ativas."""
        now_ms = int(time.time() * 1000)
        sessions = []
        for summoner_name, metadata in self._session_metadata.items():
            if summoner_name in self._listeners and self._listeners[summoner_name]:
                sessions.append(
                    {
                        "summoner_name": summoner_name,
                        "custom_session_id": metadata.get("custom_session_id"),
                        "connected_at_ms": metadata.get("connected_at_ms", now_ms),
                        "last_activity_ms": metadata.get("last_activity_ms", now_ms),
                    }
                )
        return sessions

    async def _normalize_event(
        self,
        event_type: str,
        payload: dict,
    ) -> tuple[str, dict]:
        normalized_payload = dict(payload or {})

        if event_type == "match.found":
            normalized_payload = await self._enrich_match_found_payload(normalized_payload)
        elif event_type in {"match.player_accepted", "match.player_declined"}:
            normalized_payload = await self._build_acceptance_progress_payload(
                normalized_payload,
                source_event=event_type,
            )
            event_type = "match.acceptance_progress"
        elif event_type == "match.acceptance_timer":
            normalized_payload = await self._attach_acceptance_recipients(normalized_payload)
            match_id = normalized_payload.get("match_id") or normalized_payload.get("matchId")
            normalized_payload.setdefault("match_id", match_id)
            normalized_payload.setdefault("matchId", match_id)
            if "seconds" in normalized_payload:
                normalized_payload.setdefault(
                    "secondsRemaining",
                    normalized_payload["seconds"],
                )
                normalized_payload.setdefault(
                    "timeRemaining",
                    normalized_payload["seconds"],
                )
        elif event_type in {"match.all_accepted", "match.cancelled"}:
            normalized_payload = await self._attach_acceptance_recipients(normalized_payload)

        return event_type, normalized_payload

    async def _enrich_match_found_payload(self, payload: dict) -> dict:
        match_id = payload.get("match_id") or payload.get("matchId")
        recipients = self._resolve_recipients(payload)
        timeout_seconds = payload.get("timeoutSeconds") or payload.get("timeout_seconds")

        if match_id is None:
            return payload

        normalized_payload = dict(payload)
        if (
            isinstance(normalized_payload.get("teams"), dict)
            and isinstance(normalized_payload.get("team1"), list)
            and isinstance(normalized_payload.get("team2"), list)
        ):
            normalized_payload.setdefault("recipients", sorted(recipients))
            normalized_payload.setdefault("players", sorted(recipients))
            normalized_payload.setdefault("matchId", match_id)
            normalized_payload.setdefault("timeoutSeconds", timeout_seconds)
            return normalized_payload

        async with AsyncSessionLocal() as session:
            match_repo = SQLAlchemyMatchRepository(session)
            player_repo = SQLAlchemyPlayerRepository(session)
            match = await match_repo.get_by_id(int(match_id))
            if not match:
                return normalized_payload

            pick_ban_data = match.pick_ban_data
            if not pick_ban_data:
                team1_entities = [
                    player
                    for player in await asyncio.gather(
                        *[
                            player_repo.get_by_summoner_name(name)
                            for name in match.team1_players
                        ]
                    )
                    if player
                ]
                team2_entities = [
                    player
                    for player in await asyncio.gather(
                        *[
                            player_repo.get_by_summoner_name(name)
                            for name in match.team2_players
                        ]
                    )
                    if player
                ]
                unified_match = UnifiedMatchDataMapper.to_unified_dto(
                    match,
                    team1_entities,
                    team2_entities,
                    phase="match_found",
                )
                pick_ban_data = unified_match.to_json_dict()
                UnifiedMatchDataMapper._add_legacy_team_arrays(pick_ban_data)

        if not isinstance(pick_ban_data, dict):
            return normalized_payload

        enriched_payload = dict(pick_ban_data)
        for key, value in normalized_payload.items():
            if value is not None:
                enriched_payload[key] = value

        final_recipients = recipients or set(match.team1_players + match.team2_players)
        enriched_payload.setdefault("match_id", match_id)
        enriched_payload.setdefault("matchId", match_id)
        enriched_payload.setdefault("phase", "match_found")
        enriched_payload.setdefault("status", "match_found")
        if timeout_seconds is not None:
            enriched_payload.setdefault("timeout_seconds", timeout_seconds)
            enriched_payload.setdefault("timeoutSeconds", timeout_seconds)
        enriched_payload.setdefault("acceptedCount", 0)
        enriched_payload.setdefault("totalPlayers", len(final_recipients) or 10)
        enriched_payload["recipients"] = sorted(final_recipients)
        enriched_payload.setdefault("players", sorted(final_recipients))
        return enriched_payload

    async def _build_acceptance_progress_payload(
        self,
        payload: dict,
        *,
        source_event: str,
    ) -> dict:
        match_id = payload.get("match_id") or payload.get("matchId")
        if match_id is None:
            return payload

        state = await state_manager.get_acceptance_state(int(match_id))
        if state is None:
            return payload

        summoner_name = payload.get("summoner_name") or payload.get("summonerName")
        progress_payload = {
            "match_id": match_id,
            "matchId": match_id,
            "acceptedPlayers": [
                name for name, accepted in state.players.items() if accepted is True
            ],
            "pendingPlayers": [
                name for name, accepted in state.players.items() if accepted is None
            ],
            "acceptedCount": sum(
                1 for accepted in state.players.values() if accepted is True
            ),
            "totalPlayers": len(state.players),
            "allAccepted": state.all_accepted,
            "recipients": list(state.players.keys()),
        }
        if source_event == "match.player_accepted" and summoner_name:
            progress_payload["lastAccepted"] = summoner_name
        if source_event == "match.player_declined" and summoner_name:
            progress_payload["declinedBy"] = summoner_name
        return progress_payload

    async def _attach_acceptance_recipients(self, payload: dict) -> dict:
        """Enriquece eventos de acceptance com os jogadores da sessao ativa."""
        match_id = payload.get("match_id") or payload.get("matchId")
        if match_id is None:
            return payload

        state = await state_manager.get_acceptance_state(int(match_id))
        if state is None:
            return payload

        recipients = list(state.players.keys())
        normalized_payload = dict(payload)
        normalized_payload.setdefault("match_id", match_id)
        normalized_payload.setdefault("matchId", match_id)
        normalized_payload.setdefault("players", recipients)
        normalized_payload.setdefault("recipients", recipients)
        normalized_payload.setdefault(
            "acceptedPlayers",
            [name for name, accepted in state.players.items() if accepted is True],
        )
        normalized_payload.setdefault(
            "pendingPlayers",
            [name for name, accepted in state.players.items() if accepted is None],
        )
        normalized_payload.setdefault(
            "acceptedCount",
            sum(1 for accepted in state.players.values() if accepted is True),
        )
        normalized_payload.setdefault("totalPlayers", len(recipients))
        normalized_payload.setdefault("allAccepted", state.all_accepted)
        return normalized_payload

    def _resolve_recipients(self, payload: dict) -> set[str]:
        recipients: set[str] = set()

        target_summoner = payload.get("summoner_name") or payload.get("summonerName")
        if target_summoner:
            recipients.add(target_summoner)

        for key in ("players", "recipients"):
            values = payload.get(key)
            if isinstance(values, list):
                recipients.update(
                    value for value in values if isinstance(value, str) and value
                )

        return recipients


grpc_event_emitter = GrpcEventEmitter()
