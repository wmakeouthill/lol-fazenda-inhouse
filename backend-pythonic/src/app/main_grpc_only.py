import asyncio
import logging
import sys
from pathlib import Path

# Add src to path explicitly to avoid module not found errors when running as script
root_dir = Path(__file__).parent.parent.parent
sys.path.append(str(root_dir / "src"))

from app.infrastructure.config.settings import settings
from app.interfaces.grpc.server import start_grpc_server
from app.interfaces.grpc.event_emitter import grpc_event_emitter

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

async def main():
    print("🚀 Starting Minimal gRPC Server for Verification...")
    
    # Subscribe emitter
    grpc_event_emitter.subscribe_to_event_bus()
    
    # Start server
    await start_grpc_server()
    
    port = getattr(settings, "GRPC_PORT", 50052)
    print(f"✅ gRPC Server running on port {port}")
    print("💤 Waiting for requests...")
    
    # Keep alive
    try:
        while True:
            await asyncio.sleep(3600)
    except asyncio.CancelledError:
        print("🛑 Stopping...")

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
