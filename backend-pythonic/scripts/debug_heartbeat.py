import asyncio
import sys
from pathlib import Path

import grpc  # type: ignore[import-untyped]

# Garante que os módulos da aplicação e código gRPC gerado estejam no path
root_dir = Path(__file__).parent.parent
sys.path.append(str(root_dir / "src"))
sys.path.append(
    str(root_dir / "src" / "app" / "interfaces" / "grpc" / "generated")
)

from app.interfaces.grpc.generated.lol_fazenda.gateway.v1.session_pb2 import (  # type: ignore[reportMissingImports]
    HeartbeatRequest,
)
from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import (  # type: ignore[reportMissingImports]
    session_pb2_grpc,
)


async def main() -> None:
    print("🚀 Testando Heartbeat gRPC em localhost:50052 ...")
    async with grpc.aio.insecure_channel("localhost:50052") as channel:
        stub = session_pb2_grpc.SessionServiceStub(channel)
        try:
            response = await stub.Heartbeat(
                HeartbeatRequest(timestamp_ms=12345)
            )
            print("✅ Heartbeat OK:", response)
        except grpc.aio.AioRpcError as e:  # type: ignore[attr-defined]
            print("❌ Heartbeat ERROR")
            print("  code   :", e.code())
            print("  details:", e.details())


if __name__ == "__main__":
    asyncio.run(main())

