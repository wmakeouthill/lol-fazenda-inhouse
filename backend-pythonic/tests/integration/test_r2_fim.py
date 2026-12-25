"""P24a: nenhum caminho encerra a partida por fora da regra (E351, E393, E395)."""

from __future__ import annotations

import grpc
from conftest import Api, consultar, sessao_de
from test_r2_admin import CHEFE, _conectar, _lista
from test_r2_respostas import _Contexto
from test_r2_votos import DEZ, em_andamento, situacao, vitorias_e_derrotas

from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import game_pb2, match_pb2
from app.interfaces.grpc.servicers.game_servicer import GameServicer
from app.interfaces.grpc.servicers.match_servicer import MatchServicer
from app.interfaces.websocket.handlers.base import IncomingMessage
from app.interfaces.websocket.handlers.game_handler import GameHandler


async def test_e351_um_jogador_so_nao_encerra_pelo_grpc(api: Api):
    partida = await em_andamento(api)
    chamadas = (
        (GameServicer().VoteWinner, game_pb2.VoteWinnerRequest),
        (GameServicer().ReportResult, game_pb2.ReportResultRequest),
    )

    for chamada, pedido in chamadas:
        contexto = _Contexto(sessao_de(DEZ[0]))
        resposta = await chamada(
            pedido(summoner_name=DEZ[0], match_id=partida, winner="blue"), contexto
        )
        assert (resposta.success, contexto.codigo) == (False, grpc.StatusCode.UNIMPLEMENTED)

    assert await situacao(partida) == "in_progress"
    assert await vitorias_e_derrotas() == (0, 0)


async def test_e351_um_jogador_so_nao_encerra_pelo_websocket(api: Api, monkeypatch):
    partida = await em_andamento(api)
    handler = GameHandler(connection_manager=object())
    erros: list[str] = []

    async def erro(_conexao, texto, *_, **__):
        erros.append(texto)

    async def enviar(*_, **__):
        return True

    monkeypatch.setattr(handler, "send_error", erro)
    monkeypatch.setattr(handler, "send_to_connection", enviar)

    await handler._handle_report(IncomingMessage(
        connection_id="c1", summoner_name=DEZ[0], action="game.report",
        data={"matchId": partida, "winner": "blue"},
    ))

    assert erros and "vot" in erros[0].lower()
    assert await situacao(partida) == "in_progress"


async def test_e393_voto_pelo_grpc_e_recusado(api: Api):
    partida = await em_andamento(api)
    contexto = _Contexto(sessao_de(DEZ[0]))

    resposta = await MatchServicer().VoteGameId(
        match_pb2.VoteGameIdRequest(match_id=partida, summoner_name=DEZ[0], game_id=123), contexto
    )

    assert (resposta.success, contexto.codigo) == (False, grpc.StatusCode.UNIMPLEMENTED)
    assert (await consultar("select count(*) from match_votes"))[0][0] == 0


async def test_e395_encerrar_a_forca_conta_lp_como_qualquer_fim(api: Api):
    partida = await em_andamento(api)
    await _lista(CHEFE)
    await _conectar(CHEFE)  # o administrador prova quem é pelo canal do app

    resposta = await api.pedir(
        f"/admin/matches/force-end/{partida}?winner_team=blue", nome=CHEFE
    )

    assert resposta.status_code == 200, resposta.text
    assert await situacao(partida) == "completed"
    assert await vitorias_e_derrotas() == (5, 5)
    mudancas = (await consultar("select lp_changes from custom_matches where id=$1", partida))[0][0]
    assert mudancas and len(mudancas) > 2
