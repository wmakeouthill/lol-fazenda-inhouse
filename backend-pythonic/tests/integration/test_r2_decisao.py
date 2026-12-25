"""P24h: os 10 declaram o vencedor ou cancelam por voto (matriz V1 a V16)."""

from __future__ import annotations

import asyncio
import importlib
import json

import grpc
import pytest
from conftest import Api, ate, consultar, sessao_de
from test_r2_admin import _conectar
from test_r2_relatos import admin, jogo_do_lol, relatar, relatar_todos, times
from test_r2_respostas import _Contexto
from test_r2_votos import (
    DEZ,
    alguem_esperando_trava,
    em_andamento,
    executar,
    reiniciar_servidor,
    situacao,
    so_estas_pessoas,
    vitorias_e_derrotas,
)

from app.application.services.match_vote_flow_service import MatchVoteFlowService
from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import match_pb2
from app.interfaces.grpc.servicers.match_servicer import MatchServicer

# o pacote exporta o roteador com o mesmo nome do módulo
match_router = importlib.import_module("app.interfaces.api.v1.match_router")

CHEFE = "Chefe#BR1"
FORA = "Fora#BR1"


async def escolher(api: Api, partida: int, nome: str, escolha: str | None, **extra):
    return await api.pedir(
        f"/match/{partida}/vote", {"summonerName": nome, "choice": escolha}, nome, **extra
    )


async def todos_escolhem(api: Api, partida: int, nomes: list[str], escolha: str) -> None:
    for nome in nomes:
        resposta = await escolher(api, partida, nome, escolha)
        assert resposta.status_code == 200, resposta.text


async def placar(api: Api, partida: int, nome: str, escolha: str | None) -> dict:
    resposta = await escolher(api, partida, nome, escolha)
    assert resposta.status_code == 200, resposta.text
    return resposta.json()["decisionVotes"]


async def chefes(*quem: str) -> None:
    """Na lista e com o app conectado: sem isso o servidor não sabe quem pede."""
    await admin(*quem)
    for nome in quem:
        await _conectar(nome)


async def cancelar(api: Api, partida: int, nome: str, metodo: str = "POST"):
    return await api.pedir(f"/match/{partida}/cancel", nome=nome, metodo=metodo)


async def cancelar_grpc(partida: int, nome: str) -> tuple[bool, _Contexto]:
    contexto = _Contexto(sessao_de(nome))
    resposta = await MatchServicer().CancelMatch(
        match_pb2.CancelMatchRequest(match_id=partida, summoner_name=nome), contexto
    )
    return resposta.success, contexto


async def forcar(api: Api, partida: int, lado: str | None, quem: str = CHEFE):
    consulta = f"?winner_team={lado}" if lado else ""
    return await api.pedir(f"/admin/matches/force-end/{partida}{consulta}", nome=quem)


async def resultado(partida: int) -> tuple[int | None, str | None]:
    linha = (await consultar(
        "select winner_team, linked_results from custom_matches where id = $1", partida
    ))[0]
    return linha["winner_team"], json.loads(linha["linked_results"] or "{}").get("completedBy")


async def linhas(partida: int) -> list[tuple]:
    """(relato do LoL, escolha à mão) de cada linha, na ordem em que nasceram."""
    return [
        (linha["lcu_game_id"], linha["choice"])
        for linha in await consultar(
            "select lcu_game_id, choice from match_votes where match_id = $1 order by id", partida
        )
    ]


def avisos(api: Api, evento: str) -> list:
    return [dados for nome, dados in api.eventos if nome == evento]


def portao(monkeypatch, alvo, nome: str) -> tuple[list[int], asyncio.Event]:
    """Segura quem passou por `alvo.nome` (com a partida travada) até abrir."""
    chegaram: list[int] = []
    aberto = asyncio.Event()
    original = getattr(alvo, nome)

    async def esperar(*args, **kwargs):
        resposta = await original(*args, **kwargs)
        chegaram.append(1)
        await aberto.wait()
        return resposta

    monkeypatch.setattr(alvo, nome, esperar)
    return chegaram, aberto


async def juntos(chegaram, aberto, primeiro, segundo):
    """O primeiro para no portão; o segundo chega e espera a vez na trava."""

    async def chegou() -> bool:
        return bool(chegaram)

    antes = asyncio.create_task(primeiro)
    assert await ate(chegou)
    depois = asyncio.create_task(segundo)

    async def esperando() -> bool:
        return depois.done() or await alguem_esperando_trava()

    assert await ate(esperando)
    aberto.set()
    return await asyncio.wait_for(antes, 30), await asyncio.wait_for(depois, 30)


async def test_v1_cancela_no_sexto_voto_e_o_lp_nao_muda(api: Api):
    partida = await em_andamento(api)
    await todos_escolhem(api, partida, DEZ[:5], "cancel")
    antes = await situacao(partida)

    sexto = await escolher(api, partida, DEZ[5], "cancel")
    atrasado = await escolher(api, partida, DEZ[6], "cancel")

    assert antes == "in_progress"
    assert sexto.json()["closed"] is True, sexto.text
    assert sexto.json()["matchStatus"] == "cancelled"
    assert atrasado.status_code == 409, atrasado.text
    assert await situacao(partida) == "cancelled"
    assert await vitorias_e_derrotas() == (0, 0)
    assert len(avisos(api, "game.cancelled")) == 1


async def test_v2_seis_no_mesmo_time_encerram_uma_vez_com_lp(api: Api):
    partida = await em_andamento(api)
    await todos_escolhem(api, partida, DEZ[:5], "red")
    antes = await situacao(partida)

    sexto = await escolher(api, partida, DEZ[5], "red")

    assert antes == "in_progress"
    assert sexto.json()["closed"] is True, sexto.text
    assert await situacao(partida) == "completed"
    assert await resultado(partida) == (2, DEZ[5])
    assert await vitorias_e_derrotas() == (5, 5)
    assert len(avisos(api, "game.ended")) == 1


@pytest.mark.parametrize("quem", [DEZ[1], CHEFE], ids=["dentro", "fora"])
@pytest.mark.parametrize("escolha", ["blue", "cancel"])
async def test_v3_administrador_decide_sozinho(api: Api, quem: str, escolha: str):
    await chefes(quem)
    partida = await em_andamento(api)

    resposta = await escolher(api, partida, quem, escolha)

    assert resposta.status_code == 200, resposta.text
    assert resposta.json()["closed"] is True
    assert await situacao(partida) == ("cancelled" if escolha == "cancel" else "completed")


async def test_v4_vale_so_a_ultima_escolha_e_a_revisao_so_cresce(api: Api):
    partida = await em_andamento(api)
    await todos_escolhem(api, partida, DEZ[:5], "blue")
    cinco = await placar(api, partida, DEZ[4], "blue")  # repetido não soma

    trocou = await placar(api, partida, DEZ[0], "cancel")
    retirou = await placar(api, partida, DEZ[1], None)
    voltou = await placar(api, partida, DEZ[5], "blue")

    assert (cinco["blue"]["votes"], cinco["required"]) == (5, 6)
    assert (trocou["blue"]["votes"], trocou["cancel"]["voters"]) == (4, [DEZ[0]])
    assert retirou["blue"]["voters"] == [DEZ[2], DEZ[3], DEZ[4]]
    assert voltou["blue"]["votes"] == 4
    assert cinco["revision"] < trocou["revision"] < retirou["revision"] < voltou["revision"]
    assert await situacao(partida) == "in_progress"


async def test_v4_trocar_no_sexto_conta_a_escolha_nova(api: Api):
    partida = await em_andamento(api)
    await todos_escolhem(api, partida, DEZ[:5], "cancel")
    await todos_escolhem(api, partida, DEZ[5:6], "red")

    troca = await escolher(api, partida, DEZ[5], "cancel")

    assert troca.json()["closed"] is True, troca.text
    assert await situacao(partida) == "cancelled"


async def test_v3_quem_vira_administrador_depois_de_votar_decide_ao_repetir(api: Api):
    partida = await em_andamento(api)
    antes = await placar(api, partida, DEZ[0], "blue")
    await admin(DEZ[0])  # entrou na lista com o voto já dado

    repetido = await escolher(api, partida, DEZ[0], "blue")

    assert repetido.status_code == 200, repetido.text
    corpo = repetido.json()
    assert (corpo["closed"], corpo["decisionVotes"]["blue"]["votes"]) == (True, 6), corpo
    assert corpo["decisionVotes"]["revision"] > antes["revision"]
    assert (await resultado(partida))[0] == 1


async def test_v5_dois_sextos_votos_juntos_fecham_uma_vez(api: Api, monkeypatch):
    partida = await em_andamento(api)
    await todos_escolhem(api, partida, DEZ[:5], "blue")
    chegaram, aberto = portao(monkeypatch, MatchVoteFlowService, "_store_choice")

    sexto, setimo = await juntos(
        chegaram, aberto,
        escolher(api, partida, DEZ[5], "blue"), escolher(api, partida, DEZ[6], "blue"),
    )

    assert (sexto.status_code, setimo.status_code) == (200, 409), setimo.text
    assert await vitorias_e_derrotas() == (5, 5)
    assert len(avisos(api, "game.ended")) == 1


async def test_v6_cinco_a_cinco_fica_aberta(api: Api):
    partida = await em_andamento(api)
    await todos_escolhem(api, partida, DEZ[:5], "blue")
    await todos_escolhem(api, partida, DEZ[5:9], "red")

    fim = await placar(api, partida, DEZ[9], "red")

    assert (fim["blue"]["votes"], fim["red"]["votes"], fim["required"]) == (5, 5, 6)
    assert await situacao(partida) == "in_progress"


@pytest.mark.parametrize("primeiro", ["cancelar", "vencedor"])
async def test_v7_sexto_de_cancelar_junto_com_sexto_de_vencedor(api: Api, monkeypatch, primeiro):
    partida = await em_andamento(api)
    await todos_escolhem(api, partida, DEZ[:5], "cancel")
    await todos_escolhem(api, partida, DEZ[5:], "blue")
    chegaram, aberto = portao(monkeypatch, MatchVoteFlowService, "_store_choice")
    # cada sexto é alguém que muda de lado
    cancelar_ = escolher(api, partida, DEZ[5], "cancel")
    vencer = escolher(api, partida, DEZ[0], "blue")
    ordem = (cancelar_, vencer) if primeiro == "cancelar" else (vencer, cancelar_)

    venceu, perdeu = await juntos(chegaram, aberto, *ordem)

    assert (venceu.status_code, perdeu.status_code) == (200, 409), perdeu.text
    assert await situacao(partida) == ("cancelled" if primeiro == "cancelar" else "completed")


@pytest.mark.parametrize("primeiro", ["mao", "relato"])
async def test_v8_sexto_voto_a_mao_junto_com_o_sexto_relato(api: Api, monkeypatch, primeiro):
    partida = await em_andamento(api)
    jogo = jogo_do_lol(*await times(partida))  # o jogo diz: time azul
    await relatar_todos(api, partida, DEZ[:5], jogo)
    await todos_escolhem(api, partida, DEZ[:5], "red")
    mao = escolher(api, partida, DEZ[5], "red")
    relato = relatar(api, partida, DEZ[6], jogo)
    if primeiro == "mao":
        chegaram, aberto = portao(monkeypatch, MatchVoteFlowService, "_store_choice")
        venceu, perdeu = await juntos(chegaram, aberto, mao, relato)
    else:
        chegaram, aberto = portao(monkeypatch, MatchVoteFlowService, "_store_vote")
        venceu, perdeu = await juntos(chegaram, aberto, relato, mao)

    assert (venceu.status_code, perdeu.status_code) == (200, 409), perdeu.text
    assert (await resultado(partida))[0] == (2 if primeiro == "mao" else 1)
    assert await vitorias_e_derrotas() == (5, 5)
    assert [jogo_ for jogo_, _ in await linhas(partida)].count(jogo["gameId"]) >= 5


async def test_v9_relato_e_escolha_ficam_lado_a_lado_nas_duas_ordens(api: Api):
    partida = await em_andamento(api)
    jogo = jogo_do_lol(*await times(partida))
    numero = jogo["gameId"]

    await todos_escolhem(api, partida, DEZ[:1], "red")
    assert (await relatar(api, partida, DEZ[0], jogo)).status_code == 200
    assert (await relatar(api, partida, DEZ[1], jogo)).status_code == 200
    depois = await escolher(api, partida, DEZ[1], "cancel")

    assert depois.status_code == 200, depois.text
    assert await linhas(partida) == [(numero, "red"), (numero, "cancel")]


async def test_v9_escolha_a_mao_nao_mexe_nos_numeros_da_votacao_do_jogo(api: Api):
    partida = await em_andamento(api)

    await todos_escolhem(api, partida, DEZ[:2], "blue")

    aviso = avisos(api, "match_vote_progress")[-1]
    assert (aviso["votedPlayers"], aviso["votedCount"], aviso["voteCounts"]) == ([], 0, {})
    assert aviso["decisionVotes"]["blue"]["voters"] == DEZ[:2]
    assert DEZ[9] in aviso["recipients"]
    assert (await api.pedir(f"/match/{partida}/votes", metodo="GET")).json() == {}
    assert avisos(api, "match_vote_update") == []


async def test_v10_reinicio_no_meio_mantem_votos_e_placar(api: Api, monkeypatch):
    partida = await em_andamento(api)
    await todos_escolhem(api, partida, DEZ[:4], "cancel")
    antes = await placar(api, partida, DEZ[4], "cancel")
    reiniciar_servidor(monkeypatch)

    sexto = await escolher(api, partida, DEZ[5], "cancel")

    assert antes["cancel"]["votes"] == 5
    assert sexto.json()["closed"] is True, sexto.text
    assert sexto.json()["decisionVotes"]["revision"] > antes["revision"]


async def test_v11_reabrir_o_app_traz_o_placar_e_o_proprio_voto(api: Api):
    partida = await em_andamento(api)
    esperado = await placar(api, partida, DEZ[0], "red")

    ativa = await api.pedir(
        f"/queue/my-active-match?summonerName={DEZ[0].replace('#', '%23')}",
        nome=DEZ[0], metodo="GET",
    )

    assert ativa.status_code == 200, ativa.text
    assert ativa.json()["decisionVotes"] == esperado
    assert esperado["red"]["voters"] == [DEZ[0]]


async def test_v12_gente_de_fora_e_sessao_de_outro_sao_recusados(api: Api):
    await chefes(CHEFE)
    partida = await em_andamento(api)
    await _conectar(FORA)

    fora = await escolher(api, partida, FORA, "cancel")
    alheia = await escolher(api, partida, DEZ[0], "cancel", sessao=sessao_de(DEZ[1]))

    assert (fora.status_code, alheia.status_code) == (400, 400), (fora.text, alheia.text)
    assert "não está na partida" in fora.json()["detail"]
    assert await linhas(partida) == []


async def test_v13_fora_de_andamento_nao_aceita_voto(api: Api):
    partida = await api.ate_o_draft(DEZ)
    no_draft = await escolher(api, partida, DEZ[0], "cancel")
    cancelou = await cancelar(api, partida, DEZ[0])

    depois = await escolher(api, partida, DEZ[0], "blue")

    assert no_draft.status_code == 409, no_draft.text
    assert cancelou.status_code == 200, cancelou.text  # no draft cancela como hoje
    assert depois.status_code == 409, depois.text
    assert await linhas(partida) == []


async def test_v13_concluida_nao_aceita_voto(api: Api):
    await chefes(CHEFE)
    partida = await em_andamento(api)
    assert (await forcar(api, partida, "blue")).status_code == 200

    resposta = await escolher(api, partida, DEZ[0], None)

    assert resposta.status_code == 409, resposta.text


@pytest.mark.parametrize("metodo", ["POST", "DELETE"])
async def test_v14_cancelar_direto_em_andamento_vira_um_voto(api: Api, metodo: str):
    partida = await em_andamento(api)

    primeiro = await cancelar(api, partida, DEZ[0], metodo)
    repetido = await cancelar(api, partida, DEZ[0], metodo)
    segundo = await cancelar(api, partida, DEZ[1], metodo)

    assert [r.status_code for r in (primeiro, repetido, segundo)] == [409, 409, 409]
    assert primeiro.json()["detail"] == "Seu voto para cancelar foi registrado: 1 de 6."
    assert repetido.json()["detail"] == "Seu voto para cancelar foi registrado: 1 de 6."
    assert segundo.json()["detail"] == "Seu voto para cancelar foi registrado: 2 de 6."
    assert await situacao(partida) == "in_progress"
    assert avisos(api, "match_vote_progress")[-1]["decisionVotes"]["cancel"]["votes"] == 2


async def test_v14_pelo_grpc_vira_voto_com_texto_e_o_sexto_cancela(api: Api):
    partida = await em_andamento(api)
    sucesso, contexto = await cancelar_grpc(partida, DEZ[0])
    await todos_escolhem(api, partida, DEZ[1:5], "cancel")

    sexto, ultimo = await cancelar_grpc(partida, DEZ[5])

    assert (sucesso, contexto.codigo) == (False, grpc.StatusCode.FAILED_PRECONDITION)
    assert contexto.detalhe == "Seu voto para cancelar foi registrado: 1 de 6."
    assert sexto is True, ultimo.detalhe
    assert await situacao(partida) == "cancelled"


async def test_v14_o_sexto_cancelar_direto_responde_sucesso(api: Api):
    partida = await em_andamento(api)
    await todos_escolhem(api, partida, DEZ[:5], "cancel")

    sexto = await cancelar(api, partida, DEZ[5])

    assert sexto.status_code == 200, sexto.text
    assert sexto.json()["status"] == "cancelled"


async def test_v14_clique_do_draft_que_chega_depois_de_comecar_e_voto(api: Api, monkeypatch):
    partida = await api.ate_o_draft(DEZ)
    await api.jogar(partida)
    # a permissão é conferida no draft; o resto do pedido só anda com a partida em andamento
    chegaram, aberto = portao(monkeypatch, match_router, "_authorize_cancel_caller")

    async def chegou() -> bool:
        return bool(chegaram)

    clique = asyncio.create_task(cancelar(api, partida, DEZ[0]))
    assert await ate(chegou)
    for nome in DEZ:
        assert (await api.confirmar(partida, nome)).status_code == 200
    aberto.set()
    resposta = await asyncio.wait_for(clique, 30)

    assert resposta.status_code == 409, resposta.text
    assert await situacao(partida) == "in_progress"


@pytest.mark.parametrize("quem", [DEZ[1], CHEFE], ids=["dentro", "fora"])
@pytest.mark.parametrize("caminho", ["rest", "grpc"])
async def test_v3_administrador_cancela_direto(api: Api, quem: str, caminho: str):
    await chefes(quem)
    partida = await em_andamento(api)

    if caminho == "rest":
        resposta = await cancelar(api, partida, quem)
        assert resposta.status_code == 200, resposta.text
    else:
        sucesso, contexto = await cancelar_grpc(partida, quem)
        assert sucesso is True, contexto.detalhe

    assert await situacao(partida) == "cancelled"


async def test_v16_com_quatro_pessoas_vale_com_as_quatro(api: Api):
    partida = await em_andamento(api)
    await so_estas_pessoas(partida, DEZ[:4])
    await todos_escolhem(api, partida, DEZ[:2], "blue")
    terceiro = await placar(api, partida, DEZ[2], "blue")

    quarto = await escolher(api, partida, DEZ[3], "blue")

    assert terceiro["required"] == 4
    assert quarto.json()["closed"] is True, quarto.text


async def test_sem_escolha_e_sem_jogo_o_voto_e_invalido(api: Api):
    partida = await em_andamento(api)

    vazio = await api.pedir(f"/match/{partida}/vote", {"summonerName": DEZ[0]}, DEZ[0])
    errado = await escolher(api, partida, DEZ[0], "verde")

    assert (vazio.status_code, errado.status_code) == (422, 422), (vazio.text, errado.text)


# administrador pelo force-end (provas trazidas da reserva D1)


async def test_forcar_fica_registrado_e_o_outro_time_depois_e_recusado(api: Api):
    await chefes(CHEFE)
    partida = await em_andamento(api)
    assert (await forcar(api, partida, "blue")).status_code == 200

    outro = await forcar(api, partida, "red")
    repetido = await forcar(api, partida, "blue")

    assert outro.status_code == 400, outro.text
    assert "time Azul" in outro.json()["detail"]
    assert repetido.status_code == 200, repetido.text
    assert await resultado(partida) == (1, CHEFE)
    assert await vitorias_e_derrotas() == (5, 5)


async def test_forcar_vale_o_time_declarado_mesmo_com_vencedor_ja_guardado(api: Api):
    """A partida simulada guarda um vencedor antes de encerrar."""
    await chefes(CHEFE)
    partida = await em_andamento(api)
    await executar("update custom_matches set actual_winner = 1 where id = $1", partida)

    resposta = await forcar(api, partida, "red")

    assert resposta.status_code == 200, resposta.text
    assert (await resultado(partida))[0] == 2


async def test_voto_a_mao_vale_o_time_votado_mesmo_com_vencedor_ja_guardado(api: Api):
    partida = await em_andamento(api)
    await executar("update custom_matches set actual_winner = 1 where id = $1", partida)

    await todos_escolhem(api, partida, DEZ[:6], "red")

    assert (await resultado(partida))[0] == 2


async def test_forcar_limpeza_de_partida_parada_continua_cancelando(api: Api):
    await chefes(CHEFE)
    partida = await em_andamento(api)
    await executar(
        "update custom_matches set created_at = created_at - interval '3 hours' "
        "where id = $1",
        partida,
    )

    resposta = await api.pedir("/admin/matches/cleanup-stale", nome=CHEFE)

    assert resposta.status_code == 200, resposta.text
    assert await situacao(partida) == "cancelled"
    assert (await forcar(api, partida, "blue")).status_code == 409
