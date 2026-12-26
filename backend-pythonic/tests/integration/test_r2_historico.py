"""Histórico com os dados certos do LoL: cada um com os seus números, também depois do voto à mão."""

from __future__ import annotations

import asyncio
import json
import time
from urllib.parse import quote

import pytest
from conftest import Api, consultar, sessao_de
from test_r2_decisao import escolher, todos_escolhem
from test_r2_relatos import admin, jogo_do_lol, relatar, relatar_todos, times
from test_r2_votos import (
    DEZ,
    JOGO,
    concluir,
    em_andamento,
    situacao,
    so_estas_pessoas,
    votar,
)

from app.application.services.match_completion_service import MatchCompletionService
from app.infrastructure.database.session import AsyncSessionLocal
from app.infrastructure.external.champion_service import get_champion_service
from app.infrastructure.repositories.match_repository_impl import SQLAlchemyMatchRepository
from app.infrastructure.repositories.player_repository_impl import SQLAlchemyPlayerRepository

DURACAO = 1800


def numeros(i: int) -> dict:
    """Nenhum número se repete entre duas pessoas."""
    return {
        "kills": i,
        "deaths": 20 + i,
        "assists": 40 + i,
        "goldEarned": 1000 * i + 111,
        "totalMinionsKilled": 100 + i,
        "neutralMinionsKilled": 60 + i,
        "totalDamageDealtToChampions": 10000 + i,
        "visionScore": 80 + i,
        "champLevel": 7 + i,
        **{f"item{vaga}": 1000 + 10 * i + vaga for vaga in range(7)},
    }


async def jogo_detalhado(partida: int, *, invertido: bool = False, vencedor: int = 100):
    """Jogo do LoL com números diferentes por pessoa e uma troca de campeão no time 1."""
    time1, time2 = await times(partida)
    azul, vermelho = (time2, time1) if invertido else (time1, time2)
    jogo = jogo_do_lol(azul, vermelho, vencedor=vencedor, criado=int(time.time() * 1000))
    nomes = azul + vermelho
    for i, participante in enumerate(jogo["participants"], 1):
        participante["stats"] = {**participante["stats"], **numeros(i)}
        participante["spell1Id"], participante["spell2Id"] = 200 + i, 300 + i
    # trocaram de campeão entre si
    um, outro = jogo["participants"][nomes.index(time1[0])], jogo["participants"][nomes.index(time1[1])]
    um["championId"], outro["championId"] = outro["championId"], um["championId"]
    campeoes = get_champion_service()  # a lista que o servidor usa, carregada ou não por outro teste
    await campeoes.get_all()
    esperado = {
        nome: {
            **numeros(i),
            "cs": 160 + 2 * i,
            "championId": participante["championId"],
            "championName": campeoes.name_of(participante["championId"]),
            "spell1Id": 200 + i,
            "spell2Id": 300 + i,
        }
        for i, (nome, participante) in enumerate(zip(nomes, jogo["participants"]), 1)
    }
    return jogo, esperado


async def partida_gravada(partida: int) -> dict:
    linha = dict((await consultar(
        "select status, winner_team, actual_winner, riot_game_id, duration, lcu_match_data, "
        "lp_changes, mmr_changes, participants_data, pick_ban_data "
        "from custom_matches where id = $1", partida
    ))[0])
    for coluna in ("lcu_match_data", "lp_changes", "mmr_changes", "participants_data", "pick_ban_data"):
        linha[coluna] = json.loads(linha[coluna]) if linha[coluna] else None
    linha["participants_data"] = {p["summonerName"]: p for p in linha["participants_data"]}
    return linha


def conferir(participantes: dict, esperado: dict) -> None:
    for nome, valores in esperado.items():
        lido = {chave: participantes[nome].get(chave) for chave in valores}
        assert lido == valores, nome


async def jogadores() -> list[dict]:
    return [dict(linha) for linha in await consultar(
        "select summoner_name, custom_lp, custom_mmr, custom_wins, custom_losses "
        "from players order by summoner_name"
    )]


async def medias() -> dict[str, tuple[float, float, float]]:
    return {
        linha["summoner_name"]: (linha["avg_kills"], linha["avg_deaths"], linha["avg_assists"])
        for linha in await consultar(
            "select summoner_name, avg_kills, avg_deaths, avg_assists from players"
        )
    }


async def fechada_por_voto(api: Api, partida: int, escolha: str = "blue") -> None:
    await admin(DEZ[0])
    resposta = await escolher(api, partida, DEZ[0], escolha)
    assert resposta.status_code == 200, resposta.text
    assert await situacao(partida) == "completed"


async def test_l_cada_um_com_os_seus_numeros_no_banco_e_na_api(api: Api):
    partida = await em_andamento(api)
    jogo, esperado = await jogo_detalhado(partida)

    await relatar_todos(api, partida, DEZ[:6], jogo)

    final = await partida_gravada(partida)
    assert (final["status"], final["duration"]) == ("completed", DURACAO)
    conferir(final["participants_data"], esperado)

    resposta = await api.pedir(f"/matches/custom/{quote(DEZ[3])}", metodo="GET")
    vinda = resposta.json()["matches"][0]
    assert vinda["duration"] == DURACAO
    conferir({p["summonerName"]: p for p in vinda["participantsData"]}, esperado)


async def test_c_lado_invertido_e_troca(api: Api):
    partida = await em_andamento(api)
    jogo, esperado = await jogo_detalhado(partida, invertido=True, vencedor=200)

    await relatar_todos(api, partida, DEZ[:6], jogo)

    final = await partida_gravada(partida)
    assert final["winner_team"] == 1
    conferir(final["participants_data"], esperado)


async def test_e_voto_a_mao_grava_o_relato_que_ja_bastava(api: Api):
    partida = await em_andamento(api)
    jogo, esperado = await jogo_detalhado(partida)
    await relatar_todos(api, partida, DEZ[:5], jogo)
    await so_estas_pessoas(partida, DEZ[:5])  # cinco pessoas: os cinco relatos já bastam

    await fechada_por_voto(api, partida, "red")

    final = await partida_gravada(partida)
    assert (final["winner_team"], final["riot_game_id"]) == (2, str(JOGO))
    assert final["pick_ban_data"]["winningTeam"] == "red"
    conferir(final["participants_data"], esperado)


async def test_e_voto_a_mao_com_relatos_que_nao_bastam_nao_grava(api: Api):
    partida = await em_andamento(api)
    jogo, _ = await jogo_detalhado(partida)
    await relatar_todos(api, partida, DEZ[:5], jogo)

    await fechada_por_voto(api, partida)

    final = await partida_gravada(partida)
    assert (final["lcu_match_data"], final["riot_game_id"]) == (None, None)


async def test_f_relatos_depois_do_voto_a_mao_preenchem(api: Api):
    partida = await em_andamento(api)
    jogo, esperado = await jogo_detalhado(partida)
    await todos_escolhem(api, partida, DEZ[:6], "blue")

    await relatar_todos(api, partida, DEZ[:5], jogo)
    antes = await partida_gravada(partida)
    sexto = await relatar(api, partida, DEZ[5], jogo)

    assert antes["lcu_match_data"] is None
    assert sexto.json()["linked"] is True, sexto.text
    final = await partida_gravada(partida)
    assert (final["riot_game_id"], final["duration"]) == (str(JOGO), DURACAO)
    conferir(final["participants_data"], esperado)
    # uma partida com dados: a média de cada um é a dela, contada uma vez
    assert await medias() == {
        nome: (dados["kills"], dados["deaths"], dados["assists"])
        for nome, dados in esperado.items()
    }


async def test_g_um_app_sozinho_nao_grava_depois_do_fim(api: Api):
    partida = await em_andamento(api)
    jogo, _ = await jogo_detalhado(partida)
    await fechada_por_voto(api, partida)

    for _ in range(3):
        resposta = await relatar(api, partida, DEZ[1], jogo)
        assert resposta.status_code == 200, resposta.text

    assert (resposta.json()["linked"], resposta.json()["linkReason"]) == (False, None)
    final = await partida_gravada(partida)
    assert (final["lcu_match_data"], final["riot_game_id"]) == (None, None)


async def test_h_relato_tardio_nao_muda_vencedor_nem_lp(api: Api):
    partida = await em_andamento(api)
    jogo, esperado = await jogo_detalhado(partida, vencedor=100)  # o LoL diz azul
    await fechada_por_voto(api, partida, "red")  # a casa votou vermelho
    antes = await partida_gravada(partida)
    gente = await jogadores()
    api.eventos.clear()

    await relatar_todos(api, partida, DEZ[:6], jogo)

    depois = await partida_gravada(partida)
    for coluna in ("status", "winner_team", "actual_winner", "lp_changes", "mmr_changes"):
        assert depois[coluna] == antes[coluna], coluna
    assert await jogadores() == gente
    assert depois["pick_ban_data"]["winningTeam"] == "red"
    conferir(depois["participants_data"], esperado)
    for nome, participante in depois["participants_data"].items():
        assert participante["lpChange"] == antes["participants_data"][nome]["lpChange"]
    assert not [e for e, _ in api.eventos if e in ("game.ended", "game.lp_update")]


async def test_i_relato_tardio_repetido_nao_regrava(api: Api):
    partida = await em_andamento(api)
    jogo, esperado = await jogo_detalhado(partida)
    await fechada_por_voto(api, partida)
    await relatar_todos(api, partida, DEZ[:6], jogo)
    outro = json.loads(json.dumps(jogo))
    for participante in outro["participants"]:
        participante["stats"]["kills"] = 99

    await relatar_todos(api, partida, DEZ, outro)
    # o monitoramento do servidor também não passa por cima
    async with AsyncSessionLocal() as sessao:
        await MatchCompletionService(
            SQLAlchemyMatchRepository(sessao), SQLAlchemyPlayerRepository(sessao)
        ).complete_match(partida, "blue", lcu_match_data=outro)
        await sessao.commit()

    final = await partida_gravada(partida)
    conferir(final["participants_data"], esperado)
    assert final["lcu_match_data"]["participants"][0]["stats"]["kills"] == 1


async def test_i_monitoramento_depois_do_voto_preenche_uma_vez_e_refaz_a_media(api: Api):
    partida = await em_andamento(api)
    jogo, esperado = await jogo_detalhado(partida)
    await concluir(partida, "blue")

    async with AsyncSessionLocal() as sessao:
        await MatchCompletionService(
            SQLAlchemyMatchRepository(sessao), SQLAlchemyPlayerRepository(sessao)
        ).complete_match(partida, "blue", lcu_match_data=jogo)
        await sessao.commit()

    conferir((await partida_gravada(partida))["participants_data"], esperado)
    assert (await medias())[DEZ[0]][0] == esperado[DEZ[0]]["kills"]


async def test_j_jogo_comecado_depois_do_encerramento_e_recusado(api: Api):
    partida = await em_andamento(api)
    jogo, _ = await jogo_detalhado(partida)
    await fechada_por_voto(api, partida)
    jogo["gameCreation"] = int(time.time() * 1000) + 60_000  # a partida seguinte dos mesmos dez

    resposta = await relatar(api, partida, DEZ[1], jogo)

    assert resposta.status_code == 409, resposta.text
    assert "depois" in resposta.json()["detail"]
    assert (await partida_gravada(partida))["lcu_match_data"] is None


async def test_k_sessao_de_outro_jogador_e_recusada_depois_do_fim(api: Api):
    partida = await em_andamento(api)
    jogo, _ = await jogo_detalhado(partida)
    await fechada_por_voto(api, partida)

    resposta = await api.pedir(
        f"/match/{partida}/vote",
        {"summonerName": DEZ[1], "lcuGameId": JOGO, "result": jogo, "automatic": True},
        DEZ[1], sessao=sessao_de(DEZ[2]),
    )

    assert resposta.status_code == 400, resposta.text


async def test_partida_cancelada_nao_aceita_relato(api: Api):
    partida = await em_andamento(api)
    jogo, _ = await jogo_detalhado(partida)
    await todos_escolhem(api, partida, DEZ[:6], "cancel")

    resposta = await relatar(api, partida, DEZ[1], jogo)

    assert resposta.status_code == 409, resposta.text
    assert (await partida_gravada(partida))["lcu_match_data"] is None


# R-V1: partidas que não encerram sozinhas; o vencedor é o que a casa decidiu


async def com_outra_conta(partida: int):
    """Um do time 1 jogou com uma conta que não é a da casa."""
    jogo, esperado = await jogo_detalhado(partida)
    time1, _ = await times(partida)
    jogo["participantIdentities"][time1.index(time1[2])]["player"] = {
        "gameName": "Smurf", "tagLine": "BR1"
    }
    del esperado[time1[2]]
    return jogo, esperado, [time1[2]]


async def com_lados_trocados(partida: int):
    """Um de cada time entrou no lado do outro no lobby do LoL."""
    jogo, esperado = await jogo_detalhado(partida)
    pessoas, vagas = jogo["participantIdentities"], jogo["participants"]
    um, outro = 4, 9  # o último de cada time
    pessoas[um]["player"], pessoas[outro]["player"] = pessoas[outro]["player"], pessoas[um]["player"]
    a, b = vagas[um], vagas[outro]
    # cada um leva o campeão e os números; o resultado é o do lado em que caiu
    for chave in ("championId", "spell1Id", "spell2Id", "stats"):
        a[chave], b[chave] = b[chave], a[chave]
    a["stats"]["win"], b["stats"]["win"] = b["stats"]["win"], a["stats"]["win"]
    return jogo, esperado, []


NAO_FECHAM_SOZINHAS = [com_outra_conta, com_lados_trocados]


async def conferir_dados_da_casa(partida: int, esperado: dict, sem_dados: list[str], escolha: int):
    final = await partida_gravada(partida)
    assert (final["winner_team"], final["riot_game_id"]) == (escolha, str(JOGO))
    assert final["duration"] == DURACAO
    assert final["pick_ban_data"]["winningTeam"] == {1: "blue", 2: "red"}[escolha]
    conferir(final["participants_data"], esperado)
    for nome in sem_dados:
        assert "kills" not in final["participants_data"][nome], nome
    return final


@pytest.mark.parametrize("montar", NAO_FECHAM_SOZINHAS)
async def test_rv1_relatos_antes_do_voto_a_mao_entram_com_o_voto(api: Api, montar):
    partida = await em_andamento(api)
    jogo, esperado, sem_dados = await montar(partida)
    await relatar_todos(api, partida, DEZ, jogo)
    assert await situacao(partida) == "in_progress"  # sozinha ela não fecha

    await fechada_por_voto(api, partida, "red")  # o LoL disse outra coisa: vale a casa

    await conferir_dados_da_casa(partida, esperado, sem_dados, 2)


@pytest.mark.parametrize("montar", NAO_FECHAM_SOZINHAS)
async def test_rv1_relatos_depois_do_voto_a_mao_preenchem(api: Api, montar):
    partida = await em_andamento(api)
    jogo, esperado, sem_dados = await montar(partida)
    await fechada_por_voto(api, partida, "red")
    antes = await partida_gravada(partida)
    gente = await jogadores()

    await relatar_todos(api, partida, DEZ[:5], jogo)
    assert (await partida_gravada(partida))["lcu_match_data"] is None
    await relatar_todos(api, partida, DEZ[5:], jogo)

    final = await conferir_dados_da_casa(partida, esperado, sem_dados, 2)
    for coluna in ("status", "winner_team", "actual_winner", "lp_changes", "mmr_changes"):
        assert final[coluna] == antes[coluna], coluna
    assert await jogadores() == gente


async def test_rv1_quem_votou_de_novo_so_o_numero_continua_contando(api: Api):
    partida = await em_andamento(api)
    jogo, esperado, sem_dados = await com_lados_trocados(partida)
    await relatar_todos(api, partida, DEZ[:6], jogo)
    de_novo = await votar(api, partida, DEZ[1], JOGO)  # histórico, sem o relato junto
    assert de_novo.status_code == 200, de_novo.text

    await fechada_por_voto(api, partida)

    await conferir_dados_da_casa(partida, esperado, sem_dados, 1)


@pytest.mark.parametrize("montar", NAO_FECHAM_SOZINHAS)
async def test_rv1_relatos_que_nao_bastam_nao_entram(api: Api, montar):
    partida = await em_andamento(api)
    jogo, _, _ = await montar(partida)
    await relatar_todos(api, partida, DEZ[:5], jogo)
    await fechada_por_voto(api, partida)
    assert (await partida_gravada(partida))["lcu_match_data"] is None

    await relatar_todos(api, partida, DEZ[:5], jogo)  # os mesmos cinco, de novo

    assert (await partida_gravada(partida))["lcu_match_data"] is None


async def test_rv1_jogo_refeito_nao_entra_antes_nem_depois(api: Api):
    partida = await em_andamento(api)
    jogo, _ = await jogo_detalhado(partida)
    jogo["gameDuration"] = 200
    await relatar_todos(api, partida, DEZ, jogo)
    await fechada_por_voto(api, partida)
    assert (await partida_gravada(partida))["lcu_match_data"] is None

    await relatar_todos(api, partida, DEZ, jogo)

    assert (await partida_gravada(partida))["lcu_match_data"] is None


# R-N1


def avisos_de_voto(api: Api) -> list[str]:
    return [e for e, _ in api.eventos if e in ("match_vote_update", "match_vote_progress")]


async def test_rn1_relato_de_partida_encerrada_nao_publica_aviso_de_voto(api: Api):
    partida = await em_andamento(api)
    jogo, _ = await jogo_detalhado(partida)
    await relatar_todos(api, partida, DEZ[:5], jogo)
    api.eventos.clear()
    fecha = await relatar(api, partida, DEZ[5], jogo)
    assert fecha.json()["linked"] is True, fecha.text
    assert avisos_de_voto(api) == ["match_vote_update", "match_vote_progress"]
    api.eventos.clear()

    resto = await relatar(api, partida, DEZ[6], jogo)

    assert (resto.status_code, resto.json()["linked"]) == (200, True), resto.text
    assert avisos_de_voto(api) == []


# R-N3


async def test_rn3_relatos_tardios_juntos_gravam_uma_vez(api: Api, monkeypatch):
    partida = await em_andamento(api)
    jogo, esperado = await jogo_detalhado(partida)
    await fechada_por_voto(api, partida, "red")
    antes = await partida_gravada(partida)
    gente = await jogadores()
    gravacoes: list[int] = []
    original = MatchCompletionService._fill_late_stats

    async def contar(self, *args):
        gravacoes.append(1)
        return await original(self, *args)

    monkeypatch.setattr(MatchCompletionService, "_fill_late_stats", contar)

    # os dez: com só seis, apenas o último veria votos bastantes, e nada pegaria gravação dupla
    respostas = await asyncio.gather(*(relatar(api, partida, nome, jogo) for nome in DEZ))

    assert [r.status_code for r in respostas] == [200] * 10
    assert len(gravacoes) == 1
    final = await partida_gravada(partida)
    for coluna in ("winner_team", "actual_winner", "lp_changes", "mmr_changes"):
        assert final[coluna] == antes[coluna], coluna
    assert await jogadores() == gente
    conferir(final["participants_data"], esperado)
