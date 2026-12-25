import pytest
from sqlalchemy.exc import IntegrityError

from app.application.services.idempotency_service import (
    IdempotencyService,
    IdempotencyConflictError,
)
from app.domain.entities.idempotency_request import IdempotencyRequest
from app.domain.repositories.idempotency_request_repository import (
    IdempotencyRequestRepository,
)


class InMemoryIdempotencyRepo(IdempotencyRequestRepository):
    def __init__(self) -> None:
        self._store: dict[tuple[str, str], IdempotencyRequest] = {}
        self._id_counter = 1

    async def get_by_id(self, id: int) -> IdempotencyRequest | None:
        for item in self._store.values():
            if item.id == id:
                return item
        return None

    async def get_all(self, skip: int = 0, limit: int = 100):
        values = list(self._store.values())
        return values[skip: skip + limit]

    async def add(self, entity: IdempotencyRequest) -> IdempotencyRequest:
        key = (entity.scope, entity.key)
        if key in self._store:
            raise IntegrityError("duplicate key", None, None)
        entity.id = self._id_counter
        self._id_counter += 1
        self._store[key] = entity
        return entity

    async def update(self, entity: IdempotencyRequest) -> IdempotencyRequest:
        key = (entity.scope, entity.key)
        self._store[key] = entity
        return entity

    async def delete(self, id: int) -> bool:
        to_delete = None
        for key, item in self._store.items():
            if item.id == id:
                to_delete = key
                break
        if not to_delete:
            return False
        del self._store[to_delete]
        return True

    async def get_by_scope_key(self, scope: str, key: str) -> IdempotencyRequest | None:
        return self._store.get((scope, key))

    async def count(self) -> int:
        return len(self._store)

    async def commit(self) -> None:
        return None


@pytest.mark.asyncio
async def test_idempotency_replay_returns_same_response() -> None:
    repo = InMemoryIdempotencyRepo()
    service = IdempotencyService(repo)

    payload = {"action": "queue.join", "summoner_name": "Player#BR1"}
    start = await service.begin("queue.join", "key-1", payload)
    assert start.is_replay is False

    await service.complete(start.request, 201, {"success": True})

    replay = await service.begin("queue.join", "key-1", payload)
    assert replay.is_replay is True
    assert replay.response_status == 201
    assert replay.response_body == {"success": True}


@pytest.mark.asyncio
async def test_idempotency_begin_before_complete_is_not_replay() -> None:
    repo = InMemoryIdempotencyRepo()
    service = IdempotencyService(repo)

    payload = {"action": "match.accept", "match_id": 10, "summoner_name": "Player"}
    start = await service.begin("match.accept", "key-2", payload)
    assert start.is_replay is False

    second = await service.begin("match.accept", "key-2", payload)
    assert second.is_replay is False
    assert second.request.id == start.request.id


@pytest.mark.asyncio
async def test_idempotency_conflict_on_payload_mismatch() -> None:
    repo = InMemoryIdempotencyRepo()
    service = IdempotencyService(repo)

    payload_a = {"action": "draft.action", "match_id": 1, "player_id": "A"}
    payload_b = {"action": "draft.action", "match_id": 1, "player_id": "B"}

    await service.begin("draft.action", "key-3", payload_a)

    with pytest.raises(IdempotencyConflictError):
        await service.begin("draft.action", "key-3", payload_b)
