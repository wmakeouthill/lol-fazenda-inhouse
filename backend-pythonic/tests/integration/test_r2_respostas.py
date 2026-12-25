"""O que o servidor responde (E65, E93, E109, E120, E121, textos de E71/E72)."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any

import grpc
import pytest

from tests.integration.conftest import Api, ate, consultar, nomes, sessao_de
from tests.integration.test_r2_cancelamento import _ate_o_decimo_aceite
from tests.integration.test_r2_falhas import _falhar_uma_vez

SESSAO = "player_x__inst_"  # todo valor de sessão dos testes começa assim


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


async def test_e93_as_respostas_nao_entregam_a_sessao_de_ninguem(api: Api) -> None:
    from app.application.services.draft_service import get_draft_service

    dez = nomes()
    partida = await _ate_o_decimo_aceite(api, dez)
    respostas = {
        "partida no aceite": await api.pedir(f"/match/{partida}", None, metodo="GET"),
    }
    assert (await api.aceitar(partida, dez[9])).status_code == 200

    async def comecou() -> bool:
        return partida in get_draft_service()._active_timers

    assert await ate(comecou)
    await api.jogar(partida)
    consultas = {
        "partida": f"/match/{partida}",
        "draft": f"/match/{partida}/draft-session",
        "ativa": f"/queue/my-active-match?summonerName={dez[0].replace('#', '%23')}",
        "fila": "/queue/status",
    }
    for nome, url in consultas.items():
        respostas[nome] = await api.pedir(url, None, dez[0], metodo="GET")
    for nome in dez:
        respostas["confirmação"] = await api.confirmar(partida, nome)

    for nome, resposta in respostas.items():
        assert resposta.status_code == 200, f"{nome}: {resposta.text}"
        assert SESSAO not in resposta.text, nome


async def test_e93_os_avisos_saem_sem_sessao_e_continuam_chegando(api: Api) -> None:
    from app.interfaces.grpc.event_emitter import GrpcEventEmitter

    dez = nomes()
    partida = await api.ate_o_draft(dez)
    emissor = GrpcEventEmitter()
    fila: Any = __import__("asyncio").Queue()
    await emissor.register_listener(dez[0], fila, sessao_de(dez[0]))
    sessoes = {nome: sessao_de(nome) for nome in dez}

    for tipo, dados in (
        ("match.player_accepted", {"match_id": partida, "customSessionId": sessoes[dez[0]],
                                   "customSessionIds": list(sessoes.values())}),
        ("draft.draft_action", {"match_id": partida, **(await api.dados_do_draft(partida)),
                                "customSessionIds": list(sessoes.values())}),
    ):
        await emissor.emit(tipo, dados)
        aviso = fila.get_nowait()
        texto = aviso["payload_json"] if isinstance(aviso, dict) else aviso.payload_json
        assert SESSAO not in texto, tipo
        conteudo = json.loads(texto)
        assert conteudo.get("matchId", conteudo.get("match_id")) == partida


def test_e93_o_websocket_tambem_nao_leva_sessao() -> None:
    from app.interfaces.websocket.connection_manager import (
        WebSocketMessage,
        WebSocketMessageType,
    )

    texto = WebSocketMessage(
        type=WebSocketMessageType.MATCH_FOUND,
        data={"players": [{"summonerName": "A#1", "customSessionId": sessao_de("A#1")}],
              "playerSessionIds": {"A#1": sessao_de("A#1")}},
    ).to_json()

    assert SESSAO not in texto
    assert "A#1" in texto


async def test_e93_a_lista_de_sessoes_ativas_nao_mostra_o_identificador(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.interfaces.grpc.event_emitter import grpc_event_emitter
    from app.interfaces.grpc.servicers.session_servicer import SessionServicer

    monkeypatch.setattr(
        grpc_event_emitter,
        "get_active_sessions",
        lambda: [{"summoner_name": "A#1", "custom_session_id": sessao_de("A#1")}],
    )

    # E171: a lista de sessões passou a ser só para quem está em special_users
    await consultar(
        "insert into settings (settings_key, value) values ('special_users', '[\"A#1\"]')"
    )
    fila: asyncio.Queue = asyncio.Queue()
    await grpc_event_emitter.register_listener("A#1", fila, sessao_de("A#1"))
    try:
        resposta = await SessionServicer().GetActiveSessions(
            SimpleNamespace(), _Contexto(sessao_de("A#1"))
        )
    finally:
        await grpc_event_emitter.unregister_listener("A#1", fila, sessao_de("A#1"))

    assert resposta.total_count == 1
    assert [s.custom_session_id for s in resposta.sessions] == [""]
    assert sessao_de("A#1") not in str(resposta)


async def test_e65_tipo_de_acao_errado_fala_portugues(api: Api) -> None:
    dez = nomes()
    partida = await api.ate_o_draft(dez)
    dados = await api.dados_do_draft(partida)

    resposta = await api.pedir(
        "/match/draft-action",
        {"matchId": partida, "playerId": dados["currentPlayer"], "championId": 1,
         "action": "pick", "actionIndex": 0},
        dados["currentPlayer"],
    )

    assert resposta.status_code == 400
    assert resposta.json()["detail"] == "Agora é a vez de banir."


async def test_e109_campeao_que_nao_existe_nao_e_gravado(api: Api) -> None:
    dez = nomes()
    partida = await api.ate_o_draft(dez)
    vez = (await api.dados_do_draft(partida))["currentPlayer"]

    banir = await api.pedir(
        "/match/draft-action",
        {"matchId": partida, "playerId": vez, "championId": 99999, "action": "ban",
         "actionIndex": 0},
        vez,
    )
    assert banir.status_code == 400, banir.text
    assert (await api.dados_do_draft(partida))["currentIndex"] == 0

    await api.jogar(partida)
    acoes = (await api.dados_do_draft(partida))["actions"]
    quem = next(a["byPlayer"] for a in acoes if a["type"] == "pick")
    editar = await api.pedir(
        f"/draft/{partida}/changePick", {"playerId": quem, "championId": 99999}, quem
    )

    assert editar.status_code == 400, editar.text
    assert 99999 not in [a["championId"] for a in (await api.dados_do_draft(partida))["actions"]]


async def test_e120_sessao_alheia_no_pick_e_no_ban_da_403(api: Api) -> None:
    dez = nomes()
    partida = await api.ate_o_draft(dez)
    vez = (await api.dados_do_draft(partida))["currentPlayer"]
    outro = next(n for n in dez if n != vez)

    resposta = await api.pedir(
        f"/draft/{partida}/ban",
        {"match_id": partida, "summoner_name": vez, "action_type": "ban", "champion_id": 5},
        vez, sessao=sessao_de(outro),
    )

    assert resposta.status_code == 403, resposta.text


async def test_e120_editar_o_pick_diz_o_codigo_certo_sem_vazar_o_erro(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.application.services.draft_persistence_service import DraftPersistenceService

    dez = nomes()
    partida = await api.ate_o_draft(dez)

    async def editar(campeao: int, quem: str):
        return await api.pedir(
            f"/draft/{partida}/changePick", {"playerId": quem, "championId": campeao}, quem
        )

    cedo = await editar(100, dez[0])
    assert cedo.status_code == 400, cedo.text
    await api.jogar(partida)
    acoes = (await api.dados_do_draft(partida))["actions"]
    a, b = [x for x in acoes if x["type"] == "pick"][:2]
    ocupado = await editar(b["championId"], a["byPlayer"])
    with monkeypatch.context() as troca:
        _falhar_uma_vez(troca, DraftPersistenceService, "_update_pick_ban_data")
        falha = await editar(100, a["byPlayer"])

    assert ocupado.status_code == 400
    assert ocupado.json()["detail"] == "Esse campeão já foi escolhido ou banido."
    assert falha.status_code == 500
    assert "banco piscou" not in falha.text


async def test_e72_o_que_o_jogador_le_vem_em_portugues(api: Api) -> None:
    dez = nomes()
    await api.enfileirar(dez)
    partida = await api.formar()
    assert (await api.aceitar(partida, dez[0])).status_code == 200

    de_novo = await api.aceitar(partida, dez[0])
    ocupado = await api.entrar(dez[1])
    cedo = await api.confirmar(partida, dez[0])

    textos = [r.json()["detail"] for r in (de_novo, ocupado, cedo)]
    assert textos == [
        f"Jogador {dez[0]} já aceitou a partida",
        f"Jogador {dez[1]} está com uma partida para aceitar",
        "Essa ação não vale na etapa atual da partida.",
    ]


async def test_e120_grpc_fora_da_vez_e_recusa_vencida_nao_sao_erro_interno(api: Api) -> None:
    from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import draft_pb2, match_pb2
    from app.interfaces.grpc.servicers.draft_servicer import DraftServicer
    from app.interfaces.grpc.servicers.match_servicer import MatchServicer

    dez = nomes()
    partida = await api.ate_o_draft(dez)
    vez = (await api.dados_do_draft(partida))["currentPlayer"]
    outro = next(n for n in dez if n != vez)

    fora_da_vez = _Contexto(sessao_de(outro))
    await DraftServicer().BanChampion(
        draft_pb2.BanChampionRequest(summoner_name=outro, match_id=partida, champion_id=1),
        fora_da_vez,
    )
    atrasada = _Contexto(sessao_de(dez[0]))
    await MatchServicer().DeclineMatch(
        match_pb2.DeclineMatchRequest(summoner_name=dez[0], match_id=partida), atrasada
    )

    assert fora_da_vez.codigo == grpc.StatusCode.FAILED_PRECONDITION, fora_da_vez.detalhe
    assert atrasada.codigo == grpc.StatusCode.NOT_FOUND, atrasada.detalhe


async def test_e121_o_tique_do_cronometro_nao_carrega_o_draft(api: Api) -> None:
    from app.interfaces.grpc.event_emitter import GrpcEventEmitter

    dez = nomes()
    partida = await api.ate_o_draft(dez)

    _, aviso = await GrpcEventEmitter()._normalize_event(
        "draft.timer", {"match_id": partida, "seconds": 10, "version": 3}
    )

    assert aviso["recipients"] and aviso["customSessionIds"]
    assert "pickBanData" not in aviso and "teams" not in aviso
