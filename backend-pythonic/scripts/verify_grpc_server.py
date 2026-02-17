import asyncio
import logging
import sys
from pathlib import Path

# Adiciona o diretório raiz ao path para importar módulos da app
root_dir = Path(__file__).parent.parent
sys.path.append(str(root_dir / "src"))

# Adiciona o diretório de código gerado ao path
generated_dir = root_dir / "src" / "app" / "interfaces" / "grpc" / "generated"
sys.path.append(str(generated_dir))

# Configura logging básico
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def verify_grpc():
    print("🚀 Verificando servidor gRPC...")
    
    # 1. Tenta importar os módulos gerados
    try:
        print("📦 Testando imports dos protos gerados...")
        from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import session_pb2
        from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import session_pb2_grpc
        print("✅ Imports funcionando!")
    except ImportError as e:
        print(f"❌ Falha nos imports: {e}")
        print("Verifique se o __init__.py em generated exporta os módulos ou se o caminho está correto.")
        return

    # 2. Tenta iniciar o servidor (mockado ou real)
    # Como o servidor roda junto com FastAPI, neste script isolado vamos apenas
    # instanciar o servicer e ver se não dá erro de dependência.
    try:
        print("🔧 Testando instanciação do SessionServicer...")
        from app.interfaces.grpc.servicers.session_servicer import SessionServicer

        _servicer = SessionServicer()
        print("✅ SessionServicer instanciado com sucesso!")
    except Exception as e:  # pylint: disable=broad-except
        print(f"❌ Falha ao instanciar servicer: {e}")
        return

    # 3. Teste de conexão real (Client)
    # Requer que o servidor esteja rodando.
    # Vamos tentar conectar na porta padrão.
    import grpc  # type: ignore[import-untyped]
    
    port = 50052
    addr = f"localhost:{port}"
    print(f"📡 Tentando conectar via gRPC em {addr}...")
    
    async with grpc.aio.insecure_channel(addr) as channel:
        stub = session_pb2_grpc.SessionServiceStub(channel)
        
        try:
            # Tenta um Heartbeat com timeout curto
            print("💓 Enviando Heartbeat...")
            response = await asyncio.wait_for(
                stub.Heartbeat(session_pb2.HeartbeatRequest(timestamp_ms=12345)),
                timeout=2.0
            )
            print(f"✅ Heartbeat response: pong={response.pong}, server_time={response.server_timestamp_ms}")
            print("🎉 Servidor gRPC está rodando e respondendo!")
        except asyncio.TimeoutError:
            print("⚠️ Timeout: Servidor não respondeu. Certifique-se de que o backend (FastAPI) está rodando.")
        except grpc.aio.AioRpcError as e:
            print(f"⚠️ Erro RPC: {e.code()} - {e.details()}")
            print("Nota: Se o backend não estiver rodando, isso é esperado.")

if __name__ == "__main__":
    asyncio.run(verify_grpc())
