"""
Logs Router

Endpoints para consulta e ingestão de logs.
"""

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from app.interfaces.api.v1.dependencies.admin import open_to_player, require_admin
from app.application.services.unified_log_service import LogLevel, LogSource, UnifiedLogService
from app.interfaces.api.v1.dependencies.services import get_log_service

router = APIRouter(dependencies=[Depends(require_admin)])


class LogCreate(BaseModel):
    """Payload para criação de log."""

    level: str
    source: str
    message: str
    context: Optional[dict] = None
    session_id: Optional[str] = None
    user_id: Optional[str] = None
    match_id: Optional[int] = None
    error: Optional[str] = None
    stack_trace: Optional[str] = None


def _parse_level(value: Optional[str]) -> Optional[LogLevel]:
    if not value:
        return None
    try:
        return LogLevel(value.lower())
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Nível de log inválido",
        ) from exc


def _parse_source(value: Optional[str]) -> Optional[LogSource]:
    if not value:
        return None
    try:
        return LogSource(value.lower())
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Fonte de log inválida",
        ) from exc


@router.post("/logs", status_code=201)
@open_to_player
async def create_log(
    payload: LogCreate,
    service: UnifiedLogService = Depends(get_log_service),
):
    """Registra uma entrada de log."""
    level = _parse_level(payload.level)
    source = _parse_source(payload.source)
    if level is None or source is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Nível e fonte são obrigatórios",
        )

    entry = await service.log(
        level=level,
        source=source,
        message=payload.message,
        context=payload.context,
        session_id=payload.session_id,
        user_id=payload.user_id,
        match_id=payload.match_id,
        error=payload.error,
        stack_trace=payload.stack_trace,
    )
    return entry.to_dict()


@router.get("/logs")
async def list_logs(
    level: Optional[str] = None,
    source: Optional[str] = None,
    since: Optional[datetime] = None,
    until: Optional[datetime] = None,
    match_id: Optional[int] = None,
    session_id: Optional[str] = None,
    limit: int = Query(100, ge=1, le=5000),
    service: UnifiedLogService = Depends(get_log_service),
):
    """Lista logs com filtros."""
    logs = await service.get_logs(
        level=_parse_level(level),
        source=_parse_source(source),
        since=since,
        until=until,
        match_id=match_id,
        session_id=session_id,
        limit=limit,
    )
    return [entry.to_dict() for entry in logs]


@router.get("/logs/errors")
async def list_error_logs(
    limit: int = Query(50, ge=1, le=500),
    service: UnifiedLogService = Depends(get_log_service),
):
    """Lista erros recentes."""
    logs = await service.get_errors(limit=limit)
    return [entry.to_dict() for entry in logs]


@router.get("/logs/stats")
async def get_log_stats(
    service: UnifiedLogService = Depends(get_log_service),
):
    """Retorna estatísticas do buffer de logs."""
    return await service.get_stats()


@router.delete("/logs")
async def clear_logs(
    service: UnifiedLogService = Depends(get_log_service),
):
    """Limpa buffer de logs."""
    cleared = await service.clear()
    return {"cleared": cleared}
