"""
Settings Router

Endpoints para configurações administrativas.
"""


from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from app.infrastructure.repositories import SQLAlchemySettingRepository
from app.interfaces.admin_access import PLAYER_SETTING_KEYS, NOT_ADMIN, is_secret_setting, redact
from app.interfaces.api.v1.dependencies.admin import is_admin_request, open_to_player, require_admin
from app.interfaces.api.v1.dependencies.services import get_setting_repository

router = APIRouter(dependencies=[Depends(require_admin)])


class SettingResponse(BaseModel):
    """Resposta de configuração."""

    key: str
    value: str | None
    configured: bool = False


def _response(key: str, value: str | None) -> SettingResponse:
    return SettingResponse(key=key, value=redact(key, value), configured=bool(value))


class SettingUpdate(BaseModel):
    """Payload de atualização de configuração."""

    value: str


@router.get("/settings", response_model=list[SettingResponse])
@open_to_player
async def list_settings(
    prefix: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=500),
    setting_repo: SQLAlchemySettingRepository = Depends(get_setting_repository),
    admin: bool = Depends(is_admin_request),
):
    """Lista configurações do sistema."""
    if prefix:
        settings_list = await setting_repo.get_by_prefix(prefix)
    else:
        skip = (page - 1) * page_size
        settings_list = await setting_repo.get_all(skip=skip, limit=page_size)

    return [
        _response(item.key, item.value)
        for item in settings_list
        if admin or item.key in PLAYER_SETTING_KEYS
    ]


@router.get("/settings/{key}", response_model=SettingResponse)
@open_to_player
async def get_setting(
    key: str,
    setting_repo: SQLAlchemySettingRepository = Depends(get_setting_repository),
    admin: bool = Depends(is_admin_request),
):
    """Busca uma configuração por chave."""
    if not admin and key not in PLAYER_SETTING_KEYS:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=NOT_ADMIN)
    setting = await setting_repo.get_by_key(key)
    if not setting:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Configuração não encontrada",
        )
    return _response(setting.key, setting.value)


@router.put("/settings/{key}", response_model=SettingResponse)
async def update_setting(
    key: str,
    payload: SettingUpdate,
    setting_repo: SQLAlchemySettingRepository = Depends(get_setting_repository),
):
    """Atualiza uma configuração do sistema."""
    if is_secret_setting(key) and not payload.value.strip():
        current = await setting_repo.get_by_key(key)  # em branco mantém o segredo atual
        return _response(key, current.value if current else None)
    updated = await setting_repo.set_value(key, payload.value)
    return _response(updated.key, updated.value)


@router.delete("/settings/{key}")
async def delete_setting(
    key: str,
    setting_repo: SQLAlchemySettingRepository = Depends(get_setting_repository),
):
    """Remove uma configuração do sistema."""
    deleted = await setting_repo.delete_by_key(key)
    return {"deleted": deleted}
