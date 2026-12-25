"""Código e texto de um erro para o app: os do domínio valem; o resto é interno."""

from typing import Any

import grpc

from app.domain.exceptions import (
    AcceptanceAlreadyProcessedError,
    AcceptanceExpiredError,
    DomainError,
    NotFoundError,
    PlayerAlreadyInQueueError,
    PlayerNotInMatchError,
)

_CODES = (
    (NotFoundError, grpc.StatusCode.NOT_FOUND),
    (PlayerNotInMatchError, grpc.StatusCode.PERMISSION_DENIED),
    (AcceptanceExpiredError, grpc.StatusCode.DEADLINE_EXCEEDED),
    (AcceptanceAlreadyProcessedError, grpc.StatusCode.ALREADY_EXISTS),
    (PlayerAlreadyInQueueError, grpc.StatusCode.ALREADY_EXISTS),
    (DomainError, grpc.StatusCode.FAILED_PRECONDITION),
)


def fail(context: Any, exc: Exception) -> str:
    """Grava código e texto no contexto e devolve o texto. Exceção crua só no log."""
    code = next((code for kind, code in _CODES if isinstance(exc, kind)), None)
    message = exc.message if code else "Erro interno no servidor. Tente de novo."
    context.set_code(code or grpc.StatusCode.INTERNAL)
    context.set_details(message)
    return message
