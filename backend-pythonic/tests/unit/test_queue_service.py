from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.application.services.queue_service import QueueService, publish_queue_update
from app.domain.entities.player import Player
from app.domain.entities.queue_player import QueuePlayer
from app.domain.enums.lane import Lane
from app.domain.enums.player_state import PlayerState
from app.domain.schemas.queue_schema import JoinQueueRequest
from app.infrastructure.cache.concurrency import event_bus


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


@pytest.mark.asyncio
async def test_retrato_velho_da_fila_publicado_depois_nao_traz_de_volta_quem_saiu(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fila = [
        SimpleNamespace(
            summoner_name=nome,
            primary_lane_enum=Lane.TOP,
            secondary_lane_enum=Lane.MID,
            is_fill=False,
            custom_lp=0,
            custom_mmr=1200,
            join_time=None,
            wait_time_seconds=0,
            custom_session_id=f"sessao-{nome}",
        )
        for nome in ("Ana#BR1", "Bia#BR1")
    ]
    service = QueueService(
        SimpleNamespace(get_by_summoner_names=AsyncMock(return_value={})),
        SimpleNamespace(
            get_all_in_queue=AsyncMock(side_effect=lambda: list(fila)),
            get_average_wait_time_seconds=AsyncMock(return_value=0),
        ),
    )
    publicar = AsyncMock()
    monkeypatch.setattr(event_bus, "publish", publicar)

    antes = await service.get_queue_state()  # alguém entrou e leu a fila
    del fila[0]  # Ana saiu para a partida
    depois = await service.get_queue_state()
    await publish_queue_update(depois, ["Bia#BR1"])
    await publish_queue_update(antes, ["Ana#BR1", "Bia#BR1"])  # o aviso de antes chega atrasado

    ultimo = publicar.await_args.args[1]
    assert [jogador["summonerName"] for jogador in ultimo["playersList"]] == ["Bia#BR1"]
    assert ultimo["customSessionIds"] == ["sessao-Bia#BR1"]


def _na_fila(nome: str) -> SimpleNamespace:
    return SimpleNamespace(
        summoner_name=nome, primary_lane_enum=Lane.TOP, secondary_lane_enum=Lane.MID,
        is_fill=False, custom_lp=0, custom_mmr=1200, join_time=None, wait_time_seconds=0,
        custom_session_id=f"sessao-{nome}",
    )


@pytest.mark.asyncio
async def test_duas_leituras_da_fila_juntas_numeram_na_ordem_do_que_leram() -> None:
    fila = [_na_fila("Ana#BR1"), _na_fila("Bia#BR1")]
    soltar, leituras = asyncio.Event(), []

    async def ler() -> list:
        visto = list(fila)
        leituras.append(visto)
        if len(leituras) == 1:
            await soltar.wait()  # a primeira consulta demora a voltar
        return visto

    service = QueueService(
        SimpleNamespace(get_by_summoner_names=AsyncMock(return_value={})),
        SimpleNamespace(get_all_in_queue=ler, get_average_wait_time_seconds=AsyncMock(return_value=0)),
    )
    primeira = asyncio.create_task(service.get_queue_state())
    for _ in range(5):
        await asyncio.sleep(0)
    del fila[0]  # Ana saiu
    segunda = asyncio.create_task(service.get_queue_state())
    for _ in range(5):
        await asyncio.sleep(0)
    soltar.set()
    antes, depois = await asyncio.gather(primeira, segunda)

    assert depois._retrato > antes._retrato, "o retrato com o dado novo ficou com número velho"
    assert [jogador.summoner_name for jogador in depois.players] == ["Bia#BR1"]


@pytest.mark.asyncio
async def test_estado_sem_numero_nao_apaga_a_memoria_do_retrato_mais_novo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fila = [_na_fila("Ana#BR1"), _na_fila("Bia#BR1")]
    service = QueueService(
        SimpleNamespace(get_by_summoner_names=AsyncMock(return_value={})),
        SimpleNamespace(
            get_all_in_queue=AsyncMock(side_effect=lambda: list(fila)),
            get_average_wait_time_seconds=AsyncMock(return_value=0),
        ),
    )
    publicar = AsyncMock()
    monkeypatch.setattr(event_bus, "publish", publicar)

    antes = await service.get_queue_state()
    del fila[0]
    depois = await service.get_queue_state()
    await publish_queue_update(depois, ["Bia#BR1"])
    sem_numero = depois.model_copy()
    sem_numero._retrato = 0
    await publish_queue_update(sem_numero, ["Bia#BR1"])
    await publish_queue_update(antes, ["Ana#BR1"])

    ultimo = publicar.await_args.args[1]
    assert [jogador["summonerName"] for jogador in ultimo["playersList"]] == ["Bia#BR1"]
