"""P24a: o fim de jogo pelos relatos dos apps (E353, E387, E389 e quem pode encerrar)."""

from __future__ import annotations

import json
import time
from urllib.parse import quote

import pytest
from conftest import Api, consultar, sessao_de
from test_r2_admin import _conectar
from test_r2_votos import (
    DEZ,
    JOGO,
    contagem,
    em_andamento,
    executar,
    linhas_de_voto,
    situacao,
    so_estas_pessoas,
    vitorias_e_derrotas,
    votar,
)

from app.application.services.special_user_service import SpecialUserService
from app.domain.names import normalize_identity
from app.infrastructure.database.session import AsyncSessionLocal
from app.infrastructure.repositories.match_repository_impl import SQLAlchemyMatchRepository


# campeão de cada um no draft desta partida: no LoL a pessoa joga com o que escolheu
CAMPEOES: dict[str, int] = {}


async def times(partida: int) -> tuple[list[str], list[str]]:
    async with AsyncSessionLocal() as sessao:
        achada = await SQLAlchemyMatchRepository(sessao).get_by_id(partida)
        for lado in achada.pick_ban_data["teams"].values():
            if isinstance(lado, dict):
                for jogador in lado.get("players", []):
                    CAMPEOES[jogador["summonerName"]] = int(jogador["championId"])
        return list(achada.team1_players), list(achada.team2_players)


def jogo_do_lol(
    azul: list[str],
    vermelho: list[str],
    *,
    numero: int = JOGO,
    vencedor: int = 100,
    duracao: int = 1800,
    rendido_cedo: bool = False,
    abates: int = 3,
    criado: int | None = None,
) -> dict:
    """O que `/lol-match-history/v1/games/{id}` devolve, só com o que o servidor lê."""
    todos = [(nome, 100) for nome in azul] + [(nome, 200) for nome in vermelho]
    return {
        "gameId": numero,
        "gameCreation": criado or int(time.time() * 1000) + 60_000,
        "gameDuration": duracao,
        "gameType": "CUSTOM_GAME",
        "teams": [
            {"teamId": lado, "win": "Win" if lado == vencedor else "Fail"} for lado in (100, 200)
        ],
        "participants": [
            {
                "participantId": indice,
                "teamId": lado,
                "championId": CAMPEOES.get(nome, 99),
                "stats": {
                    "kills": abates,
                    "deaths": 1,
                    "assists": 2,
                    "doubleKills": 2,
                    "champLevel": 16,
                    "item0": 3001,
                    "wardsPlaced": 12,
                    "win": lado == vencedor,
                    "gameEndedInEarlySurrender": rendido_cedo,
                },
            }
            for indice, (nome, lado) in enumerate(todos, 1)
        ],
        "participantIdentities": [
            {
                "participantId": indice,
                "player": {"gameName": nome.split("#")[0], "tagLine": nome.split("#")[1]},
            }
            for indice, (nome, _) in enumerate(todos, 1)
        ],
    }


async def relatar(api: Api, partida: int, nome: str, jogo: dict, automatico: bool = True):
    return await votar(api, partida, nome, jogo["gameId"], result=jogo, automatic=automatico)


async def relatar_todos(api: Api, partida: int, nomes: list[str], jogo: dict) -> None:
    for nome in nomes:
        resposta = await relatar(api, partida, nome, jogo)
        assert resposta.status_code == 200, f"{nome}: {resposta.text}"


async def gravado(partida: int) -> dict:
    linha = (await consultar(
        "select status, winner_team, riot_game_id, duration, participants_data "
        "from custom_matches where id = $1", partida
    ))[0]
    dados = dict(linha)
    dados["participants_data"] = {
        p["summonerName"]: p for p in json.loads(dados["participants_data"])
    }
    return dados


async def admin(*quem: str) -> None:
    await executar(
        "insert into settings (settings_key, value) values ('special_users', $1) "
        "on conflict (settings_key) do update set value = excluded.value",
        json.dumps(list(quem)),
    )


async def test_e353_seis_relatos_iguais_encerram_sem_o_servidor_ter_lol(api: Api):
    partida = await em_andamento(api)
    jogo = jogo_do_lol(*await times(partida))

    await relatar_todos(api, partida, DEZ[:5], jogo)
    antes = await situacao(partida)
    sexto = await relatar(api, partida, DEZ[5], jogo)

    assert antes == "in_progress"
    assert sexto.json()["linked"] is True, sexto.text
    final = await gravado(partida)
    assert (final["status"], final["winner_team"], final["riot_game_id"], final["duration"]) == (
        "completed", 1, str(JOGO), 1800
    )
    assert await vitorias_e_derrotas() == (5, 5)
    stats = final["participants_data"][(await times(partida))[0][0]]
    assert (stats["champLevel"], stats["championLevel"], stats["doubleKills"]) == (16, 16, 2)
    assert (stats["items"][0], stats["wardsPlaced"]) == (3001, 12)
    assert (await api.dados_do_draft(partida))["winningTeam"] == "blue"


async def test_e353_relato_divergente_nao_conta_nem_atrapalha(api: Api):
    partida = await em_andamento(api)
    azul, vermelho = await times(partida)
    certo = jogo_do_lol(azul, vermelho)

    await relatar_todos(api, partida, DEZ[:1], jogo_do_lol(azul, vermelho, vencedor=200))
    await relatar_todos(api, partida, DEZ[1:6], certo)
    antes = await situacao(partida)
    await relatar_todos(api, partida, DEZ[6:7], certo)

    assert antes == "in_progress"
    assert (await gravado(partida))["winner_team"] == 1


async def test_e353_duracao_diferente_nao_soma(api: Api):
    partida = await em_andamento(api)
    azul, vermelho = await times(partida)

    await relatar_todos(api, partida, DEZ[:5], jogo_do_lol(azul, vermelho))
    await relatar_todos(api, partida, DEZ[5:6], jogo_do_lol(azul, vermelho, duracao=1801))

    assert await situacao(partida) == "in_progress"


async def test_e353_estatistica_diferente_entre_pcs_nao_prende_e_vale_a_mais_comum(api: Api):
    partida = await em_andamento(api)
    azul, vermelho = await times(partida)

    await relatar_todos(api, partida, DEZ[:1], jogo_do_lol(azul, vermelho, abates=9))
    await relatar_todos(api, partida, DEZ[1:6], jogo_do_lol(azul, vermelho, abates=3))

    final = await gravado(partida)
    assert final["status"] == "completed"
    assert final["participants_data"][azul[0]]["kills"] == 3


async def test_e387_times_com_o_lado_trocado_dao_o_vencedor_certo(api: Api):
    partida = await em_andamento(api)
    time1, time2 = await times(partida)
    # no LoL o time 1 da casa jogou de vermelho e venceu
    jogo = jogo_do_lol(time2, time1, vencedor=200)

    await relatar_todos(api, partida, DEZ[:6], jogo)

    final = await gravado(partida)
    assert (final["status"], final["winner_team"]) == ("completed", 1)
    assert final["participants_data"][time1[0]]["kills"] == 3


async def test_e387_times_misturados_nao_encerram(api: Api):
    partida = await em_andamento(api)
    time1, time2 = await times(partida)
    jogo = jogo_do_lol(time1[:4] + time2[:1], time2[1:] + time1[4:])

    await relatar_todos(api, partida, DEZ, jogo)

    assert await situacao(partida) == "in_progress"


async def test_e389_jogo_refeito_nao_encerra_e_o_seguinte_encerra(api: Api):
    partida = await em_andamento(api)
    azul, vermelho = await times(partida)

    await relatar_todos(api, partida, DEZ, jogo_do_lol(azul, vermelho, rendido_cedo=True))
    refeito = await situacao(partida)
    await relatar_todos(
        api, partida, DEZ, jogo_do_lol(azul, vermelho, numero=JOGO + 1, duracao=299)
    )
    curto = await situacao(partida)
    await relatar_todos(api, partida, DEZ[:6], jogo_do_lol(azul, vermelho, numero=JOGO + 2))

    assert (refeito, curto) == ("in_progress", "in_progress")
    assert (await gravado(partida))["riot_game_id"] == str(JOGO + 2)


async def test_d4_substituto_no_jogo_nao_encerra_sozinho(api: Api):
    partida = await em_andamento(api)
    azul, vermelho = await times(partida)
    jogo = jogo_do_lol(azul[:4] + ["Visitante#BR1"], vermelho)

    await relatar_todos(api, partida, DEZ, jogo)

    assert await situacao(partida) == "in_progress"


async def test_d4_bot_fora_do_jogo_nao_conta_como_falta(api: Api):
    partida = await em_andamento(api)
    azul, vermelho = await times(partida)
    pessoas = azul[:2]
    await so_estas_pessoas(partida, pessoas)

    await relatar_todos(api, partida, pessoas, jogo_do_lol(pessoas, []))

    assert (await gravado(partida))["winner_team"] == 1


async def test_jogo_de_antes_da_partida_e_recusado(api: Api):
    partida = await em_andamento(api)
    azul, vermelho = await times(partida)
    ontem = int(time.time() * 1000) - 86_400_000

    resposta = await relatar(api, partida, DEZ[0], jogo_do_lol(azul, vermelho, criado=ontem))

    assert resposta.status_code == 409, resposta.text
    assert "antes" in resposta.json()["detail"]
    assert await linhas_de_voto(partida) == []


async def test_jogo_de_outras_pessoas_e_recusado(api: Api):
    partida = await em_andamento(api)
    estranhos = [f"Outro{i}#BR1" for i in range(10)]

    resposta = await relatar(
        api, partida, DEZ[0], jogo_do_lol(estranhos[:5], estranhos[5:])
    )

    assert resposta.status_code == 409, resposta.text
    assert await linhas_de_voto(partida) == []


async def test_relato_com_outro_numero_de_jogo_e_recusado(api: Api):
    partida = await em_andamento(api)
    jogo = jogo_do_lol(*await times(partida))

    resposta = await votar(api, partida, DEZ[0], JOGO + 5, result=jogo)

    assert resposta.status_code == 409, resposta.text


async def test_relato_torto_e_recusado_sem_erro_do_servidor(api: Api):
    partida = await em_andamento(api)

    for torto in ({"gameId": JOGO}, {"gameId": JOGO, "participants": "x", "teams": [1]}):
        resposta = await votar(api, partida, DEZ[0], result=torto)
        assert resposta.status_code == 409, resposta.text


async def test_voto_a_mao_do_administrador_encerra_sozinho(api: Api):
    partida = await em_andamento(api)
    await admin(DEZ[0])
    jogo = jogo_do_lol(*await times(partida), vencedor=200)

    resposta = await relatar(api, partida, DEZ[0], jogo, automatico=False)

    assert resposta.json()["linked"] is True, resposta.text
    assert (await gravado(partida))["winner_team"] == 2


async def test_relato_automatico_do_administrador_vale_um(api: Api):
    partida = await em_andamento(api)
    await admin(DEZ[0])

    resposta = await relatar(api, partida, DEZ[0], jogo_do_lol(*await times(partida)))

    assert (resposta.json()["voteWeight"], await situacao(partida)) == (1, "in_progress")


async def test_relato_automatico_nao_troca_o_voto_feito_a_mao(api: Api):
    partida = await em_andamento(api)
    azul, vermelho = await times(partida)

    await relatar(api, partida, DEZ[0], jogo_do_lol(azul, vermelho), automatico=False)
    await relatar(api, partida, DEZ[0], jogo_do_lol(azul, vermelho, numero=JOGO + 1))

    assert await contagem(api, partida) == {str(JOGO): 1}


async def test_app_antigo_so_com_o_numero_conta_voto_mas_nao_diz_o_vencedor(api: Api):
    partida = await em_andamento(api)
    jogo = jogo_do_lol(*await times(partida))

    for nome in DEZ[:5]:
        assert (await votar(api, partida, nome)).status_code == 200
    sexto = await votar(api, partida, DEZ[5])
    sem_vencedor = await situacao(partida)
    await relatar_todos(api, partida, DEZ[:6], jogo)

    assert sexto.json()["hasConsensus"] is True
    assert "relato" in sexto.json()["linkReason"].lower()
    assert sem_vencedor == "in_progress"
    assert await situacao(partida) == "completed"


async def test_voto_depois_de_encerrada_nao_muda_nada(api: Api):
    partida = await em_andamento(api)
    azul, vermelho = await times(partida)
    await relatar_todos(api, partida, DEZ[:6], jogo_do_lol(azul, vermelho))

    mesmo = await relatar(api, partida, DEZ[6], jogo_do_lol(azul, vermelho, vencedor=200))
    outro = await votar(api, partida, DEZ[7], JOGO + 9)

    assert (mesmo.status_code, mesmo.json()["linked"]) == (200, True)
    assert outro.status_code == 409
    assert (await gravado(partida))["winner_team"] == 1
    assert await vitorias_e_derrotas() == (5, 5)
    assert len(await linhas_de_voto(partida)) == 6


async def test_partida_simulada_fecha_pelo_voto_a_mao_com_o_jogo_antigo(api: Api):
    """O jogo da simulação é anterior à partida e o servidor já tem os dados dele."""
    partida = await em_andamento(api)
    azul, vermelho = await times(partida)
    ontem = int(time.time() * 1000) - 86_400_000
    antigo = jogo_do_lol(azul, vermelho, vencedor=200, criado=ontem)
    await executar(
        "update custom_matches set riot_game_id = $2, lcu_match_data = $3, actual_winner = 2 "
        "where id = $1", partida, str(JOGO), json.dumps(antigo),
    )
    await admin(DEZ[0])

    sozinho = await relatar(api, partida, DEZ[0], antigo)
    antes = (await situacao(partida), await linhas_de_voto(partida))
    a_mao = await relatar(api, partida, DEZ[0], antigo, automatico=False)

    assert sozinho.status_code == 200, sozinho.text
    assert antes == ("in_progress", [])
    assert a_mao.json()["linked"] is True, a_mao.text
    assert (await gravado(partida))["winner_team"] == 2


async def test_quem_nao_encerra_fica_sabendo_por_que(api: Api):
    partida = await em_andamento(api)
    azul, vermelho = await times(partida)
    refeito = jogo_do_lol(azul, vermelho, rendido_cedo=True)

    await relatar_todos(api, partida, DEZ[:5], refeito)
    motivo_refeito = (await relatar(api, partida, DEZ[5], refeito)).json()["linkReason"]

    normal = jogo_do_lol(azul, vermelho, numero=JOGO + 1)
    outro = jogo_do_lol(azul, vermelho, numero=JOGO + 1, vencedor=200)
    await relatar_todos(api, partida, DEZ[:3], normal)
    await relatar_todos(api, partida, DEZ[3:5], outro)
    motivo_divergente = (await relatar(api, partida, DEZ[5], outro)).json()["linkReason"]

    assert "refeito" in motivo_refeito, motivo_refeito
    assert "não batem" in motivo_divergente, motivo_divergente


async def test_relato_com_valores_impossiveis_nao_derruba_o_pedido(api: Api):
    partida = await em_andamento(api)
    azul, vermelho = await times(partida)

    lista = jogo_do_lol(azul, vermelho)
    lista["participants"][0]["participantId"] = ["x"]
    resposta_lista = await votar(api, partida, DEZ[0], result=lista)

    # NaN é aceito pelo leitor de JSON do Python, mas não pelo banco
    sem_numero = jogo_do_lol(azul, vermelho)
    sem_numero["participants"][0]["stats"]["kills"] = float("nan")
    resposta_nan = await api.http.post(
        f"/match/{partida}/vote",
        content=json.dumps({"summonerName": DEZ[1], "lcuGameId": JOGO, "result": sem_numero}),
        headers={
            "Content-Type": "application/json",
            "X-Summoner-Name": DEZ[1],
            "X-Custom-Session-Id": sessao_de(DEZ[1]),
        },
    )

    assert resposta_lista.status_code == 409, resposta_lista.text
    assert resposta_nan.status_code == 200, resposta_nan.text


async def test_e415_forma_real_do_lol_vota_grava_le_e_encerra(api: Api):
    """Como veio do LoL real em 25/12: summonerName vazio nos 10 e número de jogo acima de 32 bits."""
    assert JOGO > 2**31 - 1
    partida = await em_andamento(api)
    jogo = jogo_do_lol(*await times(partida))
    for identidade in jogo["participantIdentities"]:
        identidade["player"].update(summonerName="", puuid=f"puuid-{identidade['participantId']}")

    await relatar_todos(api, partida, DEZ[:5], jogo)
    lidos = await contagem(api, partida)
    sexto = await relatar(api, partida, DEZ[5], jogo)

    assert lidos == {str(JOGO): 5}
    assert [numero for _, numero in await linhas_de_voto(partida)] == [JOGO] * 6
    assert sexto.json()["linked"] is True, sexto.text
    final = await gravado(partida)
    assert (final["status"], final["winner_team"], final["riot_game_id"]) == ("completed", 1, str(JOGO))
    assert set(final["participants_data"]) == set(DEZ)



async def test_e455_reabrir_o_app_traz_quem_ja_relatou_o_jogo(api: Api):
    partida = await em_andamento(api)
    jogo = jogo_do_lol(*await times(partida))
    await relatar_todos(api, partida, DEZ[:5], jogo)
    # voto à mão não é relato do LoL
    escolha = await api.pedir(
        f"/match/{partida}/vote", {"summonerName": DEZ[9], "choice": "red"}, DEZ[9]
    )
    assert escolha.status_code == 200, escolha.text
    aviso = [dados for nome, dados in api.eventos if nome == "match_vote_progress"][-1]

    ativa = (await api.pedir(
        f"/queue/my-active-match?summonerName={DEZ[0].replace('#', '%23')}",
        nome=DEZ[0], metodo="GET",
    )).json()

    assert (ativa["votedPlayers"], ativa["votedCount"]) == (DEZ[:5], 5)
    assert (aviso["votedPlayers"], aviso["votedCount"]) == (DEZ[:5], 5)


@pytest.mark.parametrize("guardado", [10, 1])
async def test_e463_administrador_pesa_seis_seja_qual_for_o_peso_guardado(api: Api, guardado: int):
    partida = await em_andamento(api)
    await admin(DEZ[0], DEZ[1])
    await _conectar(DEZ[0])  # a rota de administrador pede o app conectado
    configs = {
        f"special_user_config:{normalize_identity(nome)}": json.dumps({"voteWeight": guardado})
        for nome in DEZ[:2]
    }
    for chave, valor in configs.items():
        await executar("insert into settings (settings_key, value) values ($1, $2)", chave, valor)

    lido = await api.pedir(f"/admin/special-user/{quote(DEZ[0])}/config", metodo="GET", nome=DEZ[0])
    antigo = await api.pedir(
        f"/admin/special-user/{quote(DEZ[0])}/config",
        {"voteWeight": 10, "allowMultipleVotes": False, "maxVotes": 1},
        DEZ[0], metodo="PUT",
    )
    # só o número do jogo: conta o peso, mas sem relato não encerra
    voto = await votar(api, partida, DEZ[0], automatic=False)

    assert lido.json()["voteWeight"] == 6, lido.text
    assert antigo.status_code == 200, antigo.text
    assert antigo.json()["voteWeight"] == 6, antigo.text
    assert (voto.json()["voteWeight"], await contagem(api, partida)) == (6, {str(JOGO): 6}), voto.text
    chave = f"special_user_config:{normalize_identity(DEZ[0])}"
    no_banco = (await consultar("select value from settings where settings_key = $1", chave))[0][0]
    assert json.loads(no_banco)["voteWeight"] == guardado  # o que já estava não é reescrito
    escolha = await api.pedir(
        f"/match/{partida}/vote", {"summonerName": DEZ[1], "choice": "cancel"}, DEZ[1],
    )
    assert escolha.json()["voteWeight"] == 6, escolha.text


async def test_e465_o_motivo_diz_qual_jogo_esta_parado_e_volta_ao_reabrir(api: Api):
    partida = await em_andamento(api)
    parado, outro = JOGO, JOGO + 1

    async def reabrir() -> dict:
        return (await api.pedir(
            f"/queue/my-active-match?summonerName={DEZ[0].replace('#', '%23')}",
            nome=DEZ[0], metodo="GET",
        )).json()

    for nome in DEZ[:5]:
        await votar(api, partida, nome, parado)
    assert not {"linkReason", "linkGameId"} & set(await reabrir())  # nada parado ainda
    await votar(api, partida, DEZ[5], parado)

    ultimo = (await votar(api, partida, DEZ[6], outro)).json()  # o último voto foi no outro

    motivo = ultimo["linkReason"]
    assert (ultimo["linkGameId"], "relato" in motivo.lower()) == (parado, True), ultimo
    aviso = [dados for nome, dados in api.eventos if nome == "match_vote_progress"][-1]
    assert (aviso["linkGameId"], aviso["linkReason"]) == (parado, motivo)
    ativa = await reabrir()
    assert (ativa["linkGameId"], ativa["linkReason"]) == (parado, motivo)


async def test_e465_o_motivo_some_quando_o_jogo_deixa_de_estar_parado(api: Api):
    partida = await em_andamento(api)
    for nome in DEZ[:6]:
        await votar(api, partida, nome, JOGO)

    # um dos seis muda de jogo: nenhum dos dois tem o bastante
    mudou = (await votar(api, partida, DEZ[5], JOGO + 1)).json()

    ativa = (await api.pedir(
        f"/queue/my-active-match?summonerName={DEZ[0].replace('#', '%23')}",
        nome=DEZ[0], metodo="GET",
    )).json()
    aviso = [dados for nome, dados in api.eventos if nome == "match_vote_progress"][-1]
    assert ativa["status"] == "in_progress"
    for resposta in (mudou, aviso, ativa):
        assert not resposta.get("linkReason") and not resposta.get("linkGameId"), resposta


async def test_e471_lista_de_administradores_ilegivel_vira_erro_e_nao_vira_um_nao(
    api: Api, monkeypatch: pytest.MonkeyPatch
):
    async def falhar(_):
        raise ConnectionError("banco fora do ar (simulado)")

    monkeypatch.setattr(SpecialUserService, "_read_special_users", falhar)

    resposta = await api.pedir(
        f"/admin/special-user/{quote(DEZ[0])}/status", metodo="GET", nome=DEZ[0]
    )

    assert resposta.status_code >= 500, (resposta.status_code, resposta.text)
    # nas permissões, na dúvida continua sendo não
    assert await SpecialUserService().is_admin(DEZ[0]) is False
