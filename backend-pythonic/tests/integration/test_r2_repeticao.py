"""Pedido repetido e pedidos ao mesmo tempo (E66, E86, E89)."""

from __future__ import annotations

import asyncio
from collections import Counter

from app.application.services.match_acceptance_service import get_match_acceptance_service
from app.infrastructure.cache.concurrency import DistributedLock
from app.infrastructure.database import session as sessao_do_app
from tests.integration.conftest import Api, ate, consultar, nomes, sessao_de


def _codigos(respostas) -> Counter:
    return Counter(r.status_code for r in respostas)


async def test_e66_mesma_chave_devolve_a_mesma_resposta(api: Api) -> None:
    primeira = await api.entrar("Ana#BR1", chave="k1")
    repetida = await api.entrar("Ana#BR1", chave="k1")

    assert primeira.status_code == 201, primeira.text
    assert (repetida.status_code, repetida.json()) == (201, primeira.json())


async def test_e66_mesma_chave_com_outro_pedido_da_conflito(api: Api) -> None:
    await api.entrar("Ana#BR1", chave="k1")

    outra = await api.entrar("Bia#BR1", chave="k1")

    assert outra.status_code == 409, outra.text


async def test_e66_aceite_repetido_devolve_a_mesma_resposta(api: Api) -> None:
    dez = nomes()
    await api.enfileirar(dez)
    partida = await api.formar()

    primeira = await api.aceitar(partida, dez[0], chave="k1")
    repetida = await api.aceitar(partida, dez[0], chave="k1")

    assert primeira.status_code == 200, primeira.text
    assert (repetida.status_code, repetida.json()) == (200, primeira.json())


async def _em_fila_da_trava(trava: asyncio.Lock, pedidos: list) -> list:
    """Segura a trava até todos os pedidos esperarem por ela: nenhum pode prender conexão."""
    pool = sessao_do_app.AsyncSessionLocal.kw["bind"].sync_engine.pool

    async def todos_esperando() -> bool:
        return len(trava._waiters or ()) == len(pedidos)

    async with trava:
        tarefas = [asyncio.create_task(pedido) for pedido in pedidos]
        esperando = await ate(todos_esperando)
        presas = pool.checkedout()
    respostas = await asyncio.gather(*tarefas)
    assert esperando, "nem todos chegaram à trava"
    assert presas == 0, f"{presas} conexões presas na espera"
    return respostas


async def test_e89_aceites_esperando_a_trava_nao_prendem_conexao(api: Api) -> None:
    dez = nomes()
    await api.enfileirar(dez)
    partida = await api.formar()

    trava = get_match_acceptance_service()._lock
    respostas = await _em_fila_da_trava(trava, [api.aceitar(partida, n) for n in dez])

    assert _codigos(respostas) == {200: 10}, _codigos(respostas)


async def test_e89_entradas_esperando_a_trava_nao_prendem_conexao(api: Api) -> None:
    vinte = nomes(20)
    # quem ficou com estado velho obriga a conferir a partida ativa, em outra consulta
    await api.enfileirar(vinte)
    await consultar("delete from queue_players")
    await consultar("update players set state = 'in_match'")

    trava = await DistributedLock._get_lock("queue")
    respostas = await _em_fila_da_trava(trava, [api.entrar(n) for n in vinte])

    assert _codigos(respostas) == {201: 20}, _codigos(respostas)


async def test_e86_entrar_duas_vezes_juntas_nao_da_erro_interno(api: Api) -> None:
    await api.enfileirar(["Ana#BR1"])
    await consultar("delete from queue_players")

    juntas = await asyncio.gather(*[api.entrar("Ana#BR1") for _ in range(2)])
    jogadora_nova = await asyncio.gather(*[api.entrar("Nova#BR1") for _ in range(2)])

    assert sorted(r.status_code for r in juntas) == [201, 409], [r.text for r in juntas]
    assert sorted(r.status_code for r in jogadora_nova) == [201, 409], [
        r.text for r in jogadora_nova
    ]


async def test_e86_chave_longa_e_recusada_sem_erro_interno(api: Api) -> None:
    resposta = await api.entrar("Ana#BR1", chave="k" * 101)

    assert resposta.status_code == 422, resposta.text


async def test_e86_tipo_de_acao_invalido_e_400(api: Api) -> None:
    resposta = await api.pedir(
        "/match/draft-action",
        {"matchId": 1, "playerId": "Ana#BR1", "championId": 1, "action": "troca",
         "actionIndex": 0},
        "Ana#BR1", sessao=sessao_de("Ana#BR1"),
    )

    assert resposta.status_code == 400, resposta.text
