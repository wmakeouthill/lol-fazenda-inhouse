import logging
import asyncio
import time
import json
import grpc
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
        custom_session_id = request.custom_session_id if hasattr(request, 'custom_session_id') else None
        
        if not summoner_name:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, "Summoner name required")
            return

        logger.info(f"OpenEventStream started for {summoner_name} (session: {custom_session_id})")
        
        queue: asyncio.Queue = asyncio.Queue()
        await grpc_event_emitter.register_listener(
            summoner_name, 
            queue, 
            custom_session_id if custom_session_id else ""
        )
        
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
        """
        Confirma identidade do jogador usando token/dados do LCU.
        
        O token pode conter dados do LCU (puuid, gameName, tagLine) em JSON
        ou ser um token de validação simples.
        """
        summoner_name = request.summoner_name
        token = request.token
        
        if not summoner_name:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("Summoner name required")
            return session_pb2.ConfirmIdentityResponse(
                success=False,
                message="Summoner name required"
            )
        
        try:
            # Tenta parsear token como JSON (pode conter dados do LCU)
            token_data = None
            if token:
                try:
                    token_data = json.loads(token)
                except:
                    pass  # Token não é JSON, tratar como string simples
            
            # Validação básica - em produção, validar contra dados do LCU ou banco
            # Por enquanto, apenas confirma se temos summoner_name e token
            if not token:
                logger.warning(f"ConfirmIdentity sem token para {summoner_name}")
                return session_pb2.ConfirmIdentityResponse(
                    success=False,
                    message="Token required for identity confirmation"
                )
            
            logger.info(f"ConfirmIdentity request for {summoner_name} (token present: {bool(token)})")
            
            # TODO: Validar token contra dados do LCU ou banco de dados
            # Por enquanto, aceita se tiver token
            return session_pb2.ConfirmIdentityResponse(
                success=True,
                message="Identity confirmed"
            )
            
        except Exception as e:
            logger.error(f"Erro ao confirmar identidade: {e}", exc_info=True)
            context.set_code(grpc.StatusCode.INTERNAL)
            context.set_details(str(e))
            return session_pb2.ConfirmIdentityResponse(
                success=False,
                message=f"Error: {str(e)}"
            )
    
    async def GetActiveSessions(
        self,
        request: "session_pb2.GetActiveSessionsRequest",
        context
    ) -> "session_pb2.GetActiveSessionsResponse":
        """Retorna lista de sessões gRPC ativas."""
        try:
            sessions = grpc_event_emitter.get_active_sessions()
            
            # Converte para formato gRPC
            grpc_sessions = []
            for session in sessions:
                session_info = session_pb2.SessionInfo(
                    summoner_name=session["summoner_name"],
                    custom_session_id=session.get("custom_session_id") or "",
                    connected_at_ms=session.get("connected_at_ms", 0),
                    last_activity_ms=session.get("last_activity_ms", 0),
                )
                grpc_sessions.append(session_info)
            
            return session_pb2.GetActiveSessionsResponse(
                sessions=grpc_sessions,
                total_count=len(grpc_sessions)
            )
            
        except Exception as e:
            logger.error(f"Erro ao obter sessões ativas: {e}", exc_info=True)
            context.set_code(grpc.StatusCode.INTERNAL)
            context.set_details(str(e))
            return session_pb2.GetActiveSessionsResponse(
                sessions=[],
                total_count=0
            )
