from __future__ import annotations

import asyncio
import json

import pytest

from app.infrastructure.cache.state_manager import state_manager
from app.interfaces.grpc.event_emitter import GrpcEventEmitter


@pytest.mark.asyncio
async def test_acceptance_timer_event_is_enriched_with_recipients() -> None:
    emitter = GrpcEventEmitter()
    await state_manager.create_acceptance(
        match_id=901,
        player_names=["Blue1#BR1", "Red1#BR1"],
        timeout_seconds=30,
        player_session_ids={
            "Blue1#BR1": "session-blue1",
            "Red1#BR1": "session-red1",
        },
    )

    try:
        event_type, payload = await emitter._normalize_event(
            "match.acceptance_timer",
            {"match_id": 901, "seconds": 12},
        )

        assert event_type == "match.acceptance_timer"
        assert payload["matchId"] == 901
        assert payload["secondsRemaining"] == 12
        assert payload["timeRemaining"] == 12
        assert payload["recipients"] == ["Blue1#BR1", "Red1#BR1"]
        assert payload["players"] == ["Blue1#BR1", "Red1#BR1"]
        assert payload["customSessionIds"] == ["session-blue1", "session-red1"]
    finally:
        await state_manager.remove_acceptance(901)


@pytest.mark.asyncio
async def test_register_listener_replays_only_latest_pending_critical_event() -> None:
    emitter = GrpcEventEmitter()
    queue: asyncio.Queue = asyncio.Queue()

    await emitter.emit(
        "match.found",
        {
            "matchId": 903,
            "players": ["Blue1#BR1"],
            "recipients": ["Blue1#BR1"],
            "customSessionIds": ["session-blue1"],
            "team1": [{"summonerName": "Blue1#BR1"}],
            "team2": [],
            "teams": {},
        },
    )
    await emitter.emit(
        "draft.draft_started",
        {
            "matchId": 903,
            "players": ["Blue1#BR1"],
            "recipients": ["Blue1#BR1"],
            "customSessionIds": ["session-blue1"],
        },
    )

    await emitter.register_listener("Blue1#BR1", queue, "session-blue1")

    replayed_event = await asyncio.wait_for(queue.get(), timeout=0.2)
    assert replayed_event.event_type == "draft.draft_started"
    assert '"matchId": 903' in replayed_event.payload_json

    with pytest.raises(asyncio.QueueEmpty):
        queue.get_nowait()


@pytest.mark.asyncio
async def test_acknowledge_critical_event_removes_pending_replay() -> None:
    emitter = GrpcEventEmitter()
    queue: asyncio.Queue = asyncio.Queue()

    await emitter.emit(
        "game.started",
        {
            "matchId": 904,
            "players": ["Blue1#BR1"],
            "recipients": ["Blue1#BR1"],
            "customSessionIds": ["session-blue1"],
        },
    )

    acknowledged = await emitter.acknowledge_critical_event(
        "session-blue1",
        "game.started",
        904,
    )

    assert acknowledged is True

    await emitter.register_listener("Blue1#BR1", queue, "session-blue1")

    with pytest.raises(asyncio.QueueEmpty):
        queue.get_nowait()


@pytest.mark.asyncio
async def test_event_with_only_summoner_recipients_is_not_routed() -> None:
    emitter = GrpcEventEmitter()
    queue: asyncio.Queue = asyncio.Queue()

    await emitter.register_listener("Blue1#BR1", queue, "session-blue1")
    await emitter.emit(
        "queue.player_joined",
        {
            "summonerName": "Blue1#BR1",
            "recipients": ["Blue1#BR1"],
        },
    )

    with pytest.raises(asyncio.QueueEmpty):
        queue.get_nowait()


@pytest.mark.asyncio
async def test_event_targets_custom_session_id_not_summoner_fallback() -> None:
    emitter = GrpcEventEmitter()
    target_queue: asyncio.Queue = asyncio.Queue()
    other_queue: asyncio.Queue = asyncio.Queue()

    await emitter.register_listener("Blue1#BR1", target_queue, "session-target")
    await emitter.register_listener("Blue1#BR1", other_queue, "session-other")

    await emitter.emit(
        "queue.player_joined",
        {
            "summonerName": "Blue1#BR1",
            "recipients": ["Blue1#BR1"],
            "targetCustomSessionId": "session-target",
        },
    )

    delivered_event = await asyncio.wait_for(target_queue.get(), timeout=0.2)
    assert delivered_event.event_type == "queue.player_joined"

    with pytest.raises(asyncio.QueueEmpty):
        other_queue.get_nowait()


@pytest.mark.asyncio
async def test_avisos_da_mesma_partida_saem_na_ordem_em_que_foram_publicados(monkeypatch) -> None:
    emitter = GrpcEventEmitter()
    queue: asyncio.Queue = asyncio.Queue()
    await emitter.register_listener("Blue1#BR1", queue, "session-blue1")
    soltar = asyncio.Event()
    normalizar = emitter._normalize_event

    async def primeiro_demora(event_type, payload):
        if payload["revision"] == 1:
            await soltar.wait()  # a consulta ao banco do primeiro aviso ainda não voltou
        return await normalizar(event_type, payload)

    monkeypatch.setattr(emitter, "_normalize_event", primeiro_demora)

    def emitir(match_id: int, revision: int) -> asyncio.Task:
        aviso = {
            "matchId": match_id,
            "revision": revision,
            "recipients": ["Blue1#BR1"],
            "customSessionIds": ["session-blue1"],
        }
        return asyncio.create_task(emitter.emit("match_vote_progress", aviso))

    da_partida = [emitir(910, 1), emitir(910, 2)]
    await asyncio.wait_for(emitir(911, 3), 1)  # outra partida não espera por esta
    soltar.set()
    await asyncio.gather(*da_partida)

    recebidos = [json.loads(queue.get_nowait().payload_json) for _ in range(queue.qsize())]
    assert [aviso["revision"] for aviso in recebidos] == [3, 1, 2]


@pytest.mark.asyncio
@pytest.mark.parametrize("event_type", ["discord.spectator_muted", "discord.spectator_unmuted"])
async def test_aviso_de_espectador_chega_a_quem_esta_na_partida(monkeypatch, event_type) -> None:
    emitter = GrpcEventEmitter()
    queue: asyncio.Queue = asyncio.Queue()
    await emitter.register_listener("Blue1#BR1", queue, "session-blue1")

    async def da_partida(payload, with_draft=True):  # sem banco: as sessões dos dez
        return {**payload, "customSessionIds": ["session-blue1"]}

    monkeypatch.setattr(emitter, "_attach_match_recipients", da_partida)

    await emitter.emit(event_type, {"matchId": 920, "discordId": "1", "recipients": ["Blue1#BR1"]})

    assert queue.qsize() == 1
