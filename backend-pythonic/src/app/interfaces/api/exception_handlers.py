"""
Exception Handlers

Handlers globais de exceções para respostas consistentes.
"""

import logging

from fastapi import FastAPI, Request, status, HTTPException
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError

from app.domain.exceptions import (
    DomainError,
    NotFoundError,
    ValidationError,
    ConflictError,
    UnauthorizedError,
)
from app.infrastructure.config.settings import settings

logger = logging.getLogger(__name__)


def _add_cors_headers(response: JSONResponse, origin: str | None) -> JSONResponse:
    """Adiciona headers CORS a uma resposta JSON."""
    def _resolve_allow_origin(origin: str | None) -> str | None:
        if settings.is_development:
            return origin or "*"
        if not origin:
            return None
        allowed = settings.cors_origins_list
        if "*" in allowed or origin in allowed:
            return origin
        return None
    
    allow_origin = _resolve_allow_origin(origin)
    if allow_origin is not None:
        response.headers["Access-Control-Allow-Origin"] = allow_origin
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS, PATCH"
        response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type, Idempotency-Key, X-Summoner-Name"
        response.headers["Vary"] = "Origin"
        if allow_origin != "*":
            response.headers["Access-Control-Allow-Credentials"] = "true"
    return response


def setup_exception_handlers(app: FastAPI) -> None:
    """
    Configura exception handlers globais.
    
    Args:
        app: Instância do FastAPI
    """
    
    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
        """Handler para HTTPException do FastAPI (inclui CORS)."""
        origin = request.headers.get("origin")
        response = JSONResponse(
            status_code=exc.status_code,
            content={
                "detail": exc.detail,
            },
        )
        return _add_cors_headers(response, origin)
    
    @app.exception_handler(RequestValidationError)
    async def request_validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        """Handler para erros de validação do Pydantic (422)."""
        import json
        import time
        from pathlib import Path
        
        try:
            body = await request.body()
            body_str = body.decode('utf-8') if body else "empty"
            try:
                body_json = json.loads(body_str)
            except:
                body_json = body_str
        except Exception as e:
            body_json = f"Erro ao ler body: {e}"
        
        logger.error(
            f"[ValidationError] Erro de validação na requisição: {request.method} {request.url.path}"
        )
        logger.error(f"[ValidationError] Erros detalhados: {json.dumps(exc.errors(), indent=2, ensure_ascii=False)}")
        logger.error(f"[ValidationError] Body recebido: {json.dumps(body_json, indent=2, ensure_ascii=False) if isinstance(body_json, dict) else body_json}")
        
        # region agent log
        try:
            log_path = Path(__file__).resolve().parents[3] / ".cursor" / "debug.log"
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with log_path.open("a", encoding="utf-8") as f:
                f.write(
                    json.dumps(
                        {
                            "sessionId": "debug-session",
                            "runId": "post-fix",
                            "hypothesisId": "H6",
                            "location": "backend/exception_handlers.py:RequestValidationError",
                            "message": "RequestValidationError caught",
                            "data": {
                                "method": request.method,
                                "path": request.url.path,
                                "errors": exc.errors(),
                                "body_received": body_json,
                            },
                            "timestamp": int(time.time() * 1000),
                        }
                    )
                    + "\n"
                )
        except Exception:
            pass
        # endregion
        
        origin = request.headers.get("origin")
        response = JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "detail": exc.errors(),
                "body": body_json,
            },
        )
        return _add_cors_headers(response, origin)
    
    @app.exception_handler(NotFoundError)
    async def not_found_handler(request: Request, exc: NotFoundError) -> JSONResponse:
        """Handler para recursos não encontrados."""
        origin = request.headers.get("origin")
        response = JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={
                "detail": exc.message,
                "code": exc.code,
            },
        )
        return _add_cors_headers(response, origin)
    
    @app.exception_handler(ValidationError)
    async def validation_handler(request: Request, exc: ValidationError) -> JSONResponse:
        """Handler para erros de validação de domínio."""
        origin = request.headers.get("origin")
        response = JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "detail": exc.message,
                "code": exc.code,
                "field": exc.field if hasattr(exc, "field") else None,
            },
        )
        return _add_cors_headers(response, origin)
    
    @app.exception_handler(ConflictError)
    async def conflict_handler(request: Request, exc: ConflictError) -> JSONResponse:
        """Handler para conflitos de estado."""
        origin = request.headers.get("origin")
        response = JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={
                "detail": exc.message,
                "code": exc.code,
            },
        )
        return _add_cors_headers(response, origin)
    
    @app.exception_handler(UnauthorizedError)
    async def unauthorized_handler(request: Request, exc: UnauthorizedError) -> JSONResponse:
        """Handler para erros de autorização."""
        origin = request.headers.get("origin")
        response = JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={
                "detail": exc.message,
                "code": exc.code,
            },
        )
        return _add_cors_headers(response, origin)
    
    @app.exception_handler(DomainError)
    async def domain_error_handler(request: Request, exc: DomainError) -> JSONResponse:
        """Handler genérico para erros de domínio."""
        origin = request.headers.get("origin")
        response = JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "detail": exc.message,
                "code": exc.code,
            },
        )
        return _add_cors_headers(response, origin)
    
    @app.exception_handler(Exception)
    async def generic_error_handler(request: Request, exc: Exception) -> JSONResponse:
        """Handler para exceções não tratadas."""
        import traceback
        import time
        from pathlib import Path
        
        # Log do erro (em produção, enviar para sistema de monitoramento)
        print(f"Unhandled exception: {exc}")
        logger.error(f"Unhandled exception: {exc}", exc_info=True)
        
        # region agent log
        try:
            log_path = Path(__file__).resolve().parents[3] / ".cursor" / "debug.log"
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with log_path.open("a", encoding="utf-8") as f:
                f.write(
                    json.dumps(
                        {
                            "sessionId": "debug-session",
                            "runId": "post-fix",
                            "hypothesisId": "H7",
                            "location": "backend/exception_handlers.py:Exception",
                            "message": "Unhandled exception caught",
                            "data": {
                                "method": request.method,
                                "path": request.url.path,
                                "exception_type": type(exc).__name__,
                                "exception_message": str(exc),
                                "traceback": traceback.format_exc(),
                            },
                            "timestamp": int(time.time() * 1000),
                        }
                    )
                    + "\n"
                )
        except Exception:
            pass
        # endregion
        
        origin = request.headers.get("origin")
        response = JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "detail": "Erro interno do servidor",
                "code": "INTERNAL_ERROR",
            },
        )
        return _add_cors_headers(response, origin)
