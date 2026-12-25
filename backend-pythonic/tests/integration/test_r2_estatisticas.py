"""Estatísticas do draft: a mesma regra de nome da fila (E242, E244, E245)."""

from __future__ import annotations

import json
import unicodedata
from urllib.parse import quote

from tests.integration.conftest import Api, consultar, nomes

from app.application.services.draft_service import DraftActionType, get_draft_service
from app.application.services.player_stats_service import PlayerStatsService
from app.infrastructure.external.champion_service import get_champion_service
from app.infrastructure.database.session import AsyncSessionLocal


async def _estatisticas(api: Api, pedido: str) -> dict:
    resposta = await api.pedir(f"/player/stats/{quote(pedido, safe='')}", metodo="GET")
    assert resposta.status_code == 200, resposta.text
    return resposta.json()


async def test_e242_nome_parecido_nao_devolve_os_dados_de_outra_pessoa(api: Api) -> None:
    await api.enfileirar(["Jogador10#BR1", "Jogador03#BR1"])

    for pedido in ["Jogador1", "ogador03#BR1", "Jogador"]:
        corpo = await _estatisticas(api, pedido)
        assert corpo == {"success": False, "error": f"Sem dados para o jogador '{pedido}'"}

    assert (await _estatisticas(api, "jogador03#br1"))["summonerName"] == "Jogador03#BR1"


async def test_e244_nome_com_acento_decomposto_e_achado(api: Api) -> None:
    await api.enfileirar(["João#BR1"])

    corpo = await _estatisticas(api, unicodedata.normalize("NFD", "JOÃO#br1"))

    assert corpo["success"] is True, corpo
    assert corpo["summonerName"] == "João#BR1"


async def test_e245_nome_com_barra_e_achado(api: Api) -> None:
    await api.enfileirar(["AC/DC#BR1"])

    assert (await _estatisticas(api, "AC/DC#BR1"))["summonerName"] == "AC/DC#BR1"
    assert (await _estatisticas(api, "AC/outro#BR1"))["success"] is False


async def test_e328_o_campeao_escolhido_e_gravado_com_o_nome_do_servidor(api: Api) -> None:
    dez = nomes()
    partida = await api.ate_o_draft(dez)
    vez = (await api.dados_do_draft(partida))["currentPlayer"]
    await get_draft_service().process_action(
        partida, vez, DraftActionType.BAN, 150, champion_name="Nome da Tela",
        action_index=0, _bypass_session_check=True,
    )
    await api.jogar(partida)

    acoes = (await api.dados_do_draft(partida))["actions"]

    assert [a["championName"] for a in acoes] == [f"Campeao {a['championId']}" for a in acoes]


ANA = "Ana#BR1"
ANTIGOS = [None, "32", "Champion_32", "Champion 32", "Campeao 32"]
UM_CARTAO = {"championName": "Campeao 32", "gamesPlayed": 5, "wins": 5, "losses": 0, "winRate": 100.0}


async def _cadastrada(api: Api) -> None:
    await api.enfileirar([ANA])
    lista = get_champion_service()
    await lista.get_all()
    # a lista de verdade também é achada pelo nome; a de teste só tem os ids
    for campeao in await lista.get_all():
        lista._champions_by_name[campeao.name.lower()] = campeao


async def test_e328_partidas_antigas_so_com_numero_viram_um_campeao_so(api: Api) -> None:
    await _cadastrada(api)
    for nome in ANTIGOS:
        await consultar(
            "insert into custom_matches (team1_players_json, team2_players_json, status, winner_team, "
            "average_mmr_team1, average_mmr_team2, game_mode, detected_by_lcu, participants_data) "
            "values ($1, '[]', 'completed', 1, 0, 0, 'CLASSIC', false, $2::json)",
            json.dumps([ANA]),
            json.dumps([{"summonerName": ANA, "championId": 32, "championName": nome}]),
        )
    async with AsyncSessionLocal() as session:
        await PlayerStatsService(session).update_all_players_custom_stats()
        await session.commit()

    corpo = await _estatisticas(api, ANA)

    assert corpo["playerStatsDraft"] == [{**UM_CARTAO, "championId": 32}]
    assert corpo["favoriteChampion"] == "Campeao 32"


async def test_e328_o_que_ja_estava_calculado_com_numero_aparece_com_nome(api: Api) -> None:
    await _cadastrada(api)
    cartoes = [
        {"championName": "32", "gamesPlayed": 3, "wins": 3, "losses": 0, "winRate": 100.0},
        {"championName": "Campeao 32", "gamesPlayed": 2, "wins": 2, "losses": 0, "winRate": 100.0},
    ]
    await consultar(
        "update players set favorite_champion = '32', player_stats_draft = $1::json", json.dumps(cartoes)
    )

    corpo = await _estatisticas(api, ANA)
    ranking = (await api.pedir("/stats/participants-leaderboard", metodo="GET", nome=ANA)).json()["data"][0]

    assert corpo["playerStatsDraft"] == [{**UM_CARTAO, "championId": 32}]
    assert corpo["favoriteChampion"] == "Campeao 32"
    assert ranking["favoriteChampion"] == "Campeao 32"
    assert ranking["favoriteChampionGames"] == 5
    assert ranking["playerStatsDraft"] == [UM_CARTAO]


async def test_e411_a_lista_de_campeoes_responde_onde_a_tela_alcanca(api: Api) -> None:
    resposta = await api.pedir("/champions/", metodo="GET", nome=ANA)

    assert resposta.status_code == 200
    campeao = next(c for c in resposta.json() if c["id"] == 32)
    assert campeao["name"] == "Campeao 32"
    assert {"key", "image_url"} <= campeao.keys()


async def test_e457_o_ranking_nao_mostra_recorde_nunca_alcancado(api: Api) -> None:
    await _cadastrada(api)
    await consultar(
        "update players set current_mmr = 1200, custom_mmr = 1200, custom_peak_mmr = 1200, "
        "custom_games_played = 0"
    )

    ranking = (await api.pedir("/stats/participants-leaderboard", metodo="GET", nome=ANA)).json()["data"][0]

    assert ranking["customPeakMmr"] == 0
