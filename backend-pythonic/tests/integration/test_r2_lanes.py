"""Lanes do começo ao fim (E327, E333, E335): fila, partida, aceite, draft, confirmação, jogo."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from tests.integration.conftest import Api, ate, consultar, nomes, sessao_de
from tests.integration.test_r2_admin import CHEFE, _conectar, _lista
from tests.unit.test_matchmaking_service import DISPUTA

ROTAS = ["top", "jungle", "mid", "adc", "support"]
# 3 pedem o meio (2 cabem), com "bot" no lugar de "adc" como o seletor mostra
PEDIDOS = [
    ("mid", "top"), ("mid", "top"), ("mid", "jungle"), ("jungle", "support"), ("support", "bot"),
    ("top", "mid"), ("top", "fill"), ("bot", "support"), ("bot", "top"), ("fill", "fill"),
]


def _lane(valor: str) -> str:
    return "adc" if valor == "bot" else valor


async def _enfileirar(api: Api, gente: list[str]) -> None:
    for nome, (primeira, segunda) in zip(gente, PEDIDOS):
        resposta = await api.pedir(
            "/queue/join",
            {"summonerName": nome, "customSessionId": sessao_de(nome),
             "primaryLane": primeira, "secondaryLane": segunda},
            nome,
        )
        assert resposta.status_code == 201, resposta.text


def _dos_times(dados: Any) -> dict[str, tuple[str, str]]:
    """Nome -> (lane, selo) de um aviso ou de uma resposta que traga os dois times."""
    if isinstance(dados, str):
        dados = json.loads(dados)
    achados: dict[str, tuple[str, str]] = {}

    def andar(no: Any) -> None:
        if isinstance(no, dict):
            if no.get("summonerName") and no.get("assignedLane"):
                achados[no["summonerName"]] = (_lane(no["assignedLane"]), no.get("laneBadge"))
            for filho in no.values():
                andar(filho)
        elif isinstance(no, list):
            for filho in no:
                andar(filho)

    andar(dados)
    return achados


async def _gravado(partida: int, coluna: str) -> dict[str, tuple[str, str]]:
    linha = await consultar(f"select {coluna} from custom_matches where id = $1", partida)
    return _dos_times(linha[0][coluna])


async def test_a_lane_e_o_selo_sao_os_mesmos_da_fila_ao_jogo(api: Api) -> None:
    from app.application.services.draft_service import get_draft_service

    dez = nomes()
    await _enfileirar(api, dez)
    partida = await api.formar()

    na_formacao = await _gravado(partida, "participants_data")
    assert sorted(na_formacao) == dez
    assert [selo for _, selo in na_formacao.values()].count("autofill") == 0, na_formacao
    assert na_formacao[dez[9]][1] == "primary"  # aceita qualquer uma: nunca é autofill

    encontrada = next(d for e, d in api.eventos if e == "match.found")
    assert _dos_times(encontrada) == na_formacao

    for nome in dez:
        assert (await api.aceitar(partida, nome)).status_code == 200

    async def comecou() -> bool:
        return partida in get_draft_service()._active_timers

    assert await ate(comecou), "o draft não começou"
    assert await _gravado(partida, "pick_ban_data") == na_formacao

    await api.jogar(partida)
    assert await _gravado(partida, "pick_ban_data") == na_formacao
    for nome in dez:
        resposta = await api.confirmar(partida, nome)
        assert resposta.status_code == 200, resposta.text

    async def em_jogo() -> bool:
        linha = await consultar("select status from custom_matches where id = $1", partida)
        return linha[0]["status"] == "in_progress"

    assert await ate(em_jogo)
    assert await _gravado(partida, "pick_ban_data") == na_formacao
    assert await _gravado(partida, "participants_data") == na_formacao
    com_times = [(e, lidos) for e, d in api.eventos if len(lidos := _dos_times(d)) == 10]
    assert {e for e, lidos in com_times if lidos != na_formacao} == set()


async def test_cancelada_volta_a_fila_com_as_mesmas_lanes_e_o_mesmo_lugar(api: Api) -> None:
    onze = nomes(11)
    await _enfileirar(api, onze[:10])
    await api.enfileirar(onze[10:])
    partida = await api.formar()
    primeira = await _pedidos_gravados(partida)
    for nome in onze[:10]:
        if nome != onze[3]:
            assert (await api.aceitar(partida, nome)).status_code == 200
    recusa = await api.pedir(
        "/match/decline", {"matchId": partida, "summonerName": onze[3]}, onze[3]
    )
    assert recusa.status_code == 200, recusa.text

    async def voltaram() -> bool:
        return len(await consultar("select 1 from queue_players")) == 10

    assert await ate(voltaram)
    segunda = await _pedidos_gravados(await api.formar())

    nove = [n for n in onze[:10] if n != onze[3]]
    assert {n: segunda[n] for n in nove} == {n: primeira[n] for n in nove}
    assert segunda[onze[10]][:2] == ("fill", "fill")


async def _pedidos_gravados(partida: int) -> dict[str, tuple]:
    linha = await consultar("select participants_data from custom_matches where id = $1", partida)
    return {
        p["summonerName"]: (p["primaryLane"], p["secondaryLane"], p["joinTime"])
        for p in json.loads(linha[0]["participants_data"])
    }


async def _entrar_na_disputa(api: Api, dez: list[str]) -> None:
    for nome, (primeira, segunda) in zip(dez, DISPUTA):
        resposta = await api.pedir(
            "/queue/join",
            {"summonerName": nome, "customSessionId": sessao_de(nome),
             "primaryLane": primeira, "secondaryLane": segunda},
            nome,
        )
        assert resposta.status_code == 201, resposta.text


async def _gravar_autofill(nome: str, status: str) -> None:
    """Uma partida em que `nome` pediu meio ou selva e levou suporte."""
    jogador = await consultar("select id from players where summoner_name = $1", nome)
    await consultar(
        "insert into custom_matches (team1_players_json, team2_players_json, status, "
        "average_mmr_team1, average_mmr_team2, game_mode, detected_by_lcu, participants_data) "
        "values ('[]', '[]', $1, 0, 0, 'CLASSIC', false, $2::json)",
        status,
        json.dumps([{
            "playerId": jogador[0]["id"], "summonerName": nome, "assignedLane": "support",
            "primaryLane": "mid", "secondaryLane": "jungle",
        }]),
    )


async def _esvaziar_fila() -> None:
    await consultar("delete from queue_players")
    await consultar("update players set state = 'idle'")


async def test_o_rodizio_le_as_partidas_que_comecaram(api: Api) -> None:
    dez = nomes()

    async def formar_com_historico(status: str) -> str:
        await consultar("delete from custom_matches")
        await _esvaziar_fila()
        await _entrar_na_disputa(api, dez)
        await _gravar_autofill(dez[4], status)
        # uma partida antiga sem participantes não pode derrubar a consulta
        await consultar(
            "insert into custom_matches (team1_players_json, team2_players_json, status, "
            "average_mmr_team1, average_mmr_team2, game_mode, detected_by_lcu, participants_data) "
            "values ('[]', '[]', 'completed', 0, 0, 'CLASSIC', false, 'null'::json)"
        )
        partida = await api.formar()
        return (await _gravado(partida, "participants_data"))[dez[4]][0]

    # cria os jogadores antes de apagar partidas entre um cenário e outro
    assert await formar_com_historico("cancelled") != "mid"  # o último da fila, sem crédito
    assert await formar_com_historico("completed") == "mid"
    assert await formar_com_historico("in_progress") == "mid"


def _partida_do_lol(dez: list[str]) -> dict[str, Any]:
    """A última partida do LoL, como o cliente a manda ao administrador para simular."""
    return {
        "gameId": 1, "gameDuration": 1800, "gameMode": "CLASSIC",
        "participants": [
            {"participantId": i + 1, "teamId": 100 if i < 5 else 200, "championId": i + 1}
            for i in range(10)
        ],
        "participantIdentities": [
            {"participantId": i + 1,
             "player": dict(zip(("gameName", "tagLine"), nome.split("#")))}
            for i, nome in enumerate(dez)
        ],
    }


async def test_e339_partida_simulada_nao_gasta_vaga_do_rodizio(api: Api) -> None:
    await _lista(CHEFE)
    await _conectar(CHEFE)
    dez = nomes()
    await _entrar_na_disputa(api, dez)  # cria os jogadores
    await _esvaziar_fila()
    await _gravar_autofill(dez[4], "completed")
    for _ in range(5):  # as 5 vagas do rodízio
        resposta = await api.pedir("/admin/simulate-last-match", _partida_do_lol(dez), CHEFE)
        assert resposta.status_code == 200, resposta.text
        await consultar("update custom_matches set status = 'completed' where status = 'in_progress'")
        await consultar("update players set state = 'idle'")
    await _entrar_na_disputa(api, dez)

    partida = await api.formar()

    assert (await _gravado(partida, "participants_data"))[dez[4]][0] == "mid"


@pytest.mark.parametrize("lane,gravada", [("bot", "adc"), ("meio", None)])
async def test_e337_no_websocket_bot_vale_adc_e_lane_desconhecida_e_recusada(
    api: Api, lane: str, gravada: str | None
) -> None:
    from app.interfaces.websocket.handlers.base import IncomingMessage
    from app.interfaces.websocket.handlers.queue_handler import QueueHandler

    tratador = QueueHandler(AsyncMock())
    tratador.send_error = AsyncMock()

    await tratador.handle(IncomingMessage("c1", "Ana#BR1", "queue.join", {"primaryLane": lane}))

    linhas = await consultar("select primary_lane from queue_players")
    assert [r["primary_lane"] for r in linhas] == ([gravada] if gravada else [])
    if gravada is None:
        assert "Posição desconhecida: meio" in tratador.send_error.await_args.args[1]


def _contexto(nome: str) -> SimpleNamespace:
    ctx = SimpleNamespace(codigo=None, detalhe="")
    ctx.invocation_metadata = lambda: (("x-custom-session-id", sessao_de(nome)),)
    ctx.set_code = lambda codigo: setattr(ctx, "codigo", codigo)
    ctx.set_details = lambda texto: setattr(ctx, "detalhe", texto)
    return ctx


async def test_e333_no_grpc_bot_vale_adc_e_lane_desconhecida_e_recusada(api: Api) -> None:
    from app.interfaces.grpc.servicers.queue_servicer import QueueServicer

    async def entrar(nome: str, primeira: str, segunda: str):
        ctx = _contexto(nome)
        resposta = await QueueServicer().JoinQueue(
            SimpleNamespace(
                summoner_name=nome, primary_lane=primeira, secondary_lane=segunda, region="br1"
            ),
            ctx,
        )
        return resposta, ctx

    boa, _ = await entrar("Ana#BR1", "bot", "")
    ruim, ctx = await entrar("Bia#BR1", "mid", "meio")

    assert boa.success
    linhas = await consultar("select summoner_name, primary_lane, secondary_lane from queue_players")
    assert [tuple(r) for r in linhas] == [("Ana#BR1", "adc", "fill")]
    assert not ruim.success
    assert "Posição desconhecida: meio" in ctx.detalhe
    assert "Posição desconhecida: meio" in ruim.message


async def test_e333_no_rest_lane_desconhecida_e_recusada_em_portugues(api: Api) -> None:
    resposta = await api.pedir(
        "/queue/join",
        {"summonerName": "Ana#BR1", "customSessionId": sessao_de("Ana#BR1"), "primaryLane": "meio"},
        "Ana#BR1",
    )

    assert resposta.status_code == 422, resposta.text
    assert "Posição desconhecida: meio" in resposta.text
    assert await consultar("select 1 from queue_players") == []


async def test_e335_criacao_forcada_pelo_administrador_chega_ao_draft(api: Api) -> None:
    from app.application.services.draft_service import get_draft_service

    await _lista(CHEFE)
    await _conectar(CHEFE)
    dez = nomes()
    await _enfileirar(api, dez)

    resposta = await api.pedir("/admin/queue/force-match", dez, CHEFE)

    assert resposta.status_code == 200, resposta.text
    partida = resposta.json()["match_id"]
    gravado = await _gravado(partida, "participants_data")
    assert [gravado[n][0] for n in dez] == ROTAS * 2  # os times e lanes que o administrador deu
    assert gravado[dez[0]][1] == "secondary"  # pediu meio e topo, e levou o topo
    assert gravado[dez[2]][1] == "primary"  # pediu o meio, e levou o meio
    assert gravado[dez[3]][1] == "autofill"  # pediu selva e suporte, e levou o atirador
    assert await consultar("select 1 from queue_players") == []
    for nome in dez:
        assert (await api.aceitar(partida, nome)).status_code == 200

    async def comecou() -> bool:
        return partida in get_draft_service()._active_timers

    assert await ate(comecou), "o draft não começou"


async def test_e335_forcar_com_quem_nao_esta_na_fila_e_recusado_sem_criar_nada(api: Api) -> None:
    await _lista(CHEFE)
    await _conectar(CHEFE)
    dez = nomes()
    await _enfileirar(api, dez[:9])

    resposta = await api.pedir("/admin/queue/force-match", dez, CHEFE)

    assert 400 <= resposta.status_code < 500, resposta.text
    assert dez[9] in resposta.text
    assert await consultar("select 1 from custom_matches") == []
    assert len(await consultar("select 1 from queue_players")) == 9
    comum = await api.pedir("/admin/queue/force-match", dez, dez[0])
    assert comum.status_code in (401, 403), comum.text
