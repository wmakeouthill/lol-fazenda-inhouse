import asyncio
import json
import logging
import sys
import time
import weakref
from pathlib import Path
from typing import Dict, Set
from uuid import uuid4

from sqlalchemy import select

from app.domain.entities.account_owner import AccountOwner
from app.domain.names import normalize_identity
from app.domain.session_identity import installation_of, without_sessions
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

CRITICAL_EVENT_TYPES = {
    "match.found",
    "draft.draft_started",
    "game.started",
}
# todo aviso publicado está aqui, com quem vai aos apps e por quê (E279)
PUBLISHED_EVENTS = json.loads(Path(__file__).with_name("avisos.json").read_text("utf-8"))
TERMINAL_EVENT_TYPES = {
    "match.cancelled",
    "draft.cancelled",
    "game.cancelled",
    "game.ended",
}


# posto na fila de um canal, manda o servidor encerrá-lo (E284)
ACCOUNT_TAKEN = object()

# recém-ligado, o dono guardado ainda pode estar voltando: o app antigo leva até 2 minutos
CARENCIA_DO_DONO = 120.0


class GrpcEventEmitter:
    """
    Bridge entre event_bus e streams gRPC.
    Mantem filas de eventos para cada stream conectado e distribui eventos.
    """

    def __init__(self):
        self._listeners: Dict[str, Set[asyncio.Queue]] = {}
        self._summoner_sessions: Dict[str, Set[str]] = {}
        self._session_metadata: Dict[str, dict] = {}
        self._pending_critical_events: Dict[str, Dict[str, dict]] = {}
        self._evicted: Dict[str, Set[str]] = {}  # jogador -> PCs que perderam a conta (E284)
        self._owner: Dict[str, str] = {}  # jogador -> último PC que abriu a conta (E303)
        self._restored: Set[str] = set()  # lidos do banco, sem novo dono desde então (E357)
        self._grace_until = 0.0
        self._saving = asyncio.Lock()
        self._lock = asyncio.Lock()
        # uma trava por partida; some sozinha quando ninguém a segura nem espera
        self._vez: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()
        self._subscribed_events = False

    async def register_listener(
        self,
        summoner_name: str,
        queue: asyncio.Queue,
        custom_session_id: str = "",
    ):
        """Registra um novo listener (stream) usando custom_session_id como chave."""
        session_id = self._normalize_session_id(custom_session_id)
        if not session_id:
            raise ValueError("custom_session_id required for gRPC listener")

        summoner_key = self._normalize_summoner_key(summoner_name)
        pending_events: list[object] = []
        async with self._lock:
            if session_id not in self._listeners:
                self._listeners[session_id] = set()
            self._listeners[session_id].add(queue)
            self._summoner_sessions.setdefault(summoner_key, set()).add(session_id)
            self._session_metadata[session_id] = {
                "summoner_name": summoner_name,
                "custom_session_id": custom_session_id,
                "connected_at_ms": int(time.time() * 1000),
                "last_activity_ms": int(time.time() * 1000),
            }
            pending_events = [
                entry["event"]
                for entry in self._pending_critical_events.get(session_id, {}).values()
            ]

        for pending_event in pending_events:
            try:
                queue.put_nowait(pending_event)
            except asyncio.QueueFull:
                await queue.put(pending_event)

        logger.info(
            "gRPC Listener registered for %s (session=%s)",
            summoner_name,
            custom_session_id,
        )

    async def unregister_listener(
        self,
        summoner_name: str,
        queue: asyncio.Queue,
        custom_session_id: str = "",
    ):
        """Remove um listener."""
        session_id = self._normalize_session_id(custom_session_id)
        async with self._lock:
            if not session_id:
                session_id = self._find_session_by_queue_locked(summoner_name, queue)
            if session_id and session_id in self._listeners:
                self._listeners[session_id].discard(queue)
                if not self._listeners[session_id]:
                    del self._listeners[session_id]
                    metadata = self._session_metadata.pop(session_id, {})
                    summoner_key = self._normalize_summoner_key(
                        metadata.get("summoner_name") or summoner_name,
                    )
                    sessions = self._summoner_sessions.get(summoner_key)
                    if sessions:
                        sessions.discard(session_id)
                        if not sessions:
                            self._summoner_sessions.pop(summoner_key, None)

        logger.info(
            "gRPC Listener unregistered for %s (session=%s)",
            summoner_name,
            custom_session_id,
        )

    async def claim_account(self, summoner_name: str, custom_session_id: str):
        """A conta passou para este PC: encerra os canais dela nos outros (E284)."""
        installation = installation_of(custom_session_id)
        if not installation:
            return
        summoner_key = self._normalize_summoner_key(summoner_name)
        async with self._lock:
            evicted = self._evicted.setdefault(summoner_key, set())
            # o dono anterior é lembrado mesmo sem canal aberto agora (rede caída)
            previous = self._owner.get(summoner_key)
            if previous:
                evicted.add(previous)
            self._owner[summoner_key] = installation
            self._restored.discard(summoner_key)
            evicted.discard(installation)
            for session_id in self._summoner_sessions.get(summoner_key, set()):
                theirs = installation_of(session_id)
                if theirs and theirs != installation:
                    evicted.add(theirs)
                    for queue in self._listeners.get(session_id, ()):
                        queue.put_nowait(ACCOUNT_TAKEN)
        await self._save_owner(summoner_key)

    async def lift_eviction(self, summoner_name: str, custom_session_id: str) -> None:
        """O LoL acabou de entrar na conta neste PC: ele deixa de ser o abandonado (E293)."""
        summoner_key = self._normalize_summoner_key(summoner_name)
        evicted = self._evicted.get(summoner_key, set())
        if installation_of(custom_session_id) in evicted:
            evicted.discard(installation_of(custom_session_id))
            await self._save_owner(summoner_key)

    async def load_owners(self) -> None:
        """Na subida: quem tinha cada conta antes de o servidor parar (E357)."""
        async with AsyncSessionLocal() as session:
            saved = (await session.execute(select(AccountOwner))).scalars().all()
        for row in saved:
            self._owner[row.summoner_key] = row.owner
            self._evicted[row.summoner_key] = set(row.evicted)
            self._restored.add(row.summoner_key)
        self._grace_until = time.monotonic() + CARENCIA_DO_DONO

    async def _save_owner(self, summoner_key: str) -> None:
        async with self._saving:  # o que se grava é o estado de agora, na ordem em que mudou
            owner = self._owner.get(summoner_key)
            if not owner:
                return
            async with AsyncSessionLocal() as session:
                await session.merge(AccountOwner(
                    summoner_key=summoner_key,
                    owner=owner,
                    evicted=sorted(self._evicted.get(summoner_key, ())),
                ))
                await session.commit()

    def held_elsewhere(self, summoner_name: str, custom_session_id: str) -> bool:
        """Este PC perdeu a conta e quem a tomou segue conectado: não toma de volta."""
        installation = installation_of(custom_session_id)
        summoner_key = self._normalize_summoner_key(summoner_name)
        if installation not in self._evicted.get(summoner_key, ()):
            return False
        if summoner_key in self._restored and time.monotonic() < self._grace_until:
            return True
        return any(
            installation_of(session_id) not in ("", installation)
            for session_id in self._summoner_sessions.get(summoner_key, ())
        )

    def subscribe_to_event_bus(self):
        """Inscreve nos eventos do event_bus (executado na inicializacao)."""
        if self._subscribed_events:
            return

        events = [nome for nome, destino in PUBLISHED_EVENTS.items() if destino["apps"]]

        for event_type in events:
            event_bus.subscribe(event_type, self._create_handler(event_type))

        self._subscribed_events = True
        logger.info("GrpcEventEmitter subscribed to event_bus")

    def _create_handler(self, event_type: str):
        async def handler(data: dict):
            await self.emit(event_type, data)

        return handler

    async def emit(self, event_type: str, payload: dict):
        """
        Emite evento para os streams apropriados.

        Os avisos de uma partida entram nas filas na ordem em que foram publicados: completar
        um deles consulta o banco, e sem a vez o seguinte passava à frente.
        """
        partida = str((payload or {}).get("match_id") or (payload or {}).get("matchId") or "")
        vez = self._vez.get(partida)
        if vez is None:
            vez = self._vez[partida] = asyncio.Lock()
        async with vez:
            await self._entregar(event_type, payload)

    async def _entregar(self, event_type: str, payload: dict):
        normalized_event_type, normalized_payload = await self._normalize_event(
            event_type,
            payload,
        )
        session_recipients = self._resolve_session_recipients(normalized_payload)
        match_id = normalized_payload.get("match_id") or normalized_payload.get("matchId")
        if not session_recipients:
            if normalized_event_type in TERMINAL_EVENT_TYPES and match_id is not None:
                async with self._lock:
                    self._clear_pending_critical_events_locked(int(match_id))
            logger.debug(
                "Dropping gRPC event without customSessionIds: %s match=%s",
                normalized_event_type,
                match_id,
            )
            return

        now_ms = int(time.time() * 1000)
        gateway_event = gateway_pb2.GatewayEvent(
            event_type=normalized_event_type,
            timestamp_ms=now_ms,
            message_id=str(uuid4()),
            # as sessões só escolhem quem recebe; não vão no conteúdo
            payload_json=json.dumps(without_sessions(normalized_payload), default=str),
            match_id=int(match_id) if str(match_id or "").isdigit() else None,
        )

        target_queues: list[asyncio.Queue] = []
        async with self._lock:
            self._track_pending_critical_event_locked(
                recipients=session_recipients,
                event_type=normalized_event_type,
                match_id=match_id,
                gateway_event=gateway_event,
            )
            for session_id in session_recipients:
                if session_id not in self._listeners:
                    continue

                if session_id in self._session_metadata:
                    self._session_metadata[session_id]["last_activity_ms"] = now_ms

                for queue in self._listeners[session_id]:
                    target_queues.append(queue)

        for queue in target_queues:
            try:
                queue.put_nowait(gateway_event)
            except asyncio.QueueFull:
                await queue.put(gateway_event)

    async def acknowledge_critical_event(
        self,
        custom_session_id: str,
        event_type: str,
        match_id: int,
    ) -> bool:
        """Confirma consumo do evento critico no cliente Electron."""
        pending_key = self._build_pending_match_key(match_id)
        async with self._lock:
            session_id = self._normalize_session_id(custom_session_id)
            if not session_id:
                return False

            pending_events = self._pending_critical_events.get(session_id)
            if not pending_events:
                return False

            pending_entry = pending_events.get(pending_key)
            if not pending_entry or pending_entry.get("event_type") != event_type:
                return False

            pending_events.pop(pending_key, None)
            if not pending_events:
                self._pending_critical_events.pop(session_id, None)

            return True

    def player_of_session(self, custom_session_id) -> str:
        """O jogador ligado a esta sessão agora; vazio se ela não está conectada."""
        session_id = self._normalize_session_id(custom_session_id)
        if not self._listeners.get(session_id):
            return ""
        return (self._session_metadata.get(session_id) or {}).get("summoner_name") or ""

    def get_active_sessions(self) -> list[dict]:
        """Retorna lista de sessoes ativas."""
        now_ms = int(time.time() * 1000)
        sessions = []
        for session_id, metadata in self._session_metadata.items():
            if session_id in self._listeners and self._listeners[session_id]:
                sessions.append(
                    {
                        "summoner_name": metadata.get("summoner_name") or "",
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
        elif event_type == "match.cancelled":
            normalized_payload = await self._attach_acceptance_recipients(normalized_payload)
        elif event_type in {"draft.cancelled", "game.cancelled"}:
            normalized_payload = await self._attach_match_recipients(normalized_payload)
        elif event_type in {
            "match_vote_progress",
            "match_vote_update",
            "match_linked",
        }:
            normalized_payload = await self._attach_match_recipients(normalized_payload)
        elif event_type.startswith("discord.spectator_"):
            # sem isto o aviso saía sem sessão e era descartado: a lista de ninguém atualizava
            normalized_payload = await self._attach_match_recipients(
                normalized_payload, with_draft=False
            )
        elif event_type.startswith("draft.") or event_type in {
            "game.started",
            "game.ended",
            "game.lp_update",
            "game.timeout",
        }:
            # o tique de 1s não leva o draft junto: a tela só usa o tempo
            normalized_payload = await self._attach_match_recipients(
                normalized_payload, with_draft=event_type != "draft.timer"
            )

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
        enriched_payload.setdefault(
            "customSessionIds",
            sorted(self._extract_custom_session_ids(enriched_payload)),
        )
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
            "customSessionIds": list(state.player_session_ids.values()),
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
        custom_session_ids = list(state.player_session_ids.values())
        normalized_payload = dict(payload)
        normalized_payload.setdefault("match_id", match_id)
        normalized_payload.setdefault("matchId", match_id)
        normalized_payload.setdefault("players", recipients)
        normalized_payload.setdefault("recipients", recipients)
        normalized_payload.setdefault("customSessionIds", custom_session_ids)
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

    async def _attach_match_recipients(self, payload: dict, with_draft: bool = True) -> dict:
        """Enriquece eventos de match/draft/game com jogadores persistidos."""
        if self._resolve_session_recipients(payload):
            return payload

        match_id = payload.get("match_id") or payload.get("matchId")
        if match_id is None:
            return payload

        try:
            normalized_match_id = int(match_id)
        except (TypeError, ValueError):
            return payload

        async with AsyncSessionLocal() as session:
            match_repo = SQLAlchemyMatchRepository(session)
            match = await match_repo.get_by_id(normalized_match_id)
            if not match:
                return payload

        recipients = list(match.all_players)
        normalized_payload = dict(payload)
        normalized_payload.setdefault("match_id", match_id)
        normalized_payload.setdefault("matchId", match_id)
        normalized_payload.setdefault("players", recipients)
        normalized_payload.setdefault("recipients", recipients)
        normalized_payload.setdefault("team1", list(match.team1_players))
        normalized_payload.setdefault("team2", list(match.team2_players))
        custom_session_ids = self._extract_custom_session_ids(match.participants_data)
        if isinstance(match.pick_ban_data, dict):
            custom_session_ids.update(self._extract_custom_session_ids(match.pick_ban_data))
        if with_draft and isinstance(match.pick_ban_data, dict):
            normalized_payload.setdefault("teams", match.pick_ban_data.get("teams"))
            normalized_payload.setdefault("pickBanData", match.pick_ban_data)
        normalized_payload.setdefault("customSessionIds", sorted(custom_session_ids))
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

    def _resolve_session_recipients(self, payload: dict) -> set[str]:
        return {
            self._normalize_session_id(session_id)
            for session_id in self._extract_custom_session_ids(payload)
            if self._normalize_session_id(session_id)
        }

    def _extract_custom_session_ids(self, value) -> set[str]:
        session_ids: set[str] = set()

        if isinstance(value, dict):
            for key, nested_value in value.items():
                if key in {
                    "customSessionId",
                    "custom_session_id",
                    "targetCustomSessionId",
                    "target_custom_session_id",
                }:
                    normalized = self._normalize_session_id(nested_value)
                    if normalized:
                        session_ids.add(normalized)
                    continue

                if key in {
                    "customSessionIds",
                    "custom_session_ids",
                    "targetCustomSessionIds",
                    "target_custom_session_ids",
                } and isinstance(nested_value, list):
                    for item in nested_value:
                        normalized = self._normalize_session_id(item)
                        if normalized:
                            session_ids.add(normalized)
                    continue

                session_ids.update(self._extract_custom_session_ids(nested_value))
        elif isinstance(value, list):
            for item in value:
                session_ids.update(self._extract_custom_session_ids(item))

        return session_ids

    def _find_session_by_queue_locked(
        self,
        summoner_name: str,
        queue: asyncio.Queue,
    ) -> str:
        summoner_key = self._normalize_summoner_key(summoner_name)
        for session_id in self._summoner_sessions.get(summoner_key, set()):
            if queue in self._listeners.get(session_id, set()):
                return session_id
        return ""

    @staticmethod
    def _normalize_session_id(value) -> str:
        return str(value or "").strip()

    @staticmethod
    def _normalize_summoner_key(value: str) -> str:
        return normalize_identity(value)

    def _track_pending_critical_event_locked(
        self,
        *,
        recipients: set[str],
        event_type: str,
        match_id,
        gateway_event,
    ) -> None:
        if match_id is None:
            return

        try:
            normalized_match_id = int(match_id)
        except (TypeError, ValueError):
            return

        if event_type in TERMINAL_EVENT_TYPES:
            self._clear_pending_critical_events_locked(normalized_match_id)
            return

        if event_type not in CRITICAL_EVENT_TYPES:
            return

        pending_key = self._build_pending_match_key(normalized_match_id)
        for summoner_name in recipients:
            if not summoner_name:
                continue
            self._pending_critical_events.setdefault(summoner_name, {})[pending_key] = {
                "event_type": event_type,
                "match_id": normalized_match_id,
                "event": gateway_event,
            }

    def _clear_pending_critical_events_locked(self, match_id: int) -> None:
        pending_key = self._build_pending_match_key(match_id)
        empty_summoners = []
        for summoner_name, pending_events in self._pending_critical_events.items():
            pending_events.pop(pending_key, None)
            if not pending_events:
                empty_summoners.append(summoner_name)

        for summoner_name in empty_summoners:
            self._pending_critical_events.pop(summoner_name, None)

    def _build_pending_match_key(self, match_id: int) -> str:
        return f"match:{int(match_id)}"


grpc_event_emitter = GrpcEventEmitter()
