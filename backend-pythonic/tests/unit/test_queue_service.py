from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from app.application.services.queue_service import QueueService
from app.domain.entities.player import Player
from app.domain.entities.queue_player import QueuePlayer
from app.domain.enums.lane import Lane
from app.domain.enums.player_state import PlayerState
from app.domain.schemas.queue_schema import JoinQueueRequest


class FakePlayerRepository:
    def __init__(self, player: Player) -> None:
        self.player = player
        self.updated_states: list[tuple[str, PlayerState]] = []

    async def get_by_summoner_name(self, summoner_name: str) -> Player | None:
        if summoner_name.lower() == self.player.summoner_name.lower():
            return self.player
        return None

    async def add(self, player: Player) -> Player:
        self.player = player
        return player

    async def update_state(self, summoner_name: str, new_state: PlayerState) -> None:
        self.updated_states.append((summoner_name, new_state))
        self.player.state = new_state.value


class FakeQueueRepository:
    def __init__(self) -> None:
        self.saved_players: list[QueuePlayer] = []

    async def commit(self) -> None:
        return None

    async def get_by_summoner_name(
        self,
        summoner_name: str,
        active_only: bool = False,
    ) -> QueuePlayer | None:
        for player in self.saved_players:
            if player.summoner_name.lower() == summoner_name.lower():
                if active_only and not player.active:
                    continue
                return player
        return None

    async def delete(self, _id: int) -> bool:
        return True

    async def is_in_queue(self, summoner_name: str) -> bool:
        return any(
            player.summoner_name.lower() == summoner_name.lower() and player.active
            for player in self.saved_players
        )

    async def add(self, entity: QueuePlayer) -> QueuePlayer:
        self.saved_players.append(entity)
        return entity


@pytest.mark.asyncio
async def test_join_queue_persists_player_custom_rating_snapshot() -> None:
    player = Player(
        summoner_name="Player#BR1",
        state=PlayerState.IDLE.value,
        current_mmr=1500,
        custom_lp=80,
        custom_mmr=1580,
    )
    player_repo = FakePlayerRepository(player)
    queue_repo = FakeQueueRepository()
    service = QueueService(player_repo, queue_repo)
    service._find_current_match = AsyncMock(return_value=None)  # sem banco aqui

    response = await service.join_queue(
        JoinQueueRequest(
            summoner_name="Player#BR1",
            primary_lane=Lane.TOP,
            secondary_lane=Lane.MID,
            custom_session_id="session-1",
        ),
        require_discord=False,
    )

    assert response.summoner_name == "Player#BR1"
    assert queue_repo.saved_players[0].custom_lp == 80
    assert queue_repo.saved_players[0].custom_mmr == 1580
    assert player_repo.updated_states == [("Player#BR1", PlayerState.IN_QUEUE)]
