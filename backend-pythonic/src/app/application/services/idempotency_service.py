"""
Idempotency Service

Serviço para controle de idempotência em ações críticas.
"""

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Optional

from sqlalchemy.exc import IntegrityError

from app.domain.entities.idempotency_request import IdempotencyRequest
from app.domain.exceptions import ConflictError
from app.domain.repositories.idempotency_request_repository import (
    IdempotencyRequestRepository,
)


class IdempotencyConflictError(ConflictError):
    """Payload diferente para a mesma Idempotency-Key."""

    def __init__(self, scope: str, key: str):
        super().__init__(
            f"Idempotency-Key reutilizada com payload diferente: {scope}:{key}",
            code="IDEMPOTENCY_CONFLICT",
        )


@dataclass
class IdempotencyStartResult:
    is_replay: bool
    request: IdempotencyRequest
    response_status: Optional[int] = None
    response_body: Optional[dict] = None


class IdempotencyService:
    def __init__(self, repo: IdempotencyRequestRepository):
        self._repo = repo

    @staticmethod
    def _hash_payload(payload: dict[str, Any]) -> str:
        normalized = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    async def begin(self, scope: str, key: str, payload: dict[str, Any]) -> IdempotencyStartResult:
        result = await self._register(scope, key, payload)
        # a ação vem a seguir e espera a trava da partida ou da fila: quem espera segurando
        # uma conexão esgota o pool, e quem tem a trava não consegue outra
        await self._repo.commit()
        return result

    async def _register(
        self, scope: str, key: str, payload: dict[str, Any]
    ) -> IdempotencyStartResult:
        payload_hash = self._hash_payload(payload)
        new_request = IdempotencyRequest(
            scope=scope,
            key=key,
            payload_hash=payload_hash,
            status="in_progress",
        )

        try:
            saved = await self._repo.add(new_request)
            return IdempotencyStartResult(is_replay=False, request=saved)
        except IntegrityError:
            existing = await self._repo.get_by_scope_key(scope, key)
            if not existing:
                raise
            if existing.payload_hash != payload_hash:
                raise IdempotencyConflictError(scope, key)
            if existing.response_body is not None and existing.response_status is not None:
                return IdempotencyStartResult(
                    is_replay=True,
                    request=existing,
                    response_status=existing.response_status,
                    response_body=existing.response_body,
                )
            return IdempotencyStartResult(is_replay=False, request=existing)

    async def complete(
        self,
        request: IdempotencyRequest,
        status_code: int,
        response_body: dict[str, Any],
    ) -> IdempotencyRequest:
        request.mark_completed(status_code, response_body)
        return await self._repo.update(request)
