import logging
import grpc
from concurrent import futures
from app.infrastructure.config.settings import settings

import sys
from pathlib import Path

# Adiciona o diretório de código gerado ao path para resolver imports absolutos do Protobuf
generated_dir = Path(__file__).parent / "generated"
sys.path.append(str(generated_dir))

# Import generated classes (will be available after compilation)
# We use try/except to avoid errors before compilation if checked by linters
try:
    from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import (
        session_pb2_grpc,
        queue_pb2_grpc,
        match_pb2_grpc,
        draft_pb2_grpc,
        game_pb2_grpc,
        discord_pb2_grpc,
        lcu_pb2_grpc,
    )
    from app.interfaces.grpc.servicers.session_servicer import SessionServicer
    from app.interfaces.grpc.servicers.queue_servicer import QueueServicer
    from app.interfaces.grpc.servicers.match_servicer import MatchServicer
    from app.interfaces.grpc.servicers.draft_servicer import DraftServicer
    from app.interfaces.grpc.servicers.game_servicer import GameServicer
    from app.interfaces.grpc.servicers.discord_servicer import DiscordServicer
    from app.interfaces.grpc.servicers.lcu_servicer import LcuProxyServicer
except ImportError:
    # This might happen during initial setup before compilation
    pass

logger = logging.getLogger(__name__)

class GrpcServer:
    def __init__(self, port: int = 50052, max_workers: int = 10):
        self._port = port
        self._server = grpc.aio.server(
            futures.ThreadPoolExecutor(max_workers=max_workers),
            options=[
                ('grpc.max_send_message_length', 50 * 1024 * 1024),
                ('grpc.max_receive_message_length', 50 * 1024 * 1024),
            ]
        )
        self._setup_services()

    def _setup_services(self):
        """Registra os servicers no servidor gRPC."""
        try:
            # Session Service (Fase 1)
            session_servicer = SessionServicer()
            session_pb2_grpc.add_SessionServiceServicer_to_server(session_servicer, self._server)
            
            # Outros serviços serão adicionados nas próximas fases
            queue_servicer = QueueServicer()
            queue_pb2_grpc.add_QueueServiceServicer_to_server(queue_servicer, self._server)
            
            match_servicer = MatchServicer()
            match_pb2_grpc.add_MatchServiceServicer_to_server(match_servicer, self._server)
            
            # Draft Service (Fase 3)
            draft_servicer = DraftServicer()
            draft_pb2_grpc.add_DraftServiceServicer_to_server(draft_servicer, self._server)
            
            # Game Service (Fase 5)
            game_servicer = GameServicer()
            game_pb2_grpc.add_GameServiceServicer_to_server(game_servicer, self._server)
            
            # Discord Service (Fase 4)
            discord_servicer = DiscordServicer()
            discord_pb2_grpc.add_DiscordServiceServicer_to_server(discord_servicer, self._server)
            
            # LCU Proxy Service (Fase 5)
            lcu_servicer = LcuProxyServicer()
            lcu_pb2_grpc.add_LcuProxyServiceServicer_to_server(lcu_servicer, self._server)
            
        except NameError:
            logger.warning("gRPC Generated classes not found. Did you run compile_protos.py?")
        except Exception as e:
            logger.error(f"Error setting up gRPC services: {e}")

    async def start(self):
        """Inicia o servidor gRPC."""
        addr = f"[::]:{self._port}"
        self._server.add_insecure_port(addr)
        logger.info(f"Starting gRPC server on {addr}")
        print(f"🚀 GrpcServer.start() chamado para {addr}")
        await self._server.start()
        
        # O servidor roda em background, await self._server.wait_for_termination() bloquearia
        # Como rodamos junto com FastAPI, retornamos a task ou apenas deixamos rodando
        # Mas para manter vivo, precisamos que o main loop não encerre, o que o FastAPI já garante.
        
    async def stop(self, grace: int = 5):
        """Para o servidor gRPC."""
        logger.info("Stopping gRPC server...")
        await self._server.stop(grace)

_grpc_server = None

async def start_grpc_server():
    global _grpc_server
    try:
        port = getattr(settings, "GRPC_PORT", 50052)
        _grpc_server = GrpcServer(port=port)
        await _grpc_server.start()
    except Exception as e:
        logger.error(f"Failed to start gRPC server: {e}")

async def stop_grpc_server():
    global _grpc_server
    if _grpc_server:
        await _grpc_server.stop()
