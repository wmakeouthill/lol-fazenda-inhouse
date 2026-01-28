"""
Exception Handlers

Handlers globais de exceções para respostas consistentes.
"""

import logging

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError

from app.domain.exceptions import (
    DomainError,
    NotFoundError,
    ValidationError,
    ConflictError,
    UnauthorizedError,
)

logger = logging.getLogger(__name__)


def setup_exception_handlers(app: FastAPI) -> None:
    """
    Configura exception handlers globais.
    
    Args:
        app: Instância do FastAPI
    """
    
    @app.exception_handler(RequestValidationError)
    async def request_validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        """Handler para erros de validação do Pydantic (422)."""
        import json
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
        
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "detail": exc.errors(),
                "body": body_json,
            },
        )
    
    @app.exception_handler(NotFoundError)
    async def not_found_handler(request: Request, exc: NotFoundError) -> JSONResponse:
        """Handler para recursos não encontrados."""
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={
                "detail": exc.message,
                "code": exc.code,
            },
        )
    
    @app.exception_handler(ValidationError)
    async def validation_handler(request: Request, exc: ValidationError) -> JSONResponse:
        """Handler para erros de validação de domínio."""
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "detail": exc.message,
                "code": exc.code,
                "field": exc.field if hasattr(exc, "field") else None,
            },
        )
    
    @app.exception_handler(ConflictError)
    async def conflict_handler(request: Request, exc: ConflictError) -> JSONResponse:
        """Handler para conflitos de estado."""
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={
                "detail": exc.message,
                "code": exc.code,
            },
        )
    
    @app.exception_handler(UnauthorizedError)
    async def unauthorized_handler(request: Request, exc: UnauthorizedError) -> JSONResponse:
        """Handler para erros de autorização."""
        return JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={
                "detail": exc.message,
                "code": exc.code,
            },
        )
    
    @app.exception_handler(DomainError)
    async def domain_error_handler(request: Request, exc: DomainError) -> JSONResponse:
        """Handler genérico para erros de domínio."""
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "detail": exc.message,
                "code": exc.code,
            },
        )
    
    @app.exception_handler(Exception)
    async def generic_error_handler(request: Request, exc: Exception) -> JSONResponse:
        """Handler para exceções não tratadas."""
        # Log do erro (em produção, enviar para sistema de monitoramento)
        print(f"Unhandled exception: {exc}")
        
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "detail": "Erro interno do servidor",
                "code": "INTERNAL_ERROR",
            },
        )
