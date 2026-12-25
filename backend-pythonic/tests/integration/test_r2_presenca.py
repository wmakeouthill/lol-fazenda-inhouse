"""
Presença na fila (E178; D3, D5 e D6). O servidor do Discord é de mentira; fila, serviço e banco
são os de verdade.
"""

from types import SimpleNamespace

import pytest

from conftest import Api, consultar, entregar_fila, nomes, sessao_de
from test_r2_canais import _Guilda, _id, _servico

from app.application.services import queue_service as fila
from app.application.services.discord_link_service import save_link
from app.infrastructure.config.settings import settings
from app.infrastructure.external import discord_service as ds

ANA = "Ana#BR1"


@pytest.fixture
async def cena(api: Api, monkeypatch: pytest.MonkeyPatch):
    from app.interfaces.discord import runtime

    guilda = _Guilda()
    guilda.lobby.voice_states = {}
    servico = _servico(guilda)
    estado = SimpleNamespace(guilda=guilda, servico=servico, agora=1000.0, ids={})

    monkeypatch.setattr(runtime, "current", lambda: servico)
    monkeypatch.setattr(settings, "DISCORD_GUILD_ID", "1")
    monkeypatch.setattr(settings, "DISCORD_BOT_TOKEN", "ficticio")
    monkeypatch.setattr(fila, "_now", lambda: estado.agora)
    fila._absent_since.clear()
    return estado


async def _vincular(cena, nome: str) -> None:
    from app.infrastructure.database.session import AsyncSessionLocal
    from app.infrastructure.repositories import SQLAlchemyDiscordLolLinkRepository

    discord_id = cena.ids.setdefault(nome, _id(len(cena.ids) + 1))
    async with AsyncSessionLocal() as session:
        repo = SQLAlchemyDiscordLolLinkRepository(session)
        await save_link(repo, discord_id, nome, nome, confirmed=True)
        await session.commit()


def _no_canal(cena, nome: str) -> None:
    cena.guilda.lobby.voice_states[int(cena.ids[nome])] = object()


def _saiu(cena, nome: str) -> None:
    cena.guilda.lobby.voice_states.pop(int(cena.ids[nome]), None)


async def _presentes(cena, api: Api, lista: list[str]) -> None:
    for nome in lista:
        await _vincular(cena, nome)
        _no_canal(cena, nome)
    await api.enfileirar(lista)


async def _varrer(cena, segundos: float) -> None:
    from app.infrastructure.tasks.matchmaking_orchestrator_task import MatchmakingOrchestratorTask

    cena.agora = 1000.0 + segundos
    await MatchmakingOrchestratorTask().execute()


async def _na_fila() -> list[str]:
    linhas = await consultar("select summoner_name from queue_players where is_active order by 1")
    return [linha[0] for linha in linhas]


def _saidas(api: Api) -> list[tuple[str, str]]:
    return [
        (saida["summonerName"], saida["reason"])
        for evento, dados in api.eventos if evento == "queue.queue_update"
        for saida in dados.get("removed") or []
    ]


async def test_e178_so_entra_quem_tem_vinculo_e_esta_no_canal(cena, api: Api) -> None:
    sem_vinculo = await api.entrar("Zed#BR1")
    await _vincular(cena, ANA)
    fora = await api.entrar(ANA)
    _no_canal(cena, ANA)
    cena.servico._status = ds.BotStatus.DISCONNECTED
    bot_fora = await api.entrar(ANA)
    cena.servico._status = ds.BotStatus.CONNECTED
    dentro = await api.entrar(ANA)

    assert sem_vinculo.status_code == 403 and "vincular" in sem_vinculo.text, sem_vinculo.text
    assert fora.status_code == 403 and "canal de voz da fila" in fora.text, fora.text
    assert bot_fora.status_code == 403 and "volta quando" in bot_fora.text, bot_fora.text
    assert dentro.status_code == 201, dentro.text


async def test_e178_quem_sai_do_canal_tem_60s_e_depois_sai_da_fila_com_aviso(cena, api: Api) -> None:
    await _presentes(cena, api, [ANA])
    _saiu(cena, ANA)

    await _varrer(cena, 0)
    await _varrer(cena, 59)
    assert await _na_fila() == [ANA]
    assert _saidas(api) == []

    await _varrer(cena, 61)

    assert await _na_fila() == []
    assert _saidas(api) == [(ANA, "left_channel")]
    aviso = next(d for e, d in reversed(api.eventos) if e == "queue.queue_update")
    assert ANA in aviso["recipients"]
    estado = await consultar("select state from players where summoner_name = $1", ANA)
    assert estado[0][0] == "idle"


async def test_e178_quem_volta_antes_dos_60s_fica_e_a_conta_recomeca(cena, api: Api) -> None:
    await _presentes(cena, api, [ANA])
    _saiu(cena, ANA)
    await _varrer(cena, 0)
    _no_canal(cena, ANA)
    await _varrer(cena, 30)
    _saiu(cena, ANA)
    await _varrer(cena, 40)
    await _varrer(cena, 90)

    assert await _na_fila() == [ANA]
    assert _saidas(api) == []


async def test_d5_quem_esta_nos_60s_guarda_o_lugar_mas_nao_entra_em_partida(cena, api: Api) -> None:
    onze = nomes(11)
    await _presentes(cena, api, onze)
    _saiu(cena, onze[0])

    await _varrer(cena, 0)

    jogadores = str((await consultar(
        "select team1_players_json, team2_players_json from custom_matches"
    ))[0])
    assert onze[0] not in jogadores and onze[10] in jogadores, jogadores
    assert await _na_fila() == [onze[0]]


async def test_d6_quem_desvincula_na_fila_segue_a_mesma_regra(cena, api: Api) -> None:
    await _presentes(cena, api, [ANA])
    await consultar("update discord_lol_links set active = false")

    await _varrer(cena, 0)
    assert await _na_fila() == [ANA]
    await _varrer(cena, 61)

    assert await _na_fila() == []
    assert _saidas(api) == [(ANA, "unlinked")]


async def test_d3_com_o_bot_fora_ninguem_sai_e_a_conta_zera(cena, api: Api) -> None:
    await _presentes(cena, api, [ANA])
    _saiu(cena, ANA)
    await _varrer(cena, 0)
    cena.servico._status = ds.BotStatus.DISCONNECTED
    await _varrer(cena, 61)
    cena.servico._status = ds.BotStatus.CONNECTED
    await _varrer(cena, 70)
    await _varrer(cena, 129)

    assert await _na_fila() == [ANA]

    await _varrer(cena, 131)
    assert await _na_fila() == []


async def test_d3_bot_de_teste_nao_precisa_de_canal(cena, api: Api) -> None:
    from app.infrastructure.database.session import AsyncSessionLocal
    from app.infrastructure.repositories import (
        SQLAlchemyPlayerRepository,
        SQLAlchemyQueuePlayerRepository,
    )

    async with AsyncSessionLocal() as session:
        servico = fila.QueueService(
            SQLAlchemyPlayerRepository(session), SQLAlchemyQueuePlayerRepository(session)
        )
        bot = (await servico.add_bot_to_queue())["botName"]
        await session.commit()

    await _varrer(cena, 0)
    await _varrer(cena, 61)

    assert await _na_fila() == [bot]


async def test_e178_o_app_por_grpc_recebe_o_motivo_certo(cena, api: Api) -> None:
    from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import queue_pb2
    from app.interfaces.grpc.servicers.queue_servicer import QueueServicer

    await _vincular(cena, ANA)
    recebido: list[str] = []
    contexto = SimpleNamespace(
        invocation_metadata=lambda: (("x-custom-session-id", "s1"),),
        set_code=lambda _: None,
        set_details=recebido.append,
    )

    await QueueServicer().JoinQueue(
        queue_pb2.JoinQueueRequest(
            summoner_name=ANA, primary_lane="top", secondary_lane="mid", region="br1"
        ),
        contexto,
    )

    assert recebido and "canal de voz da fila" in recebido[0], recebido


async def test_e332_quem_a_varredura_tira_recebe_o_aviso_sem_expor_sessoes(cena, api: Api) -> None:
    bia, caio = "Bia#BR1", "Caio#BR1"
    await _presentes(cena, api, [ANA, bia, caio])
    _saiu(cena, ANA)
    await consultar("update discord_lol_links set active = false where discord_id = $1", cena.ids[caio])
    await _varrer(cena, 0)
    api.eventos.clear()

    await _varrer(cena, 61)
    recebido = await entregar_fila(api, [ANA, bia, caio])

    for nome, motivo in ((ANA, "left_channel"), (caio, "unlinked")):
        assert recebido[nome], f"{nome} saiu e não recebeu nada"
        assert {"summonerName": nome, "reason": motivo} in recebido[nome][-1]["removed"]
    assert [j["summonerName"] for j in recebido[bia][-1]["data"]] == [bia]
    conteudo = str(recebido)
    assert not any(sessao_de(nome) in conteudo for nome in (ANA, bia, caio)), conteudo


async def test_e332_a_fila_que_ficou_vazia_tambem_avisa(cena, api: Api) -> None:
    await _presentes(cena, api, [ANA])
    _saiu(cena, ANA)
    await _varrer(cena, 0)
    api.eventos.clear()

    await _varrer(cena, 61)
    recebido = await entregar_fila(api, [ANA])

    assert [a["removed"] for a in recebido[ANA]] == [[{"summonerName": ANA, "reason": "left_channel"}]]
    assert recebido[ANA][0]["data"] == []
