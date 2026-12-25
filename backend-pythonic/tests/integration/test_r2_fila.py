"""Fila e formação da partida (E88, E105, E114, E117, E118, E119, E127)."""

from __future__ import annotations

import asyncio
from datetime import datetime

import pytest
from sqlalchemy import event

from app.infrastructure.database.session import AsyncSessionLocal
from tests.integration.conftest import Api, ate, consultar, nomes, sessao_de


async def _fila() -> list[str]:
    linhas = await consultar(
        "select summoner_name from queue_players where is_active order by join_time"
    )
    return [r["summoner_name"] for r in linhas]


def _avisos_de_fila(api: Api) -> list[list[str]]:
    return [
        [p["summonerName"] for p in dados["playersList"]]
        for evento, dados in api.eventos if evento == "queue.queue_update"
    ]


async def test_e88_sair_no_instante_da_formacao_nao_deixa_entrar_em_outra_partida(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.application.services.matchmaking_service import MatchmakingService

    criar = MatchmakingService.create_match
    criando = asyncio.Event()

    async def criar_devagar(self, *args, **kwargs):
        partida = await criar(self, *args, **kwargs)
        criando.set()
        await asyncio.sleep(0.6)
        return partida

    monkeypatch.setattr(MatchmakingService, "create_match", criar_devagar)
    dez = nomes()
    await api.enfileirar(dez)
    formando = asyncio.create_task(api.formar())
    await criando.wait()

    saida = await api.pedir("/queue/leave", {}, dez[0])
    partida = await formando
    de_novo = await api.entrar(dez[0])

    assert 400 <= saida.status_code < 500, saida.text
    assert de_novo.status_code == 409, de_novo.text
    estado = await consultar("select state from players where summoner_name = $1", dez[0])
    assert estado[0]["state"] != "idle", (partida, estado[0]["state"])


async def test_e88_com_estado_errado_a_partida_ativa_ainda_impede_de_entrar(api: Api) -> None:
    dez = nomes()
    await api.enfileirar(dez)
    await api.formar()
    await consultar("update players set state = 'idle'")

    resposta = await api.entrar(dez[0])

    assert resposta.status_code == 409, resposta.text


async def test_e105_entrar_sem_sessao_e_recusado(api: Api) -> None:
    resposta = await api.http.post(
        "/queue/join",
        json={"summonerName": "Ana#BR1"},
        headers={"X-Summoner-Name": "Ana#BR1", "Idempotency-Key": "k1"},
    )

    assert resposta.status_code == 400, resposta.text
    assert await _fila() == []


async def test_e114_entrar_e_sair_pelo_rest_avisam_a_fila(api: Api) -> None:
    await api.enfileirar(["Ana#BR1"])
    await api.enfileirar(["Bia#BR1"])
    assert _avisos_de_fila(api)[-1] == ["Ana#BR1", "Bia#BR1"]

    # a tela sem Electron sai sem Idempotency-Key
    saida = await api.http.post(
        "/queue/leave", json={},
        headers={"X-Summoner-Name": "Ana#BR1", "X-Custom-Session-Id": sessao_de("Ana#BR1")},
    )

    assert saida.status_code == 200, saida.text
    assert _avisos_de_fila(api)[-1] == ["Bia#BR1"]
    aviso = next(d for e, d in reversed(api.eventos) if e == "queue.queue_update")
    assert "Ana#BR1" in aviso["recipients"]


async def test_e117_quem_volta_a_fila_sem_culpa_mantem_o_lugar(api: Api) -> None:
    onze = nomes(11)
    await api.enfileirar(onze)
    partida = await api.formar()
    for nome in onze[:10]:
        if nome != onze[3]:
            assert (await api.aceitar(partida, nome)).status_code == 200

    recusa = await api.pedir(
        "/match/decline", {"matchId": partida, "summonerName": onze[3]}, onze[3]
    )
    assert recusa.status_code == 200, recusa.text

    async def voltaram() -> bool:
        return len(await _fila()) == 10

    assert await ate(voltaram), await _fila()
    assert await _fila() == [n for n in onze if n != onze[3]]


async def test_e118_o_prazo_do_aceite_vem_da_configuracao(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.infrastructure.cache.state_manager import state_manager
    from app.infrastructure.config.settings import settings

    monkeypatch.setattr(settings, "MATCH_ACCEPTANCE_TIMEOUT_SECONDS", 77)
    await api.enfileirar(nomes())

    partida = await api.formar()

    assert (await state_manager.get_acceptance_state(partida)).timeout_seconds == 77


async def test_e119_bots_nao_seguram_a_formacao_da_proxima_partida(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.application.services.match_acceptance_service import MatchAcceptanceService

    solta = asyncio.Event()
    aceitar = MatchAcceptanceService.accept

    async def aceitar_no_portao(self, match_id, nome, *args, **kwargs):
        if nome == "Bot1":
            await solta.wait()
        return await aceitar(self, match_id, nome, *args, **kwargs)

    monkeypatch.setattr(MatchAcceptanceService, "accept", aceitar_no_portao)
    await api.enfileirar(["Bot1", *nomes(9)])
    await consultar("update queue_players set custom_session_id = null"
                    " where summoner_name = 'Bot1'")

    try:
        # o prazo só impede o teste de ficar pendurado: a prova é formar com o bot preso
        partida = await asyncio.wait_for(api.formar(), 60)
    except TimeoutError:
        pytest.fail("a formação esperou o bot aceitar")
    finally:
        solta.set()

    async def bot_aceitou() -> bool:
        return bool(await consultar(
            "select 1 from match_acceptances where match_id = $1 and summoner_name = 'Bot1'",
            partida,
        ))

    assert await ate(bot_aceitou), "o bot deixou de aceitar"


async def test_e127_a_consulta_da_fila_diz_quando_cada_um_entrou(api: Api) -> None:
    await api.enfileirar(["Ana#BR1"])

    estado = await api.http.get("/queue/status")

    entrou = estado.json()["playersInQueueList"][0]["joinTime"]
    assert abs((datetime.now().astimezone() - datetime.fromisoformat(entrou)).total_seconds()) < 60


async def test_e157_o_aviso_da_fila_leva_o_mmr_de_cada_um(api: Api) -> None:
    await api.entrar("Mmr#BR1")

    aviso = [d for e, d in api.eventos if e == "queue.queue_update"][-1]

    assert aviso["data"][0]["customMmr"] > 0


async def test_e373_ler_a_fila_nao_consulta_uma_vez_por_pessoa(api: Api) -> None:
    motor = AsyncSessionLocal.kw["bind"].sync_engine
    feitas: list[str] = []

    def anotar(_conexao, _cursor, comando, *_) -> None:
        feitas.append(comando)

    async def consultas() -> int:
        feitas.clear()
        event.listen(motor, "before_cursor_execute", anotar)
        try:
            estado = (await api.http.get("/queue/status")).json()
        finally:
            event.remove(motor, "before_cursor_execute", anotar)
        assert estado["playersInQueue"] == len(estado["playersInQueueList"])
        return len(feitas)

    todos = nomes(9)
    await api.enfileirar(todos[:2])
    com_dois = await consultas()
    await api.enfileirar(todos[2:])

    assert await consultas() == com_dois
