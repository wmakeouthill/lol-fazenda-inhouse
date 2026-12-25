"""E413 e E435: o fim da partida e o "REFRESH TOTAL" dão o mesmo número."""

from __future__ import annotations

import json

from conftest import Api, consultar

from app.application.services.match_completion_service import MatchCompletionService
from app.application.services.player_stats_service import PlayerStatsService
from app.infrastructure.database.session import AsyncSessionLocal
from app.infrastructure.repositories.match_repository_impl import SQLAlchemyMatchRepository
from app.infrastructure.repositories.player_repository_impl import SQLAlchemyPlayerRepository

ANA, BIA = "Ana#BR1", "Bia#BR1"


async def _jogar(vencedor: str, kda_da_ana: tuple[int, int, int] | None = None) -> None:
    """Uma partida de Ana (azul) contra Bia, encerrada como o servidor encerra."""
    da_ana: dict[str, object] = {"summonerName": ANA}
    if kda_da_ana:
        da_ana.update(zip(("kills", "deaths", "assists"), kda_da_ana))
    partida = (await consultar(
        "insert into custom_matches (team1_players_json, team2_players_json, status, "
        "average_mmr_team1, average_mmr_team2, game_mode, detected_by_lcu, participants_data) "
        "values ($1, $2, 'in_progress', 0, 0, 'CLASSIC', false, $3::json) returning id",
        json.dumps([ANA]), json.dumps([BIA]),
        json.dumps([da_ana, {"summonerName": BIA}]),
    ))[0]["id"]
    async with AsyncSessionLocal() as session:
        await MatchCompletionService(
            SQLAlchemyMatchRepository(session), SQLAlchemyPlayerRepository(session)
        ).complete_match(partida, vencedor)


async def _recalcular() -> None:
    async with AsyncSessionLocal() as session:
        await PlayerStatsService(session).update_all_players_custom_stats()
        await session.commit()


async def _da_ana(colunas: str) -> tuple:
    return tuple((await consultar(f"select {colunas} from players where summoner_name = $1", ANA))[0])


async def test_e413_o_lp_fica_negativo_igual_no_fim_da_partida_e_no_recalculo(api: Api) -> None:
    await api.enfileirar([ANA, BIA])

    await _jogar("red")
    assert (await _da_ana("custom_lp"))[0] < 0
    await _jogar("red")
    await _jogar("blue")
    no_fim = await _da_ana("custom_lp, custom_mmr")
    await _recalcular()

    assert await _da_ana("custom_lp, custom_mmr") == no_fim
    assert no_fim[0] < 0


async def test_e435_partida_sem_dados_do_lol_fica_fora_da_media(api: Api) -> None:
    await api.enfileirar([ANA, BIA])
    medias = "avg_kills, avg_deaths, avg_assists, kda_ratio"

    await _jogar("blue", (10, 2, 4))
    await _jogar("blue")
    await _jogar("red", (4, 4, 2))
    no_fim = await _da_ana(medias)
    await _recalcular()

    assert no_fim == (7.0, 3.0, 3.0, 3.33)
    assert await _da_ana(medias) == no_fim


async def test_e435_o_fim_da_partida_so_le_nome_e_kda_das_partidas_dos_dez(api: Api) -> None:
    def gente(nome: str) -> str:
        return json.dumps([{"summonerName": nome, "kills": 3, "deaths": 1, "assists": 7, "items": [1, 2]}])

    inserir = (
        "insert into custom_matches (team1_players_json, team2_players_json, status, winner_team, "
        "average_mmr_team1, average_mmr_team2, game_mode, detected_by_lcu, participants_data) "
        "values ($1, '[]', 'completed', 1, 0, 0, 'CLASSIC', false, $2::json) returning id"
    )
    da_ana = (await consultar(inserir, json.dumps([ANA]), gente(ANA)))[0]["id"]
    await consultar(inserir, json.dumps(["Carla#BR1"]), gente("Carla#BR1"))
    await consultar(inserir, json.dumps([ANA]), "null")  # encerrada sem participantes

    async with AsyncSessionLocal() as session:
        lidas = await SQLAlchemyMatchRepository(session).get_kda_history([ANA, BIA], da_ana + 100)

    so_o_kda = {"summonerName": ANA, "kills": "3", "deaths": "1", "assists": "7"}
    assert sorted(lidas, key=len) == [[], [so_o_kda]]
