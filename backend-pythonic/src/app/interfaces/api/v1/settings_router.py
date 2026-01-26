"""
Settings Router

Endpoints para configurações administrativas.
"""

import json

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from app.infrastructure.repositories import SQLAlchemySettingRepository
from app.interfaces.api.v1.dependencies.services import get_setting_repository

router = APIRouter()


class SettingResponse(BaseModel):
    """Resposta de configuração."""

    key: str
    value: str | None


class SettingUpdate(BaseModel):
    """Payload de atualização de configuração."""

    value: str


@router.get("/settings", response_model=list[SettingResponse])
async def list_settings(
    prefix: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=500),
    setting_repo: SQLAlchemySettingRepository = Depends(get_setting_repository),
):
    """Lista configurações do sistema."""
    if prefix:
        settings_list = await setting_repo.get_by_prefix(prefix)
    else:
        skip = (page - 1) * page_size
        settings_list = await setting_repo.get_all(skip=skip, limit=page_size)

    return [
        SettingResponse(key=item.key, value=item.value)
        for item in settings_list
    ]


@router.get("/config/settings")
async def get_config_settings(
    setting_repo: SQLAlchemySettingRepository = Depends(get_setting_repository),
):
    """Retorna configurações no formato esperado pelo frontend legado."""
    from datetime import datetime, timezone
    
    settings_list = await setting_repo.get_all(limit=500)
    settings_map: dict[str, str | None] = {
        item.key: item.value for item in settings_list
    }

    # special_users já deve estar em formato JSON array no banco
    # Apenas garantir que existe a chave (pode vir como '[]' se vazia)
    if "special_users" not in settings_map:
        settings_map["special_users"] = "[]"
    
    # Garantir que special_users é um JSON válido
    try:
        parsed = json.loads(settings_map.get("special_users") or "[]")
        if not isinstance(parsed, list):
            settings_map["special_users"] = "[]"
    except json.JSONDecodeError:
        # Se não for JSON válido, tenta converter de CSV
        raw = settings_map.get("special_users") or ""
        users = [u.strip() for u in raw.split(",") if u.strip()]
        settings_map["special_users"] = json.dumps(users)

    return {
        "settings": settings_map,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/settings/{key}", response_model=SettingResponse)
async def get_setting(
    key: str,
    setting_repo: SQLAlchemySettingRepository = Depends(get_setting_repository),
):
    """Busca uma configuração por chave."""
    setting = await setting_repo.get_by_key(key)
    if not setting:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Configuração não encontrada",
        )
    return SettingResponse(key=setting.key, value=setting.value)


@router.put("/settings/{key}", response_model=SettingResponse)
async def update_setting(
    key: str,
    payload: SettingUpdate,
    setting_repo: SQLAlchemySettingRepository = Depends(get_setting_repository),
):
    """Atualiza uma configuração do sistema."""
    updated = await setting_repo.set_value(key, payload.value)
    return SettingResponse(key=updated.key, value=updated.value)


@router.delete("/settings/{key}")
async def delete_setting(
    key: str,
    setting_repo: SQLAlchemySettingRepository = Depends(get_setting_repository),
):
    """Remove uma configuração do sistema."""
    deleted = await setting_repo.delete_by_key(key)
    return {"deleted": deleted}
