"""Estatísticas do draft: a mesma regra de nome da fila (E242, E244, E245)."""

from __future__ import annotations

import unicodedata
from urllib.parse import quote

from tests.integration.conftest import Api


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
