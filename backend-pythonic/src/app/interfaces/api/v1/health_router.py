"""
Health Router

Endpoints de health check para monitoramento.
"""

from fastapi import APIRouter
from sqlalchemy import text

from app.infrastructure.cache.memory_store import memory_store
from app.infrastructure.database.session import AsyncSessionLocal

router = APIRouter()


@router.get("/health", summary="Health check básico")
async def health_check() -> dict:
    """
    Retorna status de saúde da aplicação.
    
    Usado por load balancers e sistemas de monitoramento.
    """
    return {
        "status": "healthy",
        "service": "lol-matchmaking-backend",
    }


@router.get("/health/ready", summary="Readiness check")
async def readiness_check() -> dict:
    """
    Verifica se a aplicação está pronta para receber tráfego.
    
    Verifica conexões com banco de dados e cache em memória.
    """
    db_status = "disconnected"
    cache_status = "disconnected"

    try:
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
            db_status = "connected"
    except Exception:
        db_status = "error"

    try:
        await memory_store.set("healthcheck", "ok", ttl=1)
        value = await memory_store.get("healthcheck")
        cache_status = "connected" if value == "ok" else "degraded"
    except Exception:
        cache_status = "error"

    overall_status = (
        "ready"
        if db_status == "connected" and cache_status == "connected"
        else "degraded"
    )

    return {
        "status": overall_status,
        "database": db_status,
        "cache": cache_status,
    }


@router.get("/health/live", summary="Liveness check")
async def liveness_check() -> dict:
    """
    Verifica se a aplicação está viva.
    
    Usado pelo Kubernetes para reiniciar pods travados.
    """
    return {"status": "alive"}
