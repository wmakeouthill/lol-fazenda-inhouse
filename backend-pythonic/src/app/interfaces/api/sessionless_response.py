"""Resposta padrão do REST: nenhuma sai com a sessão de um jogador."""

from typing import Any

from fastapi.responses import JSONResponse

from app.domain.session_identity import without_sessions


class SessionlessJSONResponse(JSONResponse):
    def render(self, content: Any) -> bytes:
        return super().render(without_sessions(content))
