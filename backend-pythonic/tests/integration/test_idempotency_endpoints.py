import asyncio
import uuid

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.application.services.idempotency_service import IdempotencyService
from app.domain.entities.idempotency_request import IdempotencyRequest
from app.domain.repositories.idempotency_request_repository import (
    IdempotencyRequestRepository,
)
from app.domain.schemas.queue_schema import QueuePlayerResponse, QueueStateResponse, QueueStatus
from app.domain.enums.lane import Lane
from app.application.services.match_acceptance_service import AcceptanceResult
from app.domain.enums.draft_action_type import DraftActionType, TeamSide
from app.application.services.draft_service import DraftActionResult
from app.interfaces.api.v1.queue_router import router as queue_router
from app.interfaces.api.v1.match_router import router as match_router
from app.interfaces.api.v1.dependencies import services as deps
from app.application.services.match_acceptance_service import get_match_acceptance_service
from app.interfaces.api.v1.dependencies.services import get_draft_service


class InMemoryIdempotencyRepo(IdempotencyRequestRepository):
    def __init__(self) -> None:
        self._store: dict[tuple[str, str], IdempotencyRequest] = {}
        self._id_counter = 1

    async def get_by_id(self, id: int):
        for item in self._store.values():
            if item.id == id:
                return item
        return None

    async def get_all(self, skip: int = 0, limit: int = 100):
        values = list(self._store.values())
        return values[skip: skip + limit]

    async def add(self, entity: IdempotencyRequest):
        key = (entity.scope, entity.key)
        if key in self._store:
            from sqlalchemy.exc import IntegrityError

            raise IntegrityError("duplicate key", None, Exception("duplicate key"))
        entity.id = self._id_counter
        self._id_counter += 1
        self._store[key] = entity
        return entity

    async def update(self, entity: IdempotencyRequest):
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

    async def get_by_scope_key(self, scope: str, key: str):
        return self._store.get((scope, key))

    async def commit(self) -> None:
        return None

    async def count(self) -> int:
        return len(self._store)


class FakeQueueService:
    def __init__(self) -> None:
        self._players: list[QueuePlayerResponse] = []

    async def join_queue(self, request, require_discord: bool = True):
        await asyncio.sleep(0)
        if not any(p.summoner_name.lower() == request.summoner_name.lower() for p in self._players):
            self._players.append(
                QueuePlayerResponse(
                    summoner_name=request.summoner_name,
                    primary_lane=request.primary_lane,
                    secondary_lane=request.secondary_lane,
                    fill=False,
                    wait_time_seconds=0,
                )
            )

    async def leave_queue(self, summoner_name: str) -> bool:
        await asyncio.sleep(0)
        self._players = [p for p in self._players if p.summoner_name.lower() != summoner_name.lower()]
        return True

    async def get_queue_state(self) -> QueueStateResponse:
        await asyncio.sleep(0)
        return QueueStateResponse(
            players=self._players,
            total_players=len(self._players),
            players_needed=max(0, 10 - len(self._players)),
            status=QueueStatus.WAITING,
            average_wait_time_seconds=0,
        )


class FakeAcceptanceService:
    def __init__(self) -> None:
        self.sessoes: list[str | None] = []

    async def accept(
        self, match_id: int, summoner_name: str, custom_session_id: str | None = None
    ):
        self.sessoes.append(custom_session_id)
        await asyncio.sleep(0)
        return AcceptanceResult(
            success=True,
            match_id=match_id,
            summoner_name=summoner_name,
            action="accepted",
            accepted_count=1,
            total_count=1,
            pending_players=[],
            all_accepted=True,
            any_declined=False,
        )

    async def decline(
        self, match_id: int, summoner_name: str, custom_session_id: str | None = None
    ):
        await asyncio.sleep(0)
        return AcceptanceResult(
            success=True,
            match_id=match_id,
            summoner_name=summoner_name,
            action="declined",
            accepted_count=0,
            total_count=1,
            pending_players=[],
            all_accepted=False,
            any_declined=True,
        )


class FakeDraftService:
    def __init__(self) -> None:
        self.sessoes: list[str | None] = []

    async def process_action(
        self,
        match_id: int,
        summoner_name: str,
        action_type: DraftActionType,
        champion_id: int,
        champion_name: str | None = None,
        action_index: int | None = None,
        custom_session_id: str | None = None,
    ) -> DraftActionResult:
        self.sessoes.append(custom_session_id)
        await asyncio.sleep(0)
        effective_index = action_index or 0
        return DraftActionResult(
            success=True,
            action_index=effective_index,
            team=TeamSide.BLUE,
            action_type=action_type,
            champion_id=champion_id,
            champion_name=champion_name,
            next_action_index=effective_index + 1,
            is_complete=False,
        )


def build_test_app() -> FastAPI:
    app = FastAPI()
    app.include_router(queue_router, prefix="/api")
    app.include_router(match_router, prefix="/api/match")

    idempotency_service = IdempotencyService(InMemoryIdempotencyRepo())
    queue_service = FakeQueueService()
    acceptance_service = FakeAcceptanceService()
    draft_service = FakeDraftService()

    app.dependency_overrides[deps.get_idempotency_service] = lambda: idempotency_service
    app.dependency_overrides[deps.get_queue_service] = lambda: queue_service
    app.dependency_overrides[get_match_acceptance_service] = lambda: acceptance_service
    app.dependency_overrides[get_draft_service] = lambda: draft_service
    app.state.aceite, app.state.draft = acceptance_service, draft_service

    return app


@pytest.mark.asyncio
async def test_queue_join_idempotent_replay() -> None:
    app = build_test_app()
    key = str(uuid.uuid4())
    headers = {
        "X-Summoner-Name": "Player#BR1",
        "X-Custom-Session-Id": "sessao-1",
        "Idempotency-Key": key,
    }
    payload = {
        "summonerName": "Player#BR1",
        "primaryLane": "mid",
        "secondaryLane": "jungle",
        "region": "br1",
    }

    async with AsyncClient(app=app, base_url="http://test") as client:
        first = await client.post("/api/queue/join", json=payload, headers=headers)
        second = await client.post("/api/queue/join", json=payload, headers=headers)

    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json() == second.json()


@pytest.mark.asyncio
async def test_match_accept_idempotent_replay() -> None:
    app = build_test_app()
    key = str(uuid.uuid4())
    headers = {"Idempotency-Key": key, "X-Custom-Session-Id": "sessao-1"}
    payload = {"matchId": 10, "summonerName": "Player#BR1"}

    async with AsyncClient(app=app, base_url="http://test") as client:
        first = await client.post("/api/match/accept", json=payload, headers=headers)
        second = await client.post("/api/match/accept", json=payload, headers=headers)

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json() == second.json()
    assert app.state.aceite.sessoes == ["sessao-1"]  # a repetida nem chega ao serviço


@pytest.mark.asyncio
async def test_draft_action_idempotent_replay() -> None:
    app = build_test_app()
    key = str(uuid.uuid4())
    headers = {"Idempotency-Key": key, "X-Custom-Session-Id": "sessao-1"}
    payload = {
        "matchId": 10,
        "playerId": "Player#BR1",
        "championId": 23,
        "action": "ban",
        "actionIndex": 0,
    }

    async with AsyncClient(app=app, base_url="http://test") as client:
        first = await client.post("/api/match/draft-action", json=payload, headers=headers)
        second = await client.post("/api/match/draft-action", json=payload, headers=headers)

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json() == second.json()
    assert app.state.draft.sessoes == ["sessao-1"]


@pytest.mark.asyncio
async def test_queue_join_parallel_same_key() -> None:
    app = build_test_app()
    key = str(uuid.uuid4())
    headers = {
        "X-Summoner-Name": "Parallel#BR1",
        "X-Custom-Session-Id": "sessao-1",
        "Idempotency-Key": key,
    }
    payload = {
        "summonerName": "Parallel#BR1",
        "primaryLane": "mid",
        "secondaryLane": "jungle",
        "region": "br1",
    }

    async with AsyncClient(app=app, base_url="http://test") as client:
        first, second = await asyncio.gather(
            client.post("/api/queue/join", json=payload, headers=headers),
            client.post("/api/queue/join", json=payload, headers=headers),
        )

    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json() == second.json()
