"""Riot e LoL do servidor (E213 a E219, E224, E227, E228), com a Riot simulada."""

from __future__ import annotations

import asyncio
import re
from types import SimpleNamespace
from typing import Callable

import httpx
import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute

from app.domain.exceptions import RiotApiError
from app.infrastructure.external import riot_api_service as riot
from app.interfaces.api.v1.riot_router import router
from app.interfaces.grpc.event_emitter import grpc_event_emitter
from tests.integration.conftest import Api, consultar, sessao_de

CONTA = {"puuid": "p" * 78, "gameName": "Ana", "tagLine": "BR1"}
EU = "Eu#BR1"


async def _conectar(nome: str) -> str:
    await grpc_event_emitter.register_listener(nome, asyncio.Queue(), sessao_de(nome))
    return sessao_de(nome)


async def _riot(api: Api, url: str) -> httpx.Response:
    """Pedido de um jogador com o app aberto: as rotas da Riot exigem a sessão (E309)."""
    await _conectar(EU)
    return await api.pedir(url, nome=EU, metodo="GET")


class RiotFalsa:
    def __init__(self) -> None:
        self.pedidos: list[httpx.Request] = []
        self.esperas: list[float] = []
        self.agora = 1000.0
        self.responder: Callable[[httpx.Request], httpx.Response] = (
            lambda _: httpx.Response(200, json=CONTA)
        )

    def atender(self, pedido: httpx.Request) -> httpx.Response:
        self.pedidos.append(pedido)
        return self.responder(pedido)

    async def dormir(self, segundos: float) -> None:
        self.esperas.append(segundos)
        self.agora += segundos


@pytest.fixture
def falsa(monkeypatch: pytest.MonkeyPatch) -> RiotFalsa:
    """Riot, relógio e espera de mentira, só dentro do serviço da Riot."""
    falsa = RiotFalsa()
    cliente = httpx.AsyncClient

    def novo_cliente(**opcoes):
        return cliente(transport=httpx.MockTransport(falsa.atender), **opcoes)

    monkeypatch.setattr(riot, "httpx", SimpleNamespace(
        AsyncClient=novo_cliente, HTTPError=httpx.HTTPError,
        TimeoutException=httpx.TimeoutException,
    ))
    monkeypatch.setattr(riot, "asyncio", SimpleNamespace(
        sleep=falsa.dormir, Lock=__import__("asyncio").Lock,
    ))
    monkeypatch.setattr(riot, "time", SimpleNamespace(monotonic=lambda: falsa.agora), raising=False)
    monkeypatch.setattr(riot, "memory_store", type(riot.memory_store)())
    monkeypatch.setattr(riot, "_riot_api_service", riot.RiotApiService(api_key="do-ambiente"))
    return falsa


async def _salvar_chave(chave: str) -> None:
    await consultar(
        "insert into settings (settings_key, value, created_at, updated_at) values ('riot_api_key', $1, now(), now())"
        " on conflict (settings_key) do update set value = excluded.value", chave,
    )


async def test_e213_a_chave_salva_na_tela_vale_no_pedido_seguinte(api: Api, falsa: RiotFalsa) -> None:
    servico = riot.get_riot_api_service()

    await servico.get_account_by_riot_id("Um", "BR1")
    await _salvar_chave("da-tela")
    await servico.get_account_by_riot_id("Dois", "BR1")
    await _salvar_chave("trocada")
    await servico.get_account_by_riot_id("Tres", "BR1")

    assert [p.headers["X-Riot-Token"] for p in falsa.pedidos] == ["do-ambiente", "da-tela", "trocada"]


async def test_e214_pedido_do_usuario_nao_fica_preso_no_429(api: Api, falsa: RiotFalsa) -> None:
    falsa.responder = lambda _: httpx.Response(429, headers={"Retry-After": "120"})

    resposta = await _riot(api, "/riot/account/Ana/BR1")

    assert resposta.status_code == 429, resposta.text
    assert resposta.headers["Retry-After"] == "120"
    assert "120 s" in resposta.json()["detail"]
    assert len(falsa.pedidos) == 1 and falsa.esperas == []


async def test_e214_a_tarefa_de_fundo_espera_e_repete(api: Api, falsa: RiotFalsa) -> None:
    respostas = [httpx.Response(429, headers={"Retry-After": "120"}), httpx.Response(200, json=CONTA)]
    falsa.responder = lambda _: respostas.pop(0)

    with riot.waiting_on_rate_limit():
        conta = await riot.get_riot_api_service().get_account_by_riot_id("Ana", "BR1")

    assert conta.puuid == CONTA["puuid"]
    assert falsa.esperas == [120]


async def test_e214_a_busca_de_puuid_em_fundo_nao_desiste_no_429(api: Api, falsa: RiotFalsa) -> None:
    from app.interfaces.api.v1.stats_router import _resolve_puuids_background

    await api.enfileirar(["Ana#BR1"])
    respostas = [httpx.Response(429, headers={"Retry-After": "120"}), httpx.Response(200, json=CONTA)]
    falsa.responder = lambda _: respostas.pop(0)

    await _resolve_puuids_background()

    gravado = await consultar("select puuid from players where summoner_name = 'Ana#BR1'")
    assert gravado[0]["puuid"] == CONTA["puuid"] and 120 in falsa.esperas


async def test_e215_formato_atual_por_puuid(api: Api, falsa: RiotFalsa) -> None:
    atual = {"puuid": "abc", "profileIconId": 7, "revisionDate": 1, "summonerLevel": 30}
    fila = {"puuid": "abc", "queueType": "RANKED_SOLO_5x5", "tier": "GOLD", "rank": "II",
            "leaguePoints": 10, "wins": 3, "losses": 1}
    falsa.responder = lambda p: httpx.Response(
        200, json=[fila] if "league" in p.url.path else atual
    )

    jogador = await _riot(api, "/riot/summoner/puuid/abc")
    ranked = await _riot(api, "/riot/ranked/abc")

    assert jogador.status_code == 200 and jogador.json()["summoner_level"] == 30, jogador.text
    assert ranked.status_code == 200 and ranked.json()[0]["tier"] == "GOLD", ranked.text
    assert falsa.pedidos[-1].url.path == "/lol/league/v4/entries/by-puuid/abc"


async def test_e321_a_segunda_busca_da_conta_le_o_cache(api: Api, falsa: RiotFalsa) -> None:
    servico = riot.get_riot_api_service()

    primeira = await servico.get_account_by_riot_id("Ana", "BR1")
    segunda = await servico.get_account_by_riot_id("Ana", "BR1")

    assert segunda == primeira and segunda.puuid == CONTA["puuid"]
    assert len(falsa.pedidos) == 1


async def test_e216_as_rotas_da_riot_ficam_sob_api_riot(api: Api, falsa: RiotFalsa) -> None:
    resposta = await _riot(api, "/riot/account/Ana/BR1")

    assert resposta.status_code == 200, resposta.text
    assert resposta.json()["puuid"] == CONTA["puuid"]


@pytest.mark.parametrize(("da_riot", "nosso", "trecho"), [
    (401, 502, "chave da Riot"),
    (403, 502, "chave da Riot"),
    (404, 404, "não encontrada"),
    (500, 502, "Riot está com problema"),
    (503, 502, "Riot está com problema"),
])
async def test_e217_erro_da_riot_chega_em_portugues(
    api: Api, falsa: RiotFalsa, da_riot: int, nosso: int, trecho: str,
) -> None:
    falsa.responder = lambda _: httpx.Response(da_riot, text='{"status":{"message":"Forbidden"}}')

    resposta = await _riot(api, "/riot/account/Ana/BR1")

    assert resposta.status_code == nosso, resposta.text
    assert trecho in resposta.json()["detail"]
    assert "Forbidden" not in resposta.text


@pytest.mark.parametrize("falha", [httpx.ReadTimeout, httpx.ConnectError])
async def test_e217_riot_sem_resposta_nao_vira_erro_interno(
    api: Api, falsa: RiotFalsa, falha: type[Exception],
) -> None:
    def cair(_: httpx.Request) -> httpx.Response:
        raise falha("x")

    falsa.responder = cair

    resposta = await _riot(api, "/riot/account/Ana/BR1")

    assert resposta.status_code == 504, resposta.text
    assert "não respondeu" in resposta.json()["detail"]


async def test_e218_o_limite_de_100_em_2_minutos_vale_antes_da_riot(api: Api, falsa: RiotFalsa) -> None:
    servico = riot.get_riot_api_service()
    for n in range(100):
        await servico.get_account_by_riot_id(f"n{n}", "BR1")
        falsa.agora += 0.06  # nunca mais de 20 por segundo

    with pytest.raises(RiotApiError) as recusa:
        await servico.get_account_by_riot_id("cento-e-um", "BR1")

    assert recusa.value.status_code == 429 and len(falsa.pedidos) == 100
    with riot.waiting_on_rate_limit():
        await servico.get_account_by_riot_id("cento-e-um", "BR1")
    assert len(falsa.pedidos) == 101 and sum(falsa.esperas) == pytest.approx(114)


async def test_e218_o_limite_de_20_por_segundo_so_atrasa(api: Api, falsa: RiotFalsa) -> None:
    servico = riot.get_riot_api_service()

    for n in range(21):
        await servico.get_account_by_riot_id(f"n{n}", "BR1")

    assert len(falsa.pedidos) == 21 and falsa.esperas == [pytest.approx(1)]


async def test_e228_a_regiao_de_um_pedido_nao_muda_a_dos_outros(api: Api, falsa: RiotFalsa) -> None:
    falsa.responder = lambda _: httpx.Response(
        200, json={"puuid": "a", "profileIconId": 1, "revisionDate": 1, "summonerLevel": 1}
    )

    await _riot(api, "/riot/summoner/puuid/a?region=euw1")
    await _riot(api, "/riot/summoner/puuid/b")

    assert [p.url.host for p in falsa.pedidos] == ["euw1.api.riotgames.com", "br1.api.riotgames.com"]


async def test_e228_conta_de_quem_joga_no_sea_nao_vai_para_rota_que_nao_existe(
    api: Api, falsa: RiotFalsa,
) -> None:
    servico = riot.RiotApiService(api_key="x", region=riot.Region.OC1)

    await servico.get_account_by_riot_id("Ana", "OCE")
    falsa.responder = lambda _: httpx.Response(200, json=[])
    await servico.get_match_history("abc")

    assert [p.url.host for p in falsa.pedidos] == ["asia.api.riotgames.com", "sea.api.riotgames.com"]


async def test_e227_nome_sem_tag_nao_pega_o_puuid_de_outra_pessoa(api: Api, falsa: RiotFalsa) -> None:
    await _conectar("SemTag")  # o cadastro por HTTP só vale com a sessão do app (E313)
    resposta = await api.pedir("/player/save-on-login", {"summoner_name": "SemTag"}, "SemTag")

    assert resposta.json()["success"] is True, resposta.text
    assert falsa.pedidos == []
    gravado = await consultar("select puuid from players where summoner_name = 'SemTag'")
    assert gravado[0]["puuid"] is None


async def test_e219_a_camada_do_lol_so_tem_o_que_e_usado(api: Api) -> None:
    from app.infrastructure.external.lcu_service import LcuService
    from app.main import app

    rotas = {getattr(r, "path", "") for r in app.routes}

    assert not {r for r in rotas if "/lcu/lobby" in r or "/lcu/champ-select" in r}
    assert {"/api/lcu/configure", "/api/lcu/status", "/api/lcu/game"} <= rotas
    for sem_uso in ["create_lobby", "invite_to_lobby", "start_champ_select", "accept_ready_check"]:
        assert not hasattr(LcuService, sem_uso), sem_uso
    assert hasattr(LcuService, "get_game_details"), "o voto usa"


def test_e224_as_duas_fases_que_faltavam() -> None:
    from app.infrastructure.external.lcu_service import GameflowPhase

    assert GameflowPhase("CheckedIntoTournament").value == "CheckedIntoTournament"
    assert GameflowPhase("FailedToLaunch").value == "FailedToLaunch"


async def test_e309_sem_sessao_nenhuma_rota_da_riot_usa_a_chave(api: Api, falsa: RiotFalsa) -> None:
    from app.main import app

    rotas = [
        (metodo, rota.path)
        for rota in app.routes
        if isinstance(rota, APIRoute) and rota.path.startswith("/api/riot")
        for metodo in rota.methods
    ]
    assert len(rotas) >= 8

    for metodo, caminho in rotas:
        url = "http://teste" + re.sub(r"{\w+}", "x", caminho)
        resposta = await api.http.request(metodo, url)
        assert resposta.status_code == 401, f"{caminho}: {resposta.status_code}"
    assert falsa.pedidos == []


async def test_e309_so_a_sessao_do_proprio_jogador_passa(api: Api, falsa: RiotFalsa) -> None:
    sessao = await _conectar("Ana#BR1")
    url = "/riot/account/Ana/BR1"

    de_outro = await api.pedir(url, nome="Beto#BR1", sessao=sessao, metodo="GET")
    desconhecida = await api.pedir(url, nome="Ninguem#BR1", metodo="GET")
    assert (de_outro.status_code, desconhecida.status_code) == (403, 401)
    assert falsa.pedidos == []

    # sem special_users: não é função de administrador
    certa = await api.pedir(url, nome="Ana#BR1", metodo="GET")
    assert certa.status_code == 200, certa.text


async def test_e309_rota_nova_da_riot_nasce_fechada() -> None:
    antes = list(router.routes)
    router.get("/nova")(lambda: {})
    app = FastAPI()
    app.include_router(router)
    router.routes[:] = antes

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://teste"
    ) as http:
        assert (await http.get("/api/riot/nova")).status_code == 401
