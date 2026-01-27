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
from typing import AsyncGenerator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.application.services.draft_service import get_draft_service
from app.application.services.game_monitoring_service import get_game_monitoring_service
from app.application.services.match_acceptance_service import get_match_acceptance_service
from app.infrastructure.config.settings import settings
from app.infrastructure.cache.concurrency import event_bus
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
    riot_router,
)
from app.interfaces.api.exception_handlers import setup_exception_handlers
from app.interfaces.websocket.connection_manager import ws_manager


def _register_realtime_event_bridges() -> None:
    from app.infrastructure.cache.state_manager import state_manager
    from app.infrastructure.database.session import AsyncSessionLocal
    from app.infrastructure.repositories.match_repository_impl import SQLAlchemyMatchRepository
    from app.application.services.draft_persistence_service import DraftPersistenceService
    from app.interfaces.websocket.connection_manager import (
        WebSocketMessage,
        WebSocketMessageType,
    )

    async def _get_match_players(match_id: int) -> list[str]:
        async with AsyncSessionLocal() as session:
            match_repo = SQLAlchemyMatchRepository(session)
            match = await match_repo.get_by_id(match_id)
            if not match:
                return []
            return match.team1_players + match.team2_players

    async def _send_to_match_players(match_id: int, message: WebSocketMessage) -> None:
        await ws_manager.broadcast_to_match(match_id, message)
        for summoner_name in await _get_match_players(match_id):
            await ws_manager.send_to_summoner(summoner_name, message)

    async def _handle_acceptance_timer(data: dict) -> None:
        match_id = data.get("match_id") or data.get("matchId")
        seconds = data.get("seconds") or data.get("secondsRemaining")
        if match_id is None:
            return

        state = await state_manager.get_acceptance_state(match_id)
        if not state:
            return

        payload = {
            "matchId": match_id,
            "secondsRemaining": seconds,
        }
        message = WebSocketMessage(
            type=WebSocketMessageType.ACCEPTANCE_TIMER,
            data=payload,
        )

        for summoner_name in state.players.keys():
            await ws_manager.send_to_summoner(summoner_name, message)

    async def _publish_acceptance_progress(match_id: int) -> None:
        state = await state_manager.get_acceptance_state(match_id)
        if not state:
            return

        accepted_players = [name for name, status in state.players.items() if status is True]
        pending_players = [name for name, status in state.players.items() if status is None]

        payload = {
            "matchId": match_id,
            "acceptedPlayers": accepted_players,
            "pendingPlayers": pending_players,
            "acceptedCount": len(accepted_players),
            "totalPlayers": len(state.players),
        }
        message = WebSocketMessage(
            type=WebSocketMessageType.ACCEPTANCE_PROGRESS,
            data=payload,
        )

        for summoner_name in state.players.keys():
            await ws_manager.send_to_summoner(summoner_name, message)

    async def _handle_acceptance_progress(data: dict) -> None:
        match_id = data.get("match_id") or data.get("matchId")
        if match_id is None:
            return
        await _publish_acceptance_progress(match_id)

    async def _handle_draft_timer(data: dict) -> None:
        match_id = data.get("match_id") or data.get("matchId")
        seconds = data.get("seconds") or data.get("timeRemaining")
        if match_id is None:
            return

        payload = {
            "matchId": match_id,
            "timeRemaining": seconds,
        }
        message = WebSocketMessage(
            type=WebSocketMessageType.DRAFT_UPDATE,
            data=payload,
        )
        await _send_to_match_players(match_id, message)

    async def _publish_draft_updated(match_id: int) -> None:
        async with AsyncSessionLocal() as session:
            persistence_service = DraftPersistenceService(session)
            pick_ban_data = await persistence_service.get_pick_ban_data(match_id)
            if not pick_ban_data:
                return
            message = WebSocketMessage(
                type=WebSocketMessageType.DRAFT_UPDATED,
                data=pick_ban_data,
            )
            await _send_to_match_players(match_id, message)

    async def _handle_draft_started(data: dict) -> None:
        match_id = data.get("match_id") or data.get("matchId")
        if match_id is None:
            return
        await _publish_draft_updated(match_id)
        message = WebSocketMessage(
            type=WebSocketMessageType.DRAFT_STARTED_EVENT,
            data={"matchId": match_id},
        )
        await _send_to_match_players(match_id, message)

    async def _handle_draft_action(data: dict) -> None:
        match_id = data.get("match_id") or data.get("matchId")
        if match_id is None:
            return
        await _publish_draft_updated(match_id)

    event_bus.subscribe("match.acceptance_timer", _handle_acceptance_timer)
    event_bus.subscribe("match.player_accepted", _handle_acceptance_progress)
    event_bus.subscribe("match.player_declined", _handle_acceptance_progress)
    event_bus.subscribe("draft.timer", _handle_draft_timer)
    event_bus.subscribe("draft.draft_started", _handle_draft_started)
    event_bus.subscribe("draft.draft_action", _handle_draft_action)
    event_bus.subscribe("draft.draft_completed", _handle_draft_action)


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

    _register_realtime_event_bridges()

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
    
    # === CORS CUSTOMIZADO (DESENVOLVIMENTO) ===
    # Em desenvolvimento, usamos middleware customizado que:
    # 1. Trata requisições OPTIONS (preflight CORS)
    # 2. Adiciona headers CORS em todas as respostas
    # 3. NÃO bloqueia WebSocket (diferente do CORSMiddleware padrão)
    from starlette.requests import Request
    from starlette.responses import Response
    
    print(f"🔧 Ambiente: {settings.ENVIRONMENT}, is_development: {settings.is_development}")
    
    if settings.is_development:
        print("✅ Usando CORS permissivo para desenvolvimento")
        
        @app.middleware("http")
        async def cors_middleware(request: Request, call_next):
            """Middleware CORS customizado que permite tudo em desenvolvimento."""
            # Trata preflight OPTIONS
            if request.method == "OPTIONS":
                return Response(
                    status_code=200,
                    headers={
                        "Access-Control-Allow-Origin": "*",
                        "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, OPTIONS, PATCH",
                        "Access-Control-Allow-Headers": "*",
                        "Access-Control-Max-Age": "86400",
                    },
                )
            
            # Processa requisição normal
            response = await call_next(request)
            response.headers["Access-Control-Allow-Origin"] = "*"
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS, PATCH"
            response.headers["Access-Control-Allow-Headers"] = "*"
            return response
    else:
        print("⚠️ Usando CORSMiddleware padrão (produção)")
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins_list,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=["*"],
        )
    
    # === EXCEPTION HANDLERS ===
    setup_exception_handlers(app)
    
    # === ROUTERS (REST API) ===
    api_prefix = "/api"
    
    app.include_router(health_router, tags=["Health"])
    app.include_router(health_router, prefix=api_prefix, tags=["Health"])
    app.include_router(queue_router, prefix=api_prefix, tags=["Queue"])
    app.include_router(player_router, prefix=api_prefix, tags=["Player"])
    app.include_router(match_router, prefix=api_prefix, tags=["Match"])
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
