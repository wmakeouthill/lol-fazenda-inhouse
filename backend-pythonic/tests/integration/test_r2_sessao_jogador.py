"""Cadastro e elo por HTTP só com a sessão do app (E313)."""
import asyncio
from importlib import import_module
from types import SimpleNamespace

import pytest

from tests.integration.conftest import Api, consultar, sessao_de

PUUID = "p" * 78
OURO = {"tier": "GOLD", "division": "IV", "lp": 0}  # 1400


async def _conectar(nome: str) -> None:
    from app.interfaces.grpc.event_emitter import grpc_event_emitter

    await grpc_event_emitter.register_listener(nome, asyncio.Queue(), sessao_de(nome))


async def _cadastros() -> list[tuple[str, int, str | None]]:
    linhas = await consultar("select summoner_name, current_mmr, puuid from players order by 1")
    return [(l["summoner_name"], l["current_mmr"], l["puuid"]) for l in linhas]


@pytest.fixture
def riot(monkeypatch) -> list[tuple[str, str]]:
    """No lugar da Riot: guarda quem gastaria a chave."""
    pedidos: list[tuple[str, str]] = []

    class Falsa:
        async def get_account_by_riot_id(self, nome: str, tag: str):
            pedidos.append((nome, tag))
            return SimpleNamespace(puuid="r" * 78)

    player_router = import_module("app.interfaces.api.v1.player_router")  # o pacote exporta o APIRouter com este nome

    monkeypatch.setattr(player_router, "get_riot_api_service", lambda: Falsa())
    return pedidos


async def test_e313_sem_sessao_nao_grava_nem_usa_a_chave(api: Api, riot: list) -> None:
    await _conectar("Ana#BR1")
    await api.pedir(
        "/player/save-on-login", {"summoner_name": "Ana#BR1", "puuid": PUUID}, "Ana#BR1"
    )

    corpo = {"summoner_name": "Ana#BR1", **OURO}  # sem puuid: iria à Riot
    sem_sessao = await api.pedir("/player/save-on-login", corpo)
    desligada = await api.pedir("/player/save-on-login", corpo, "Beto#BR1")
    await _conectar("Beto#BR1")
    de_outro = await api.pedir("/player/save-on-login", corpo, "Beto#BR1")

    assert [r.status_code for r in (sem_sessao, desligada, de_outro)] == [401, 401, 403]
    assert riot == []
    assert await _cadastros() == [("Ana#BR1", 1200, PUUID)]


async def test_e313_o_nome_gravado_e_o_da_sessao(api: Api, riot: list) -> None:
    await _conectar("Ana#BR1")

    resposta = await api.pedir(
        "/player/save-on-login", {"summoner_name": "ana#br1", **OURO}, "Ana#BR1"
    )

    assert resposta.json()["success"] is True, resposta.text
    assert riot == [("Ana", "BR1")]
    assert await _cadastros() == [("Ana#BR1", 1400, "r" * 78)]


async def test_e313_app_antigo_leva_401_e_joga_do_mesmo_jeito(api: Api, riot: list) -> None:
    antigo = await api.pedir(
        "/player/save-on-login", {"summoner_name": "Velho#BR1", "puuid": PUUID, **OURO}
    )
    assert antigo.status_code == 401

    await api.enfileirar(["Velho#BR1"])  # a fila cadastra quem é novo

    assert await _cadastros() == [("Velho#BR1", 1200, None)]


async def test_e313_current_details_so_cria_com_a_propria_sessao(api: Api) -> None:
    async def ver(nome_pedido: str, sessao: str | None):
        cabecalhos = {"X-Summoner-Name": nome_pedido}
        if sessao:
            cabecalhos["X-Custom-Session-Id"] = sessao
        resposta = await api.http.get("/player/current-details", headers=cabecalhos)
        assert resposta.json()["success"] is True, resposta.text
        return resposta.json()

    await _conectar("Beto#BR1")

    assert (await ver("Caio#BR1", None))["db"] is None
    assert (await ver("Caio#BR1", sessao_de("Caio#BR1")))["db"] is None  # canal fechado
    assert (await ver("Caio#BR1", sessao_de("Beto#BR1")))["db"] is None
    assert await _cadastros() == []

    await _conectar("Caio#BR1")
    assert (await ver("Caio#BR1", sessao_de("Caio#BR1")))["db"]["summoner_name"] == "Caio#BR1"
    # sem sessão continua lendo o que existe
    assert (await ver("Caio#BR1", None))["db"]["summoner_name"] == "Caio#BR1"
    assert await _cadastros() == [("Caio#BR1", 1200, None)]


async def test_e313_sem_sessao_o_lol_do_servidor_nao_muda_o_cadastro(api: Api) -> None:
    from app.infrastructure.external.lcu_service import get_lcu_service
    from app.main import app

    class Lol:
        async def get_current_summoner(self):
            return SimpleNamespace(
                display_name="Duda#BR1", puuid=PUUID, summoner_id=7, profile_icon_id=99
            )

        async def get_ranked_stats(self):
            return {"queues": [{"queueType": "RANKED_SOLO_5x5", "tier": "CHALLENGER",
                                "division": "I", "leaguePoints": 900}]}

    await api.enfileirar(["Duda#BR1"])
    app.dependency_overrides[get_lcu_service] = Lol
    try:
        resposta = await api.pedir("/player/current-details", metodo="GET")
    finally:
        app.dependency_overrides.pop(get_lcu_service)

    assert resposta.json()["db"]["summoner_name"] == "Duda#BR1"
    assert await _cadastros() == [("Duda#BR1", 1200, None)]
