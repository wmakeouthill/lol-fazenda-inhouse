import logging
import asyncio
import time
import sys
from pathlib import Path
from typing import AsyncIterable

# Setup imports path
# Assumindo que este arquivo está em src/app/interfaces/grpc/servicers/
generated_dir = Path(__file__).parent.parent / "generated"
if str(generated_dir) not in sys.path:
    sys.path.append(str(generated_dir))

try:
    from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import session_pb2, session_pb2_grpc, gateway_pb2
except ImportError:
    pass

from app.interfaces.grpc.event_emitter import grpc_event_emitter

logger = logging.getLogger(__name__)

class SessionServicer(session_pb2_grpc.SessionServiceServicer):
    async def OpenEventStream(
        self, 
        request: "session_pb2.OpenEventStreamRequest", 
        context
    ) -> AsyncIterable["gateway_pb2.GatewayEvent"]:
        """
        Abre um stream de eventos para o summoner.
        """
        summoner_name = request.summoner_name
        if not summoner_name:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, "Summoner name required")
            return

        logger.info(f"OpenEventStream started for {summoner_name}")
        
        queue = asyncio.Queue()
        await grpc_event_emitter.register_listener(summoner_name, queue)
        
        try:
            # Envia evento de conexão estabelecida
            yield gateway_pb2.GatewayEvent(
                event_type="CONNECTED",
                timestamp_ms=int(time.time() * 1000),
                message_id="init",
                payload_json=f'{{"summonerName": "{summoner_name}"}}'
            )
            
            while True:
                # Espera por eventos da fila
                event = await queue.get()
                yield event
                
        except asyncio.CancelledError:
            logger.info(f"OpenEventStream cancelled for {summoner_name}")
        except Exception as e:
            logger.error(f"Error in OpenEventStream for {summoner_name}: {e}")
            raise
        finally:
            await grpc_event_emitter.unregister_listener(summoner_name, queue)

    async def Heartbeat(
        self, 
        request: "session_pb2.HeartbeatRequest", 
        context
    ) -> "session_pb2.HeartbeatResponse":
        return session_pb2.HeartbeatResponse(
            server_timestamp_ms=int(time.time() * 1000),
            pong=True
        )

    async def ConfirmIdentity(
        self, 
        request: "session_pb2.ConfirmIdentityRequest", 
        context
    ) -> "session_pb2.ConfirmIdentityResponse":
        # Implementação básica para fase 1
        logger.info(f"ConfirmIdentity request for {request.summoner_name}")
        return session_pb2.ConfirmIdentityResponse(
            success=True,
            message="Identity confirmed (mock)"
        )
