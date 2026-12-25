"""
Main FastAPI Application

Ponto de entrada da aplicação. Configura:
- Routers (endpoints REST)
- Exception handlers
- Middleware (CORS, logging)
- Eventos de startup/shutdown
- Background tasks
- gRPC (eventos em tempo real; WebSocket desativado na Fase 7)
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
from app.application.services.match_completion_service import MatchCompletionService
from app.application.services.match_monitoring_recovery_service import (
    MatchMonitoringRecoveryService,
)
from app.application.services.match_session_recovery_service import (
    MatchSessionRecoveryService,
)
from app.infrastructure.config.settings import settings
from app.infrastructure.database.session import AsyncSessionLocal, engine
from app.infrastructure.database.single_instance import acquire_single_instance_lock
from app.infrastructure.external.champion_service import get_champion_service
from app.infrastructure.external.lcu_service import get_lcu_service
from app.infrastructure.repositories.match_repository_impl import SQLAlchemyMatchRepository
from app.infrastructure.repositories.player_repository_impl import SQLAlchemyPlayerRepository
from app.infrastructure.tasks.base import get_task_manager
from app.infrastructure.tasks.champion_refresh_task import ChampionRefreshTask
from app.infrastructure.tasks.cleanup_task import CleanupTask
from app.infrastructure.tasks.game_monitoring_task import GameMonitoringTask
from app.infrastructure.tasks.match_recovery_task import MatchRecoveryTask
from app.interfaces.api.sessionless_response import SessionlessJSONResponse
from app.infrastructure.tasks.matchmaking_orchestrator_task import MatchmakingOrchestratorTask
from app.infrastructure.tasks.queue_broadcast_task import QueueBroadcastTask
from app.application.services.database_seeder_service import DatabaseSeederService
from app.interfaces.websocket.event_bridge import register_realtime_event_bridges
from app.interfaces.discord import runtime as discord_runtime
from app.interfaces.discord.event_bridge import (
    register_discord_event_bridges,
    stop_discord_event_bridges,
)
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
from app.interfaces.api.v1.champion_router import list_champions

logger = logging.getLogger(__name__)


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
    - Parar servidor gRPC
    - Limpar recursos
    """
    # === STARTUP ===
    print("🚀 Iniciando LoL Matchmaking Backend...")

    # RF1: antes de qualquer recuperação ou tarefa, este é o único processo
    single_instance = await acquire_single_instance_lock()
    
    # antes de retomar os drafts: com a lista lenta, ninguém perde tempo de vez esperando por ela
    await get_champion_service().get_all()
    
    # Verifica conexão com banco
    # async with engine.connect() as connection:
    #     await connection.execute(text("SELECT 1"))

    # Seed inicial (somente em desenvolvimento)
    # if settings.is_development:
    #     async with AsyncSessionLocal() as session:
    #         seeder = DatabaseSeederService(session)
    #         await seeder.seed_settings()
    #         await session.commit()

    # Registra e inicia background tasks
    task_manager = get_task_manager()
    acceptance_service = get_match_acceptance_service()
    draft_service = get_draft_service()
    monitoring_service = get_game_monitoring_service()
    lcu_service = get_lcu_service()

    async def fetch_lcu_game_details(game_id: int):
        try:
            return await lcu_service.get_game_details(game_id)
        except Exception as exc:
            logger.debug(
                "[Startup] Falha ao buscar game details do LCU game_id=%s error=%s",
                game_id,
                exc,
            )
            return None

    async def complete_monitored_match(match_id: int, winner, lcu_match_data: dict):
        async with AsyncSessionLocal() as session:
            completion_service = MatchCompletionService(
                match_repository=SQLAlchemyMatchRepository(session),
                player_repository=SQLAlchemyPlayerRepository(session),
                monitoring_service=monitoring_service,
            )
            await completion_service.complete_match(
                match_id=match_id,
                winner=winner,
                reported_by="game_monitoring_service",
                source="game_monitoring_service",
                lcu_match_data=lcu_match_data,
            )
            await session.commit()

    monitoring_service.set_lcu_fetcher(fetch_lcu_game_details)
    monitoring_service.set_match_completer(complete_monitored_match)

    # os emissores ligam antes da retomada, senão os avisos dela não chegam a ninguém
    from app.interfaces.grpc.event_emitter import grpc_event_emitter

    grpc_event_emitter.subscribe_to_event_bus()
    await grpc_event_emitter.load_owners()  # quem perdeu a conta antes do reinício segue sem ela
    # Mantem browser mode do Angular funcional via WebSocket sem afetar o caminho gRPC do Electron.
    register_realtime_event_bridges()
    register_discord_event_bridges()
    discord_runtime.start()  # liga o bot sem segurar a subida do servidor (E174, E199)

    async with AsyncSessionLocal() as session:
        session_recovery_service = MatchSessionRecoveryService(
            session=session,
            match_repository=SQLAlchemyMatchRepository(session),
            acceptance_service=acceptance_service,
            draft_service=draft_service,
        )
        restored_acceptances = await session_recovery_service.restore_accepting_matches()
        restored_drafts = await session_recovery_service.restore_draft_matches()

        recovery_service = MatchMonitoringRecoveryService(
            match_repository=SQLAlchemyMatchRepository(session),
            monitoring_service=monitoring_service,
        )
        restored_matches = await recovery_service.restore_in_progress_matches()

    if restored_acceptances:
        logger.info(
            "[Startup] Restauradas %s sessoes ACCEPTING",
            len(restored_acceptances),
        )

    if restored_drafts:
        logger.info(
            "[Startup] Restaurados %s drafts apos restart",
            len(restored_drafts),
        )

    if restored_matches:
        logger.info(
            "[Startup] Restauradas %s partidas in_progress para monitoramento local",
            len(restored_matches),
        )

    # task_manager.register(QueueBroadcastTask())
    if task_manager.get_task("matchmaking_orchestrator") is None:
        task_manager.register(MatchmakingOrchestratorTask())
    if task_manager.get_task("match_recovery") is None:
        task_manager.register(MatchRecoveryTask())
    # task_manager.register(MatchmakingOrchestratorTask())  # ← NOVO: Matchmaking automático
    # task_manager.register(CleanupTask())
    # task_manager.register(GameMonitoringTask(monitoring_service))
    # # task_manager.register(ChampionRefreshTask(champion_service))
    # # task_manager.register(ChampionRefreshTask(champion_service))
    await task_manager.start_all()
    print("✅ Background tasks iniciadas")

    # === gRPC Server ===
    from app.interfaces.grpc.server import start_grpc_server, stop_grpc_server
    
    # Inicia servidor gRPC (não-bloqueante)
    print("🚀 Chamando start_grpc_server()...")
    await start_grpc_server()

    
    print("✅ Backend inicializado com sucesso!")
    
    yield
    
    # === SHUTDOWN ===
    print("🛑 Encerrando LoL Matchmaking Backend...")
    
    # Para background tasks
    await task_manager.stop_all()
    print("✅ Background tasks paradas")
    
    # Para auto-refresh de campeões
    # champion_service.stop_auto_refresh()
    
    # Parar servidor gRPC
    await stop_grpc_server()
    await stop_discord_event_bridges()
    await discord_runtime.stop()

    # Fecha pool do banco
    await single_instance.close()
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
        default_response_class=SessionlessJSONResponse,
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
    app.include_router(match_router, prefix=f"{api_prefix}/match", tags=["Match"])
    app.include_router(compat_match_router, prefix=api_prefix, tags=["Match"])
    app.include_router(draft_router, prefix=f"{api_prefix}/draft", tags=["Draft"])
    app.include_router(lcu_router, prefix=api_prefix, tags=["LCU"])
    app.include_router(discord_router, prefix=f"{api_prefix}/discord", tags=["Discord"])
    # a ordem vale: a primeira rota que casa responde. `/{champion_id}` engole o que vier depois.
    app.include_router(riot_router, tags=["Riot API"])
    app.include_router(champion_router, tags=["Champions"])
    # a tela só alcança o que está em /api (o nginx só repassa isso): só a lista entra aqui (E411)
    app.add_api_route(f"{api_prefix}/champions/", list_champions, methods=["GET"], tags=["Champions"])
    app.include_router(config_router, prefix=f"{api_prefix}/config", tags=["Config"])
    # antes de admin_router: /api/settings e /api/logs são destes; os de administrador ficam
    # em /api/admin
    app.include_router(settings_router, prefix=api_prefix, tags=["Settings"])
    app.include_router(logs_router, prefix=api_prefix, tags=["Logs"])
    app.include_router(admin_router, prefix=api_prefix, tags=["Admin"])
    app.include_router(admin_router, prefix=f"{api_prefix}/admin", tags=["Admin"])
    app.include_router(stats_router, prefix=api_prefix, tags=["Stats"])
    app.include_router(leaderboard_router, prefix=api_prefix, tags=["Leaderboard"])
    app.include_router(history_router, prefix=api_prefix, tags=["History"])
    app.include_router(sync_router, prefix=api_prefix, tags=["Sync"])
    # por último: `/api/{summoner_name}` casa com qualquer caminho de um nível
    app.include_router(player_router, prefix=api_prefix, tags=["Player"])
    
    # WebSocket desativado (Fase 7): toda comunicação em tempo real via gRPC.
    # Endpoints /ws e /api/ws removidos.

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
        workers=1,  # RF1: fila e draft exigem um processo só
    )
