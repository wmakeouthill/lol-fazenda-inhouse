import asyncio
import logging
import sys
import json
from pathlib import Path

# Add src to path explicitly
root_dir = Path(__file__).parent.parent.parent
sys.path.append(str(root_dir / "src"))

from app.infrastructure.config.settings import settings
from app.interfaces.grpc.server import start_grpc_server
from app.interfaces.grpc.event_emitter import grpc_event_emitter
from app.infrastructure.cache.concurrency import event_bus

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

async def emit_loop():
    while True:
        await asyncio.sleep(5)
        
        # Obtém listeners ativos (hack para teste)
        listeners = list(grpc_event_emitter._listeners.keys())
        
        if not listeners:
             logger.info("📢 No listeners connected. Waiting...")
             continue

        logger.info(f"📢 Emitting TEST events to {len(listeners)} listeners: {listeners}")
        
        for summoner in listeners:
            await event_bus.publish("gateway.test", {
                "summonerName": summoner,
                "message": f"Hello {summoner} from Backend! Time: {asyncio.get_event_loop().time()}"
            })

async def main():
    print("🚀 Starting gRPC Server with Event Emitter...")
    
    # Subscribe emitter
    grpc_event_emitter.subscribe_to_event_bus()
    
    # Start server
    await start_grpc_server()
    
    # Start emitter loop
    asyncio.create_task(emit_loop())
    
    port = getattr(settings, "GRPC_PORT", 50052)
    print(f"✅ gRPC Server running on port {port}")
    print("💤 Waiting for connections and emitting events...")
    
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
