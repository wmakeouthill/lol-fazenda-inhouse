"""
Main FastAPI Application

Ponto de entrada da aplicação. Configura:
- Routers (endpoints REST)
- WebSocket handlers
- Exception handlers
- Middleware (CORS, logging)
- Eventos de startup/shutdown
- Background tasks
"""

from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator

import logging

from fastapi import FastAPI
from sqlalchemy import text

from app.application.services.draft_service import get_draft_service
from app.application.services.game_monitoring_service import get_game_monitoring_service
from app.application.services.match_acceptance_service import get_match_acceptance_service
from app.infrastructure.config.settings import settings
from app.infrastructure.database.session import AsyncSessionLocal, engine
from app.infrastructure.external.champion_service import get_champion_service
from app.infrastructure.tasks.base import get_task_manager
from app.infrastructure.tasks.champion_refresh_task import ChampionRefreshTask
from app.infrastructure.tasks.cleanup_task import CleanupTask
from app.infrastructure.tasks.discord_broadcast_task import DiscordBroadcastTask
from app.infrastructure.tasks.draft_timeout_task import DraftTimeoutTask
from app.infrastructure.tasks.game_monitoring_task import GameMonitoringTask
from app.infrastructure.tasks.match_acceptance_timeout_task import MatchAcceptanceTimeoutTask
from app.infrastructure.tasks.matchmaking_orchestrator_task import MatchmakingOrchestratorTask
from app.infrastructure.tasks.queue_broadcast_task import QueueBroadcastTask
from app.application.services.database_seeder_service import DatabaseSeederService
from app.interfaces.api.v1.routers import (
    admin_router,
    champion_router,
    config_router,
    discord_router,
    draft_router,
    health_router,
    history_router,
    leaderboard_router,
    lcu_router,
    logs_router,
    match_router,
    player_router,
    queue_router,
    settings_router,
    stats_router,
    sync_router,
    compat_match_router,
    riot_router,
)
from app.interfaces.api.exception_handlers import setup_exception_handlers
from app.interfaces.websocket.connection_manager import ws_manager
from app.interfaces.websocket.event_bridge import register_realtime_event_bridges


def _setup_file_logging() -> None:
    root_dir = Path(__file__).resolve().parents[3]
    log_path = root_dir / "backend.log"

    handlers: list[logging.Handler] = [
        logging.FileHandler(log_path, encoding="utf-8"),
        logging.StreamHandler(),
    ]

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        handlers=handlers,
    )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """
    Gerencia ciclo de vida da aplicação.
    
    Startup:
    - Conectar ao banco de dados
    - Iniciar background tasks
    - Carregar cache de campeões
    
    Shutdown:
    - Parar background tasks
    - Fechar conexões WebSocket
    - Limpar recursos
    """
    # === STARTUP ===
    print("🚀 Iniciando LoL Matchmaking Backend...")
    
    # Inicializa cache de campeões
    champion_service = get_champion_service()
    try:
        count = await champion_service.initialize()
        print(f"✅ Cache de campeões carregado: {count} campeões")
        champion_service.start_auto_refresh()
    except Exception as e:
        print(f"⚠️ Erro ao carregar campeões: {e}")
    
    # Verifica conexão com banco
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))

    # Seed inicial (somente em desenvolvimento)
    if settings.is_development:
        async with AsyncSessionLocal() as session:
            seeder = DatabaseSeederService(session)
            await seeder.seed_settings()
            await session.commit()

    # Registra e inicia background tasks
    task_manager = get_task_manager()
    acceptance_service = get_match_acceptance_service()
    draft_service = get_draft_service()
    monitoring_service = get_game_monitoring_service()

    register_realtime_event_bridges()

    task_manager.register(QueueBroadcastTask())
    task_manager.register(MatchmakingOrchestratorTask())  # ← NOVO: Matchmaking automático
    task_manager.register(CleanupTask())
    task_manager.register(DiscordBroadcastTask())
    task_manager.register(MatchAcceptanceTimeoutTask(acceptance_service))
    task_manager.register(DraftTimeoutTask(draft_service))
    task_manager.register(GameMonitoringTask(monitoring_service))
    task_manager.register(ChampionRefreshTask(champion_service))
    await task_manager.start_all()
    print("✅ Background tasks iniciadas")
    
    print("✅ Backend inicializado com sucesso!")
    
    yield
    
    # === SHUTDOWN ===
    print("🛑 Encerrando LoL Matchmaking Backend...")
    
    # Para background tasks
    await task_manager.stop_all()
    print("✅ Background tasks paradas")
    
    # Para auto-refresh de campeões
    champion_service.stop_auto_refresh()
    
    # Fechar todas as conexões WebSocket
    await ws_manager.disconnect_all()

    # Fecha pool do banco
    await engine.dispose()
    
    print("✅ Backend encerrado com sucesso!")



def create_app() -> FastAPI:
    _setup_file_logging()
    """
    Factory para criar a aplicação FastAPI.
    
    Permite criar múltiplas instâncias para testes.
    """
    app = FastAPI(
        title=settings.APP_NAME,
        description="Backend para sistema de matchmaking de partidas customizadas de LoL",
        version="1.0.0",
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )
    
    # === CORS ===
    # Middleware único e robusto para garantir headers CORS em dev e prod.
    # - Em dev: permite qualquer origem (ecoando o Origin para evitar wildcard com credenciais)
    # - Em prod: respeita CORS_ORIGINS
    from starlette.requests import Request
    from starlette.responses import Response

    print(f"🔧 Ambiente: {settings.ENVIRONMENT}, is_development: {settings.is_development}")

    def _resolve_allow_origin(origin: str | None) -> str | None:
        if settings.is_development:
            return origin or "*"

        if not origin:
            return None

        allowed = settings.cors_origins_list
        if "*" in allowed or origin in allowed:
            return origin
        return None

    @app.middleware("http")
    async def cors_middleware(request: Request, call_next):
        origin = request.headers.get("origin")
        allow_origin = _resolve_allow_origin(origin)

        # region agent log
        try:
            # Log apenas requests relacionados à fila para depuração
            path = request.url.path
            if "/queue/join" in path:
                import json as _json
                import time as _time
                from pathlib import Path as _Path

                log_path = _Path(__file__).resolve().parents[3] / ".cursor" / "debug.log"
                log_path.parent.mkdir(parents=True, exist_ok=True)
                with log_path.open("a", encoding="utf-8") as f:
                    f.write(
                        _json.dumps(
                            {
                                "sessionId": "debug-session",
                                "runId": "post-fix",
                                "hypothesisId": "H3",
                                "location": "backend/main.py:cors_middleware",
                                "message": "CORS middleware entry",
                                "data": {
                                    "method": request.method,
                                    "path": path,
                                    "origin": origin,
                                    "allow_origin": allow_origin,
                                },
                                "timestamp": int(_time.time() * 1000),
                            }
                        )
                        + "\n"
                    )
        except Exception:
            # Nunca quebrar a request por causa de log
            pass
        # endregion

        if request.method == "OPTIONS":
            if allow_origin is None:
                return Response(status_code=403)

            allow_headers = request.headers.get(
                "access-control-request-headers",
                "Authorization, Content-Type, Idempotency-Key, X-Summoner-Name",
            )
            headers = {
                "Access-Control-Allow-Origin": allow_origin,
                "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, OPTIONS, PATCH",
                "Access-Control-Allow-Headers": allow_headers,
                "Access-Control-Max-Age": "86400",
                "Vary": "Origin",
            }
            if allow_origin != "*":
                headers["Access-Control-Allow-Credentials"] = "true"
            return Response(status_code=200, headers=headers)

        response = await call_next(request)
        if allow_origin is not None:
            response.headers["Access-Control-Allow-Origin"] = allow_origin
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS, PATCH"
            response.headers["Access-Control-Allow-Headers"] = request.headers.get(
                "access-control-request-headers",
                "Authorization, Content-Type, Idempotency-Key, X-Summoner-Name",
            )
            response.headers["Vary"] = "Origin"
            if allow_origin != "*":
                response.headers["Access-Control-Allow-Credentials"] = "true"
        return response
    
    # === EXCEPTION HANDLERS ===
    setup_exception_handlers(app)
    
    # === ROUTERS (REST API) ===
    api_prefix = "/api"
    
    app.include_router(health_router, tags=["Health"])
    app.include_router(health_router, prefix=api_prefix, tags=["Health"])
    app.include_router(queue_router, prefix=api_prefix, tags=["Queue"])
    app.include_router(player_router, prefix=api_prefix, tags=["Player"])
    app.include_router(match_router, prefix=f"{api_prefix}/match", tags=["Match"])
    app.include_router(compat_match_router, prefix=api_prefix, tags=["Match"])
    app.include_router(draft_router, prefix=api_prefix, tags=["Draft"])
    app.include_router(lcu_router, prefix=api_prefix, tags=["LCU"])
    app.include_router(discord_router, prefix=f"{api_prefix}/discord", tags=["Discord"])
    app.include_router(champion_router, tags=["Champions"])
    app.include_router(riot_router, tags=["Riot API"])
    app.include_router(admin_router, prefix=api_prefix, tags=["Admin"])
    app.include_router(config_router, prefix=f"{api_prefix}/config", tags=["Config"])
    app.include_router(stats_router, prefix=api_prefix, tags=["Stats"])
    app.include_router(leaderboard_router, prefix=api_prefix, tags=["Leaderboard"])
    app.include_router(history_router, prefix=api_prefix, tags=["History"])
    app.include_router(settings_router, prefix=api_prefix, tags=["Settings"])
    app.include_router(logs_router, prefix=api_prefix, tags=["Logs"])
    app.include_router(sync_router, prefix=api_prefix, tags=["Sync"])
    
    # === WEBSOCKET ===
    from starlette.websockets import WebSocket as StarletteWebSocket
    
    @app.websocket("/ws")
    async def websocket_endpoint(websocket: StarletteWebSocket):
        """Endpoint principal de WebSocket."""
        print(f"🔌 WebSocket handler /ws chamado! Headers: {dict(websocket.headers)}")
        # Aceita conexão IMEDIATAMENTE antes de qualquer validação
        await websocket.accept()
        print("✅ WebSocket /ws aceito!")
        try:
            await ws_manager.handle_connection_after_accept(websocket)
        except Exception as e:
            print(f"❌ WebSocket error: {e}")
    
    @app.websocket("/api/ws")
    async def websocket_endpoint_api(websocket: StarletteWebSocket):
        """Endpoint alternativo de WebSocket (compatibilidade)."""
        print(f"🔌 WebSocket handler /api/ws chamado! Headers: {dict(websocket.headers)}")
        # Aceita conexão IMEDIATAMENTE antes de qualquer validação
        await websocket.accept()
        print("✅ WebSocket /api/ws aceito!")
        try:
            await ws_manager.handle_connection_after_accept(websocket)
        except Exception as e:
            print(f"❌ WebSocket error: {e}")
    
    return app


# Instância principal da aplicação
app = create_app()


if __name__ == "__main__":
    import uvicorn
    
    uvicorn.run(
        "app.main:app",
        host=settings.HOST,
        port=settings.PORT,
        reload=settings.DEBUG,
        workers=settings.WORKERS if not settings.DEBUG else 1,
    )
