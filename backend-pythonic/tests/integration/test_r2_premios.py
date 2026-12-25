"""
E260: a tela de configuração ajusta LP e dá título de campeão; o servidor precisa ter as rotas,
só para a lista de administradores, e o recálculo das estatísticas não pode apagar o que foi dado.
"""

from typing import Any

from conftest import Api, consultar
from test_r2_admin import _como, _conectar, _lista

CHEFE, COMUM = "Chefe#BR1", "Comum#BR1"


async def _cenario(api: Api) -> None:
    await _lista(CHEFE)
    await _conectar(CHEFE)
    await _conectar(COMUM)
    await api.enfileirar([COMUM])  # cadastra o jogador


async def _lp() -> tuple[int, int]:
    linha = (await consultar(
        "select custom_lp, custom_mmr from players where summoner_name = $1", COMUM
    ))[0]
    return linha["custom_lp"], linha["custom_mmr"]


async def _ajustar(api: Api, quanto: int, quem: str = CHEFE, alvo: str = COMUM) -> Any:
    corpo = {"summonerName": alvo, "lpAdjustment": quanto, "reason": "teste"}
    return await _como(api, quem, "POST", "/admin/adjust-player-lp", corpo=corpo)


async def test_e260_a_tela_lista_os_jogadores_e_os_titulos(api: Api) -> None:
    await _cenario(api)

    jogadores = await _como(api, CHEFE, "GET", "/player/all")
    assert jogadores.status_code == 200, jogadores.text
    assert jogadores.json()["success"]
    assert {"summonerName": COMUM, "customLp": 0} in jogadores.json()["players"]

    titulos = await _como(api, CHEFE, "GET", "/admin/championship-titles")
    assert titulos.status_code == 200, titulos.text
    assert titulos.json()["titles"][0]["defaultLp"] == 100

    for url in ("/player/all", "/admin/championship-titles"):
        assert (await _como(api, COMUM, "GET", url)).status_code == 403, url


async def test_e260_ajuste_de_lp(api: Api) -> None:
    await _cenario(api)
    mmr_base = (await _lp())[1]

    subiu = await _ajustar(api, 50)
    assert subiu.status_code == 200, subiu.text
    assert (subiu.json()["previousLp"], subiu.json()["newLp"]) == (0, 50)
    assert await _lp() == (50, mmr_base + 50)

    desceu = await _ajustar(api, -80)  # o LP pode ficar negativo (E413)
    assert desceu.json()["newLp"] == -30, desceu.text
    assert await _lp() == (-30, mmr_base - 30)

    assert (await _ajustar(api, 0)).status_code == 400
    assert (await _ajustar(api, 10, alvo="Ninguem#BR1")).status_code == 404
    assert (await _ajustar(api, 10, quem=COMUM)).status_code == 403
    assert (await _lp())[0] == -30


async def test_e260_o_recalculo_das_estatisticas_mantem_ajuste_e_titulo(api: Api) -> None:
    from app.application.services.player_stats_service import PlayerStatsService
    from app.infrastructure.database.session import AsyncSessionLocal

    await _cenario(api)
    await _ajustar(api, 30)
    premio = await _como(
        api, CHEFE, "POST", "/admin/award-championship",
        corpo={"summonerName": COMUM, "championshipTitle": "Campeão", "lpBonus": 100},
    )
    assert premio.status_code == 200 and premio.json()["success"], premio.text

    async with AsyncSessionLocal() as session:
        await PlayerStatsService(session).update_all_players_custom_stats()
        await session.commit()

    assert (await _lp())[0] == 130
