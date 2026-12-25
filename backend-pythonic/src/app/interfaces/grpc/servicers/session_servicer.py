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

from app.interfaces.admin_access import deny_grpc_non_admin
from app.interfaces.grpc.errors import fail
from app.application.services.session_takeover_service import take_over_session
from app.interfaces.grpc.event_emitter import ACCOUNT_TAKEN, grpc_event_emitter
from app.interfaces.grpc.session_metadata import get_custom_session_id, lol_just_logged_in

logger = logging.getLogger(__name__)

CONTA_EM_OUTRO_PC = "Esta conta já está aberta em outro computador."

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
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, "Nome de invocador não informado")
            return
        if not custom_session_id:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, "Reabra o aplicativo: a sessão dele não foi enviada.")
            return

        logger.info(f"OpenEventStream started for {summoner_name} (session: {custom_session_id})")
        
        if grpc_event_emitter.held_elsewhere(summoner_name, custom_session_id):
            await context.abort(grpc.StatusCode.PERMISSION_DENIED, CONTA_EM_OUTRO_PC)
            return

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
                payload_json=json.dumps(
                    {
                        "summonerName": summoner_name,
                        "customSessionId": custom_session_id,
                        "targetCustomSessionId": custom_session_id,
                    }
                )
            )
            
            while True:
                # Espera por eventos da fila
                event = await queue.get()
                if event is ACCOUNT_TAKEN:
                    break
                yield event
                
        except asyncio.CancelledError:
            logger.info(f"OpenEventStream cancelled for {summoner_name}")
        except Exception as e:
            logger.error(f"Error in OpenEventStream for {summoner_name}: {e}")
            raise
        finally:
            await grpc_event_emitter.unregister_listener(
                summoner_name,
                queue,
                custom_session_id if custom_session_id else "",
            )

        # só o break acima chega aqui: a conta abriu em outro PC
        await context.abort(grpc.StatusCode.PERMISSION_DENIED, CONTA_EM_OUTRO_PC)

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
        custom_session_id = get_custom_session_id(context)
        
        if not summoner_name:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("Nome de invocador não informado")
            return session_pb2.ConfirmIdentityResponse(
                success=False,
                message="Nome de invocador não informado"
            )
        if not custom_session_id:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("Reabra o aplicativo: a sessão dele não foi enviada.")
            return session_pb2.ConfirmIdentityResponse(
                success=False,
                message="Reabra o aplicativo: a sessão dele não foi enviada.",
            )
        if token and token != custom_session_id:
            context.set_code(grpc.StatusCode.PERMISSION_DENIED)
            context.set_details("Esta sessão do app não confere.")
            return session_pb2.ConfirmIdentityResponse(
                success=False,
                message="Esta sessão do app não confere.",
            )
        
        try:
            # o token é a própria sessão do app (conferida acima); sem ele não confirma
            if not token:
                logger.warning(f"ConfirmIdentity sem token para {summoner_name}")
                return session_pb2.ConfirmIdentityResponse(
                    success=False,
                    message="Reabra o aplicativo: a sessão dele não foi enviada."
                )
            
            # sem a marca vale a lembrança de quem perdeu; a vaga na fila ou em partida
            # continua protegida pelo take_over_session nos dois casos
            if lol_just_logged_in(context):
                await grpc_event_emitter.lift_eviction(summoner_name, custom_session_id)

            # o app chama isto ao abrir: é aqui que o mesmo PC retoma a vaga (RF7)
            if grpc_event_emitter.held_elsewhere(
                summoner_name, custom_session_id
            ) or not await take_over_session(summoner_name, custom_session_id):
                logger.warning("ConfirmIdentity recusado (outra instalação): %s", summoner_name)
                context.set_code(grpc.StatusCode.PERMISSION_DENIED)
                context.set_details(CONTA_EM_OUTRO_PC)
                return session_pb2.ConfirmIdentityResponse(
                    success=False,
                    message=CONTA_EM_OUTRO_PC,
                )
            await grpc_event_emitter.claim_account(summoner_name, custom_session_id)

            logger.info("Identity confirmed for %s", summoner_name)
            return session_pb2.ConfirmIdentityResponse(
                success=True,
                message="Identity confirmed"
            )
            
        except Exception as e:
            logger.error(f"Erro ao confirmar identidade: {e}", exc_info=True)
            message = fail(context, e)
            return session_pb2.ConfirmIdentityResponse(
                success=False,
                message=message
            )
    
    async def GetActiveSessions(
        self,
        request: "session_pb2.GetActiveSessionsRequest",
        context
    ) -> "session_pb2.GetActiveSessionsResponse":
        """Retorna lista de sessões gRPC ativas (só para a lista de special users)."""
        if await deny_grpc_non_admin(context):
            return session_pb2.GetActiveSessionsResponse()
        try:
            sessions = grpc_event_emitter.get_active_sessions()
            
            # Converte para formato gRPC
            grpc_sessions = []
            for session in sessions:
                session_info = session_pb2.SessionInfo(
                    summoner_name=session["summoner_name"],
                    custom_session_id="",  # a sessão de cada um não vai para os outros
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
            fail(context, e)
            return session_pb2.GetActiveSessionsResponse(
                sessions=[],
                total_count=0
            )
