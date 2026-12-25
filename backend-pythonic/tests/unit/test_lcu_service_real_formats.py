"""E233 e regra 8: o LoL do lado do servidor no formato da 16.24."""
import httpx
import pytest

from app.domain.exceptions import LcuConnectionError
from app.infrastructure.external.lcu_service import LcuService


def _lol(respostas: dict[str, httpx.Response]) -> LcuService:
    lcu = LcuService()
    lcu._client = httpx.AsyncClient(
        base_url="https://lol-falso",
        transport=httpx.MockTransport(lambda pedido: respostas[pedido.url.path]),
    )
    return lcu


@pytest.mark.asyncio
async def test_e233_nome_completo_com_display_name_vazio() -> None:
    lcu = _lol({"/lol-summoner/v1/current-summoner": httpx.Response(
        200, json={"displayName": "", "gameName": "Jogo", "tagLine": "BR1", "puuid": "x"}
    )})

    summoner = await lcu.get_current_summoner()

    assert summoner.summoner_name == summoner.display_name == "Jogo#BR1"


@pytest.mark.asyncio
async def test_404_e_nao_ha_e_o_resto_e_falha() -> None:
    lcu = _lol({
        "/lol-gameflow/v1/session": httpx.Response(404, json={"httpStatus": 404}),
        "/lol-ranked/v1/current-ranked-stats": httpx.Response(500, json={"httpStatus": 500}),
    })

    assert await lcu.get_live_game() is None
    with pytest.raises(LcuConnectionError):
        await lcu.get_ranked_stats()
