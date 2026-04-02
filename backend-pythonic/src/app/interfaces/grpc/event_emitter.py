import logging
import asyncio
import json
from typing import Dict, Set
from pathlib import Path
import sys

# Adiciona gerados ao path
generated_dir = Path(__file__).parent / "generated"
if str(generated_dir) not in sys.path:
    sys.path.append(str(generated_dir))

from app.infrastructure.cache.concurrency import event_bus

# Try implementation to avoid errors before compilation
try:
    from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import gateway_pb2
except ImportError:
    pass

logger = logging.getLogger(__name__)

class GrpcEventEmitter:
    """
    Bridge entre event_bus e streams gRPC.
    Mantém filas de eventos para cada stream conectado e distribui eventos.
    """
    
    def __init__(self):
        # summoner_name -> Set[asyncio.Queue]
        self._listeners: Dict[str, Set[asyncio.Queue]] = {}
        # summoner_name -> dict com metadados da sessão
        self._session_metadata: Dict[str, dict] = {}
        self._lock = asyncio.Lock()
        self._subscribed_events = False

    async def register_listener(self, summoner_name: str, queue: asyncio.Queue, custom_session_id: str = ""):
        """Registra um novo listener (stream) para um summoner."""
        import time
        async with self._lock:
            if summoner_name not in self._listeners:
                self._listeners[summoner_name] = set()
            self._listeners[summoner_name].add(queue)
            
            # Armazena metadados da sessão
            self._session_metadata[summoner_name] = {
                "custom_session_id": custom_session_id,
                "connected_at_ms": int(time.time() * 1000),
                "last_activity_ms": int(time.time() * 1000),
            }
            
        logger.info(f"gRPC Listener registered for {summoner_name}")

    async def unregister_listener(self, summoner_name: str, queue: asyncio.Queue):
        """Remove um listener."""
        async with self._lock:
            if summoner_name in self._listeners:
                self._listeners[summoner_name].discard(queue)
                if not self._listeners[summoner_name]:
                    del self._listeners[summoner_name]
        
        logger.info(f"gRPC Listener unregistered for {summoner_name}")

    def subscribe_to_event_bus(self):
        """Inscreve nos eventos do event_bus (executado na inicialização)."""
        if self._subscribed_events:
            return

        # Lista de eventos para monitorar (os mesmos do WebSocket)
        events = [
            # Match
            # IMPORTANTE: o serviço de aceitação publica "match.found"
            # e o frontend espera "match_found". O Electron faz o mapeamento
            # via GRPC_EVENT_MAPPING, então aqui precisamos assinar o nome
            # exato publicado no event_bus.
            "match.found",
            "match.acceptance_timer", "match.acceptance_progress", 
            "match.all_accepted", "match.cancelled", "match.started", 
            "match.vote_cast", "match.vote_result",
            "match_vote_progress", "match_vote_update", "match_linked",
            
            # Draft
            "draft.draft_started", "draft.timer", "draft.draft_update", 
            "draft.draft_updated", "draft.turn", "draft.confirmation_update", 
            "draft.confirmed", "draft.cancelled", "draft.pick", "draft.ban",
            
            # Queue
            "queue.queue_update", "queue.player_joined", "queue.player_left", "queue.pop",
            
            # Game
            "game.started", "game.ended", "game.stats_update", "game.lp_update",
            "game.loading",
            
            # LCU
            "lcu.request", "lcu.connected", "lcu.disconnected"
        ]
        
        for event_type in events:
            # Cria um handler específico par cada tipo de evento para capturar o event_type no closure
            handler = self._create_handler(event_type)
            event_bus.subscribe(event_type, handler)
            
        self._subscribed_events = True
        logger.info("GrpcEventEmitter subscribed to event_bus")

    def _create_handler(self, event_type: str):
        """Cria um handler que captura o event_type."""
        async def handler(data: dict):
            await self.emit(event_type, data)
        return handler

    async def emit(self, event_type: str, payload: dict):
        """Emite evento para os streams apropriados."""
        # 1. Identificar destinatários
        # Tenta pegar 'summoner_name' ou 'summonerName'
        target_summoner = payload.get("summoner_name") or payload.get("summonerName")
        
        # Tenta pegar lista de jogadores se for match/broadcast
        # (Isso exigiria acesso a repositórios ou cache, similar ao event_bridge)
        # O event_bridge faz consultas ao banco/cache.
        # PARA FASE 1: Vamos focar em enviar se tiver summoner_name explícito
        # ou se o payload tiver uma lista 'players' ou 'summoners'.
        
        recipients = set()
        if target_summoner:
            recipients.add(target_summoner)
            
        if "players" in payload and isinstance(payload["players"], list):
            recipients.update(payload["players"])
            
        if "recipients" in payload and isinstance(payload["recipients"], list):
            recipients.update(payload["recipients"])
            
        # TODO: Implementar lógica completa de broadcast por match_id (consultar cache)
        # Por enquanto, assume que quem publica o evento já enriquece com destinatários
        # ou implementaremos a consulta ao StateManager aqui também.
        
        # Converte payload para JSON string
        try:
            payload_json = json.dumps(payload)
        except:
            payload_json = "{}"
            
        match_id = payload.get("match_id") or payload.get("matchId")
        
        gateway_event = gateway_pb2.GatewayEvent(
            event_type=event_type,
            timestamp_ms=0, # TODO
            message_id="", # TODO
            payload_json=payload_json,
            match_id=int(match_id) if match_id else None
        )
        
        async with self._lock:
            import time
            for summoner in recipients:
                if summoner in self._listeners:
                    # Atualiza última atividade
                    if summoner in self._session_metadata:
                        self._session_metadata[summoner]["last_activity_ms"] = int(time.time() * 1000)
                    
                    for queue in self._listeners[summoner]:
                        await queue.put(gateway_event)
    
    def get_active_sessions(self) -> list[dict]:
        """Retorna lista de sessões ativas."""
        import time
        sessions = []
        for summoner_name, metadata in self._session_metadata.items():
            if summoner_name in self._listeners and self._listeners[summoner_name]:
                sessions.append({
                    "summoner_name": summoner_name,
                    "custom_session_id": metadata.get("custom_session_id"),
                    "connected_at_ms": metadata.get("connected_at_ms", int(time.time() * 1000)),
                    "last_activity_ms": metadata.get("last_activity_ms", int(time.time() * 1000)),
                })
        return sessions

# Singleton
grpc_event_emitter = GrpcEventEmitter()
