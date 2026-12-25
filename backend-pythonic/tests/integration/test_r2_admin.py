"""
E171 a E173: função de administrador só para quem está em special_users.

Quem pede é o jogador ligado à sessão enviada, conferido no servidor em cada pedido.
Nomes, tokens e chaves daqui são fictícios.
"""

import asyncio
import json
import unicodedata
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from urllib.parse import quote

import grpc
import pytest

from conftest import Api, consultar, entregar_fila, nomes, sessao_de

CHEFE = "Chefe#BR1"
COMUM = "Comum#BR1"
TOKEN = "segredo-ficticio-do-discord"
CHAVE = "segredo-ficticio-da-riot"

# tudo o que um jogador comum (ou ninguém) pode chamar; o resto é de administrador
DO_JOGADOR = {
    "GET /health", "GET /health/ready", "GET /health/live",
    "GET /api/health", "GET /api/health/ready", "GET /api/health/live",
    "GET /api/queue/status", "POST /api/queue/join", "POST /api/queue/leave",
    "POST /api/queue/refresh", "GET /api/queue/my-active-match",
    "POST /api/player/save-on-login", "GET /api/player/current-details",
    "POST /api/player/refresh-by-display-name", "GET /api/player/stats/{summoner_name:path}",
    "GET /api/", "GET /api/{summoner_name}", "GET /api/{summoner_name}/stats",
    "GET /api/rankings/top",
    "GET /api/match/", "GET /api/match/active", "GET /api/match/{match_id}",
    "POST /api/match/{match_id}/cancel", "DELETE /api/match/{match_id}/cancel",
    "POST /api/match/{match_id}/vote", "POST /api/match/{match_id}/vote-legacy",
    "GET /api/match/{match_id}/votes", "GET /api/match/{match_id}/history",
    "POST /api/match/accept", "POST /api/match/decline", "POST /api/match/draft-action",
    "POST /api/match/{match_id}/confirm-final-draft",
    "GET /api/match/{match_id}/confirmation-status",
    "GET /api/match/{match_id}/draft-session",
    "GET /api/matches/custom/{summoner_name}",
    "GET /api/matches/custom/{summoner_name}/count",
    "GET /api/draft/{match_id}", "POST /api/draft/{match_id}/pick",
    "POST /api/draft/{match_id}/ban", "POST /api/draft/{match_id}/confirm-lane",
    "POST /api/draft/{match_id}/swap-request", "POST /api/draft/{match_id}/swap-accept",
    "POST /api/draft/{match_id}/randomize",
    "GET /api/draft/{match_id}/available-champions", "GET /api/draft/{match_id}/timer",
    "POST /api/draft/{match_id}/changePick",
    "GET /api/lcu/status", "GET /api/lcu/summoner", "GET /api/lcu/game",
    "GET /api/discord/status", "GET /api/discord/users", "GET /api/discord/users/online",
    "GET /api/discord/voice-channels", "POST /api/discord/auto-link",
    "GET /", "GET /{champion_id}", "GET /name/{champion_name}", "GET /{champion_id}/icon",
    "GET /stats/{champion_id}", "GET /popular", "GET /api/champions/",
    "GET /api/riot/summoner/puuid/{puuid}",
    "GET /api/riot/account/{game_name}/{tag_line}", "GET /api/riot/ranked/{puuid}",
    "GET /api/riot/mastery/{summoner_id}", "GET /api/riot/match-history/{puuid}",
    "GET /api/riot/match/{match_id}", "GET /api/riot/status", "GET /api/riot/rate-limits",
    "GET /api/special-user/{summoner_name}/status",
    "GET /api/special-user/{summoner_name}/config",
    "GET /api/admin/special-user/{summoner_name}/status",
    "GET /api/admin/special-user/{summoner_name}/config",
    "GET /api/config/settings", "GET /api/settings", "GET /api/settings/{key}",
    "GET /api/stats", "GET /api/stats/participants-leaderboard",
    "GET /api/leaderboard", "GET /api/history", "GET /api/history/recent",
    "GET /api/history/player/{summoner_name}",
    # P19b: um dos 10 da partida ou special_users, conferido dentro da rota (test_r2_espectadores)
    "GET /api/discord/match/{match_id}/spectators",
    "POST /api/discord/match/{match_id}/spectator/{discord_id}/mute",
    "POST /api/discord/match/{match_id}/spectator/{discord_id}/unmute",
    "POST /api/logs",
    "GET /api/sync/status", "GET /api/sync/check", "POST /api/sync/critical-event/ack",
}
# aceita a própria máquina do servidor sem estar na lista
SO_DA_MAQUINA = "POST /api/lcu/configure"


@pytest.fixture(autouse=True)
def _ninguem_conectado() -> Any:
    from app.interfaces.grpc.event_emitter import grpc_event_emitter

    grpc_event_emitter._listeners.clear()
    grpc_event_emitter._session_metadata.clear()
    grpc_event_emitter._summoner_sessions.clear()
    yield


async def _gravar(chave: str, valor: str) -> None:
    await consultar(
        "insert into settings (settings_key, value) values ($1, $2) "
        "on conflict (settings_key) do update set value = excluded.value",
        chave, valor,
    )


async def _lista(*quem: str) -> None:
    await _gravar("special_users", json.dumps(list(quem)))


async def _valor(chave: str) -> str | None:
    linhas = await consultar("select value from settings where settings_key = $1", chave)
    return linhas[0]["value"] if linhas else None


async def _conectar(nome: str, sessao: str | None = None) -> str:
    from app.interfaces.grpc.event_emitter import grpc_event_emitter

    sessao = sessao or sessao_de(nome)
    await grpc_event_emitter.register_listener(nome, asyncio.Queue(), sessao)
    return sessao


async def _como(api: Api, nome: str | None, metodo: str, url: str, **extra: Any) -> Any:
    return await api.pedir(url, extra.pop("corpo", None), nome, metodo=metodo, **extra)


async def _forcar(api: Api, nome: str | None, **extra: Any) -> Any:
    """Uma rota de administrador qualquer, para conferir quem passa."""
    return await _como(api, nome, "POST", "/queue/force-sync", **extra)


async def test_e171_da_lista_passa_e_o_resto_e_negado(api: Api) -> None:
    await _lista(CHEFE)
    await _conectar(CHEFE)
    await _conectar(COMUM)

    assert (await _forcar(api, CHEFE)).status_code == 200
    comum = await _forcar(api, COMUM)
    assert comum.status_code == 403, comum.text
    assert "special users" in comum.json()["detail"]
    sem_sessao = await _forcar(api, None)
    assert sem_sessao.status_code == 401, sem_sessao.text
    assert "Reabra o aplicativo" in sem_sessao.json()["detail"]


async def test_e171_sessao_desconhecida_desligada_ou_de_outro_e_negada(api: Api) -> None:
    from app.interfaces.grpc.event_emitter import grpc_event_emitter

    await _lista(CHEFE)
    desconhecida = await _forcar(api, CHEFE)
    assert desconhecida.status_code == 401, desconhecida.text

    fila: asyncio.Queue = asyncio.Queue()
    await grpc_event_emitter.register_listener(CHEFE, fila, sessao_de(CHEFE))
    await grpc_event_emitter.unregister_listener(CHEFE, fila, sessao_de(CHEFE))
    desligada = await _forcar(api, CHEFE)
    assert desligada.status_code == 401, desligada.text

    await _conectar(COMUM)
    de_outro = await _forcar(api, CHEFE, sessao=sessao_de(COMUM))
    assert de_outro.status_code == 403, de_outro.text
    assert "outro jogador" in de_outro.json()["detail"]


async def test_e171_nome_parecido_e_negado_e_o_equivalente_passa(api: Api) -> None:
    await _lista(CHEFE, "  Joçé Ação#BR1 ")
    for parecido in ("Chefe#BR2", "Chef#BR1", "Chefe#BR10", "Chefe"):
        await _conectar(parecido)
        resposta = await _forcar(api, parecido)
        assert resposta.status_code == 403, f"{parecido}: {resposta.text}"

    decomposto = unicodedata.normalize("NFD", "JOÇÉ AÇÃO#br1")
    await _conectar(decomposto)
    resposta = await _forcar(api, decomposto)
    assert resposta.status_code == 200, resposta.text


@pytest.mark.parametrize("guardado", ["[]", "", None])
async def test_e171_lista_vazia_ou_ausente_nega(api: Api, guardado: str | None) -> None:
    if guardado is not None:
        await _gravar("special_users", guardado)
    await _conectar(CHEFE)

    assert (await _forcar(api, CHEFE)).status_code == 403


async def test_e171_erro_ao_ler_a_lista_nega(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.infrastructure.repositories.setting_repository_impl import (
        SQLAlchemySettingRepository,
    )

    async def falhar(*_: Any, **__: Any) -> str:
        raise RuntimeError("banco indisponível")

    await _lista(CHEFE)
    await _conectar(CHEFE)
    monkeypatch.setattr(SQLAlchemySettingRepository, "get_value", falhar)

    assert (await _forcar(api, CHEFE)).status_code == 403


async def test_e171_removido_da_lista_perde_o_acesso_no_pedido_seguinte(api: Api) -> None:
    await _lista(CHEFE, "Outro#BR1")
    await _conectar(CHEFE)
    await _conectar("Outro#BR1")
    assert (await _forcar(api, CHEFE)).status_code == 200

    tirado = await _como(api, "Outro#BR1", "DELETE", "/admin/special-user/CHEFE%23br1")
    assert tirado.json()["removed"] is True, tirado.text
    assert (await _forcar(api, CHEFE)).status_code == 403

    # gravado direto no banco, sem passar pela rota: também vale no pedido seguinte
    await _lista(CHEFE)
    assert (await _forcar(api, CHEFE)).status_code == 200
    await _lista("Outro#BR1")
    assert (await _forcar(api, CHEFE)).status_code == 403


async def test_e266_o_peso_do_voto_le_a_mesma_lista_da_autorizacao(api: Api) -> None:
    await _lista("  Joçé Ação#BR1 ")
    decomposto = unicodedata.normalize("NFD", "JOÇÉ AÇÃO#br1")

    async def peso() -> int:
        url = f"/admin/special-user/{quote(decomposto)}/config"
        resposta = await _como(api, None, "GET", url)
        assert resposta.status_code == 200, resposta.text
        return resposta.json()["voteWeight"]

    assert await peso() == 6  # o mesmo nome, escrito de outro jeito
    await _lista("Outro#BR1")
    assert await peso() == 1  # quem saiu não continua pesando pelo que foi guardado


async def test_e268_cancelar_por_quem_esta_na_lista_usa_uma_conexao(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.application.services.special_user_service import SpecialUserService
    from app.infrastructure.database import session as sessao_do_app
    from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import match_pb2
    from app.interfaces.grpc.servicers.match_servicer import MatchServicer

    await _lista(CHEFE)
    await _conectar(CHEFE)
    pool = sessao_do_app.AsyncSessionLocal.kw["bind"].sync_engine.pool
    presas: list[int] = []
    ler = SpecialUserService._read_special_users

    async def ler_contando(servico: Any) -> Any:
        lida = await ler(servico)
        presas.append(pool.checkedout())
        return lida

    monkeypatch.setattr(SpecialUserService, "_read_special_users", ler_contando)
    await api.enfileirar(nomes())
    partida = await api.formar()
    presas.clear()
    resposta = await _como(api, CHEFE, "DELETE", f"/match/{partida}/cancel")
    assert resposta.status_code == 200, resposta.text
    assert presas == [1], presas

    await api.enfileirar(nomes(base="Out"))
    partida = await api.formar()
    presas.clear()
    contexto = _Contexto(sessao_de(CHEFE))
    resposta_grpc = await MatchServicer().CancelMatch(
        match_pb2.CancelMatchRequest(match_id=partida, summoner_name=CHEFE), contexto
    )
    assert resposta_grpc.success, contexto.detalhe
    assert presas == [1], presas


async def test_e171_incluir_nao_duplica_o_mesmo_nome(api: Api) -> None:
    await _lista(CHEFE)
    await _conectar(CHEFE)

    repetido = await _como(api, CHEFE, "POST", "/admin/special-user/%20chefe%23br1%20")

    assert repetido.json()["added"] is False, repetido.text
    assert json.loads(await _valor("special_users") or "[]") == [CHEFE]


async def test_e171_cancelar_um_dos_dez_alguem_da_lista_ou_ninguem(api: Api) -> None:
    await _lista(CHEFE)
    await _conectar(CHEFE)
    await _conectar(COMUM)
    dez = nomes()
    await api.enfileirar(dez)
    partida = await api.formar()

    estranho = await _como(api, COMUM, "DELETE", f"/match/{partida}/cancel")
    assert estranho.status_code == 403, estranho.text
    assert (await _como(api, None, "POST", f"/match/{partida}/cancel")).status_code == 403
    chefe = await _como(api, CHEFE, "DELETE", f"/match/{partida}/cancel")
    assert chefe.status_code == 200, chefe.text

    outros = nomes(base="Out")
    await api.enfileirar(outros)
    partida = await api.formar()
    de_dentro = await _como(api, outros[0], "POST", f"/match/{partida}/cancel")
    assert de_dentro.status_code == 200, de_dentro.text


class _Contexto:
    def __init__(self, sessao: str | None = None) -> None:
        self.codigo: Any = None
        self.detalhe = ""
        self._sessao = sessao

    def invocation_metadata(self) -> tuple:
        return (("x-custom-session-id", self._sessao),) if self._sessao else ()

    def set_code(self, codigo: Any) -> None:
        self.codigo = codigo

    def set_details(self, detalhe: str) -> None:
        self.detalhe = detalhe


async def test_e171_grpc_cancelar_por_estranho_e_por_quem_esta_na_lista(api: Api) -> None:
    from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import match_pb2
    from app.interfaces.grpc.servicers.match_servicer import MatchServicer

    await _lista(CHEFE)
    await _conectar(CHEFE)
    await _conectar(COMUM)
    await api.enfileirar(nomes())
    partida = await api.formar()

    contexto = _Contexto(sessao_de(COMUM))
    resposta = await MatchServicer().CancelMatch(
        match_pb2.CancelMatchRequest(match_id=partida, summoner_name=COMUM), contexto
    )
    assert not resposta.success
    assert contexto.codigo == grpc.StatusCode.PERMISSION_DENIED

    contexto = _Contexto(sessao_de(CHEFE))
    resposta = await MatchServicer().CancelMatch(
        match_pb2.CancelMatchRequest(match_id=partida, summoner_name=CHEFE), contexto
    )
    assert resposta.success, contexto.detalhe


async def test_e171_grpc_mover_no_discord_e_listar_sessoes_so_para_a_lista(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import discord_pb2
    from app.interfaces.discord import runtime
    from app.interfaces.grpc.servicers import discord_servicer
    from app.interfaces.grpc.servicers.session_servicer import SessionServicer

    def nao_ligar_o_bot(*_: Any, **__: Any) -> None:
        raise AssertionError("o bot foi chamado por quem não podia")

    monkeypatch.setattr(discord_servicer, "_resolve_guild_id", nao_ligar_o_bot)
    monkeypatch.setattr(runtime, "current", nao_ligar_o_bot)
    await _lista(CHEFE)
    await _conectar(COMUM)

    chamadas = [
        (discord_servicer.DiscordServicer().MoveToTeams, discord_pb2.MoveDiscordToTeamsRequest(match_id=1)),
        (discord_servicer.DiscordServicer().MoveToLobby, discord_pb2.MoveDiscordToLobbyRequest(match_id=1)),
        (SessionServicer().GetActiveSessions, SimpleNamespace()),
    ]
    for chamada, pedido in chamadas:
        for sessao, codigo in (
            (None, grpc.StatusCode.UNAUTHENTICATED),
            (sessao_de("Ninguem#BR1"), grpc.StatusCode.UNAUTHENTICATED),
            (sessao_de(COMUM), grpc.StatusCode.PERMISSION_DENIED),
        ):
            contexto = _Contexto(sessao)
            resposta = await chamada(pedido, contexto)
            assert contexto.codigo == codigo, f"{chamada.__name__} {sessao}: {contexto.codigo}"
            if chamada.__name__ == "GetActiveSessions":
                assert list(resposta.sessions) == [] and resposta.total_count == 0
            else:
                assert not resposta.success and resposta.moved_count == 0

    await _conectar(CHEFE)
    lista = await SessionServicer().GetActiveSessions(
        SimpleNamespace(), _Contexto(sessao_de(CHEFE))
    )
    assert {s.summoner_name for s in lista.sessions} == {CHEFE, COMUM}


async def _configuracoes() -> None:
    await _lista(CHEFE)
    await _gravar("discord_token", TOKEN)
    await _gravar("riot_api_key", CHAVE)
    await _gravar("data_dragon_version", "15.1.1")
    await _conectar(CHEFE)
    await _conectar(COMUM)


async def test_e172_jogador_comum_so_recebe_o_que_a_tela_dele_usa(api: Api) -> None:
    await _configuracoes()

    for quem in (COMUM, None):
        resposta = await _como(api, quem, "GET", "/config/settings")
        assert resposta.status_code == 200, resposta.text
        assert resposta.json()["settings"] == {"data_dragon_version": "15.1.1"}
        lista = await _como(api, quem, "GET", "/settings")
        assert lista.status_code == 200, lista.text
        assert [item["key"] for item in lista.json()] == ["data_dragon_version"]
    assert (await _como(api, COMUM, "GET", "/settings/data_dragon_version")).status_code == 200
    negada = await _como(api, COMUM, "GET", "/settings/discord_token")
    assert negada.status_code == 403, negada.text
    for url in ("/admin/settings", "/config/status", "/discord/config", "/admin/logs",
                "/logs/errors", "/logs/stats", "/logs", "/events", "/cache/stats", "/db/stats"):
        resposta = await _como(api, COMUM, "GET", url)
        assert resposta.status_code == 403, f"{url}: {resposta.status_code} {resposta.text}"


async def test_e172_o_valor_de_segredo_nao_volta_para_ninguem(api: Api) -> None:
    await _configuracoes()

    pedidos = [
        ("GET", "/config/settings", None),
        ("GET", "/admin/settings", None),
        ("GET", "/settings/discord_token", None),
        ("GET", "/settings/riot_api_key", None),
        ("PUT", "/config/setting/discord_token", {"value": TOKEN}),
        ("PUT", "/admin/settings/discord_token", {"value": TOKEN}),
        ("PUT", "/settings/riot_api_key", {"value": CHAVE}),
    ]
    for metodo, url, corpo in pedidos:
        resposta = await _como(api, CHEFE, metodo, url, corpo=corpo)
        assert resposta.status_code == 200, f"{url}: {resposta.text}"
        assert "segredo-ficticio" not in resposta.text, f"{metodo} {url}"

    tudo = (await _como(api, CHEFE, "GET", "/config/settings")).json()
    assert {"discord_token", "riot_api_key"} <= set(tudo["configured"])
    assert tudo["settings"]["discord_token"] == ""
    um = (await _como(api, CHEFE, "GET", "/settings/discord_token")).json()
    assert um["value"] == "" and um["configured"] is True


async def test_e172_segredo_em_branco_mantem_o_atual(api: Api) -> None:
    await _configuracoes()

    for url in ("/config/setting/discord_token", "/admin/settings/discord_token",
                "/settings/discord_token"):
        resposta = await _como(api, CHEFE, "PUT", url, corpo={"value": "  "})
        assert resposta.status_code == 200, f"{url}: {resposta.text}"
        assert await _valor("discord_token") == TOKEN, url

    comum = await _como(api, COMUM, "PUT", "/config/setting/discord_token", corpo={"value": "x"})
    assert comum.status_code == 403
    assert await _valor("discord_token") == TOKEN


async def test_e171_queue_refresh_do_jogador_so_le(api: Api) -> None:
    await _lista(CHEFE)
    await _conectar(CHEFE)
    await api.enfileirar([COMUM])
    await consultar(
        "update queue_players set join_time = $1", datetime.now(UTC) - timedelta(hours=3)
    )

    lida = await _como(api, COMUM, "POST", "/queue/refresh")
    assert lida.status_code == 200 and lida.json()["success"], lida.text
    assert len(await consultar("select 1 from queue_players")) == 1

    assert (await _forcar(api, CHEFE)).status_code == 200
    assert len(await consultar("select 1 from queue_players")) == 0


async def test_e171_lcu_configure_da_propria_maquina_ou_da_lista(api: Api) -> None:
    corpo = {"host": "127.0.0.1", "port": 0, "protocol": "https", "password": "ficticia"}

    local = await api.http.post("/lcu/configure", json=corpo)
    assert local.status_code == 200, local.text
    for cabecalho in ("X-Forwarded-For", "X-Real-IP"):
        de_fora = await api.http.post(
            "/lcu/configure", json=corpo, headers={cabecalho: "203.0.113.7"}
        )
        assert de_fora.status_code == 401, f"{cabecalho}: {de_fora.text}"
    # um site aberto no navegador desta máquina chega com a origem dele
    for origem in ("http://site-qualquer.exemplo", "null"):
        de_site = await api.http.post("/lcu/configure", json=corpo, headers={"Origin": origem})
        assert de_site.status_code == 401, f"{origem}: {de_site.text}"


class _Bot:
    def __init__(self) -> None:
        self.vinculos: list[Any] = []

    def add_link(self, vinculo: Any) -> None:
        self.vinculos.append(vinculo)


async def test_e171_auto_link_vincula_so_o_jogador_da_sessao_com_id_valido(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.interfaces.discord import runtime

    bot = _Bot()

    monkeypatch.setattr(runtime, "current", lambda: bot)
    await _conectar(COMUM)

    def url(discord_id: str) -> str:
        return (f"/discord/auto-link?discord_id={discord_id}&discord_username=alguem"
                "&summoner_name=Chefe%23BR1")

    sem_sessao = await _como(api, None, "POST", url("123456789012345678"))
    assert sem_sessao.status_code == 401, sem_sessao.text
    for ruim in ("abc", "123", "1" * 16, "1" * 21, "12345678901234567a", "%D9%A1" * 18):
        resposta = await _como(api, COMUM, "POST", url(ruim))
        assert resposta.status_code == 400, f"{ruim}: {resposta.text}"
        assert "Discord" in resposta.json()["detail"]
    assert not await consultar("select 1 from discord_lol_links")
    assert not bot.vinculos

    certo = await _como(api, COMUM, "POST", url("123456789012345678"))
    assert certo.status_code == 200, certo.text
    linhas = await consultar("select summoner_name from discord_lol_links")
    assert [linha["summoner_name"] for linha in linhas] == [COMUM]


def _exige_a_lista(rota: Any) -> bool:
    from app.interfaces.api.v1.dependencies.admin import require_admin

    def procurar(dependente: Any) -> bool:
        return any(
            filho.call is require_admin or procurar(filho) for filho in dependente.dependencies
        )

    return procurar(rota.dependant) and not getattr(rota.endpoint, "open_to_player", False)


# cópias de admin_router que perdem para settings_router e logs_router; valem em /api/admin/...
ENCOBERTAS = {"GET /api/settings", "PUT /api/settings/{key}", "GET /api/logs"}


async def test_e171_nenhuma_rota_de_administrador_fica_aberta(api: Api) -> None:
    from fastapi.routing import APIRoute

    from app.main import app

    rotas = [
        (metodo, rota)
        for rota in app.routes
        if isinstance(rota, APIRoute)
        for metodo in sorted(rota.methods)
    ]

    def concreto(rota: Any) -> str:
        caminho = rota.path
        for parametro in rota.param_convertors:
            caminho = caminho.replace("{%s}" % parametro, "1")
        return caminho

    # quem responde àquele endereço é a primeira que casa, não a que tem o mesmo texto
    def responde(metodo: str, rota: Any) -> Any:
        return next(o for m, o in rotas if m == metodo and o.path_regex.match(concreto(rota)))

    atendidas = [(f"{m} {r.path}", m, r) for m, r in rotas if responde(m, r) is r]
    engolidas = {
        f"{m} {r.path}" for m, r in rotas if responde(m, r) is not r
    }
    assert engolidas == ENCOBERTAS, "rota registrada que outra responde antes (E257)"
    assert not DO_JOGADOR - {chave for chave, _, _ in atendidas}, "rota que não existe mais"

    abertas = sorted(
        chave for chave, _, rota in atendidas
        if chave not in DO_JOGADOR and chave != SO_DA_MAQUINA and not _exige_a_lista(rota)
    )
    assert not abertas, f"rotas de administrador sem a conferência: {abertas}"

    # e na prática: sem sessão, ninguém passa
    for chave, metodo, rota in atendidas:
        if chave in DO_JOGADOR or chave == SO_DA_MAQUINA:
            continue
        resposta = await api.http.request(metodo, "http://teste" + concreto(rota))
        assert resposta.status_code in (401, 403), f"{chave}: {resposta.status_code}"


async def test_e334_so_quem_esta_na_lista_zera_a_contagem_dos_bots(api: Api) -> None:
    await _lista(CHEFE)
    await _conectar(CHEFE)
    await _conectar(COMUM)

    async def novo_bot() -> str:
        resposta = await _como(api, CHEFE, "POST", "/admin/add-bot")
        assert resposta.status_code == 200, resposta.text
        return resposta.json()["botName"]

    assert [await novo_bot(), await novo_bot()] == ["Bot1", "Bot2"]
    await _como(api, CHEFE, "POST", "/admin/queue/clear")
    comum = await _como(api, COMUM, "POST", "/admin/reset-bot-counter")
    assert comum.status_code == 403, comum.text

    resposta = await _como(api, CHEFE, "POST", "/admin/reset-bot-counter")

    assert resposta.status_code == 200, resposta.text
    assert await novo_bot() == "Bot1"


async def test_e343_limpar_a_fila_avisa_quem_estava_nela(api: Api) -> None:
    await _lista(CHEFE)
    await _conectar(CHEFE)
    dois = nomes(2)
    await api.enfileirar(dois)
    api.eventos.clear()

    resposta = await _como(api, CHEFE, "POST", "/admin/queue/clear")
    recebido = await entregar_fila(api, dois)

    assert resposta.status_code == 200, resposta.text
    for nome in dois:
        assert recebido[nome], f"{nome} saiu e não recebeu nada"
        assert {"summonerName": nome, "reason": "admin_clear"} in recebido[nome][-1]["removed"]
        assert recebido[nome][-1]["data"] == []


async def test_e343_sincronizar_avisa_quem_passou_do_tempo(api: Api) -> None:
    await _lista(CHEFE)
    await _conectar(CHEFE)
    velho, novo = nomes(2)
    await api.enfileirar([velho, novo])
    await consultar(
        "update queue_players set join_time = join_time - interval '3 hours' where summoner_name = $1",
        velho,
    )
    api.eventos.clear()

    resposta = await _forcar(api, CHEFE)
    recebido = await entregar_fila(api, [velho, novo])

    assert resposta.json()["removed_stale"] == 1, resposta.text
    assert recebido[velho], "quem saiu não recebeu nada"
    assert recebido[velho][-1]["removed"] == [{"summonerName": velho, "reason": "stale"}]
    assert [j["summonerName"] for j in recebido[novo][-1]["data"]] == [novo]
