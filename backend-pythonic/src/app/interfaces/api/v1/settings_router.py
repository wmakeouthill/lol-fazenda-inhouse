"""
Settings Router

Endpoints para configurações administrativas.
"""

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
